"""比較用の HTML と画像。HTML はビルド済みフォントの目視評価用。画像の目視判定は別途行う。"""

from __future__ import annotations

import html
import os
import unicodedata
import zipfile
from pathlib import Path
from string import Template
from urllib.parse import quote

import freetype
from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw

from ritsu_ui_jp.config import ROOT, SPECIMENS, SOURCES, dist_dir, load_preset, load_recipe, weight_specs
from ritsu_ui_jp.sets import source_mix_role

LINES = [
    "ファイル  編集  表示  設定",
    "2026/11/30  19:30    ¥1,234,567",
    "シツソン ツシソ  0O 1Il 8B",
    "がぎぐげご パピプペポ",
    "The quick brown fox jumps.",
    "こんにちは、Ritsu UI JP。",
    "(´･ω･`)  ( ᐛ )  (ง •̀_•́)ง",
]


def write_specimens(preset: str | None = None) -> Path:
    recipe = load_preset(preset) if preset else load_recipe()
    fonts = dist_dir(str(recipe["id"]))
    SPECIMENS.mkdir(parents=True, exist_ok=True)
    regular = fonts / "RitsuUIJP-Regular.ttf"
    bold = fonts / "RitsuUIJP-Bold.ttf"
    if regular.exists():
        _render(regular, SPECIMENS / "ui-regular.png", 28)
        _render(regular, SPECIMENS / "ui-regular-16.png", 16)
    if bold.exists():
        _render(bold, SPECIMENS / "ui-bold.png", 28)
    _compare_ud(SPECIMENS / "ud-compare.png", recipe, fonts)
    _kana_widths(SPECIMENS / "kana-widths.png", recipe, fonts)
    write_source_mix()
    page = SPECIMENS / "index.html"
    page.write_text(specimen_html(recipe), encoding="utf-8")
    return page


def _render(font_path: Path, image_path: Path, size: int) -> None:
    face = freetype.Face(str(font_path))
    face.set_char_size(size * 64)
    margin = 16
    line_gap = int(size * 1.7)
    width = 980
    height = margin * 2 + line_gap * len(LINES)
    image = Image.new("L", (width, height), 255)
    pen_y = margin + size
    for line in LINES:
        pen_x = margin
        for char in line:
            face.load_char(char, freetype.FT_LOAD_RENDER | freetype.FT_LOAD_NO_HINTING)
            bitmap = face.glyph.bitmap
            left = pen_x + face.glyph.bitmap_left
            top = pen_y - face.glyph.bitmap_top
            _blit(image, bitmap, left, top)
            pen_x += face.glyph.advance.x >> 6
        pen_y += line_gap
    image.save(image_path)


def _compare_ud(image_path: Path, recipe: dict | None = None, fonts: Path | None = None) -> None:
    recipe = recipe or load_recipe()
    fonts = fonts or dist_dir(str(recipe["id"]))
    samples = [
        ("Noto Sans JP", SOURCES / "upstream/noto/jp/NotoSansJP-Regular.otf"),
        ("M PLUS U", SOURCES / "upstream/mplus/MPLUSU-VF.ttf"),
        ("M PLUS 1", SOURCES / "upstream/mplus/MPLUS1-VF.ttf"),
        ("M PLUS 2", SOURCES / "upstream/mplus/MPLUS2-VF.ttf"),
        ("BIZ UD", SOURCES / "upstream/biz/BIZUDGothic-Regular.ttf"),
        ("BIZ UDP", SOURCES / "upstream/biz/BIZUDPGothic-Regular.ttf"),
        ("SHS JP", SOURCES / "upstream/source-han/jp/SourceHanSansJP-Regular.otf"),
        ("Glow Cnd", _GLOW_DIR / "GlowSansJ-Condensed-Regular.otf"),
        (f"Ritsu {recipe['id']}", fonts / "RitsuUIJP-Regular.ttf"),
    ]
    text = "シツソン 0O 1lI あアA"
    size = 42
    width = 920
    row = 64
    image = Image.new("RGB", (width, row * len(samples)), "white")
    draw = ImageDraw.Draw(image)
    for index, (label, path) in enumerate(samples):
        y = index * row
        draw.text((8, y + 16), label, fill=(80, 80, 80))
        if not path.exists():
            continue
        face = freetype.Face(str(path))
        _set_weight(face, 400)
        face.set_char_size(size * 64)
        pen_x = 150
        pen_y = y + 48
        for char in text:
            face.load_char(char, freetype.FT_LOAD_RENDER | freetype.FT_LOAD_NO_HINTING)
            _blit(image, face.glyph.bitmap, pen_x + face.glyph.bitmap_left, pen_y - face.glyph.bitmap_top)
            pen_x += face.glyph.advance.x >> 6
    image.convert("L").save(image_path)


def _set_weight(face: freetype.Face, weight: int) -> None:
    if not face.has_multiple_masters:
        return
    axes = face.get_variation_info().axes
    coords = []
    for axis in axes:
        tag = axis.tag.decode() if isinstance(axis.tag, bytes) else str(axis.tag)
        coords.append(float(weight) if tag == "wght" else float(axis.default))
    face.set_var_design_coords(tuple(coords))


def _kana_widths(image_path: Path, recipe: dict | None = None, fonts: Path | None = None) -> None:
    """仮名幅の見本。幅を縮めた素材のプリセットでは、ビルド済みの送りを 1em 目盛りで描く。"""
    recipe = recipe or load_recipe()
    fonts = fonts or dist_dir(str(recipe["id"]))
    built = fonts / "RitsuUIJP-Regular.ttf"
    if recipe["policy"].get("kana_fit") in {"source", "palt"} and built.exists():
        _built_widths(image_path, built)
        return
    path = SOURCES / "upstream/mplus/MPLUSU-VF.ttf"
    if not path.exists():
        return
    text = "あいうえおアイウエオ"
    size = 48
    face = freetype.Face(str(path))
    _set_weight(face, 400)
    face.set_char_size(size * 64)
    image = Image.new("L", (980, 220), 255)
    draw = ImageDraw.Draw(image)
    for row, ratio in enumerate((0.85, 0.90, 0.95)):
        draw.text((8, 16 + row * 68), f"{ratio:.2f} em", fill=0)
        pen_x = 120
        pen_y = 52 + row * 68
        for char in text:
            face.load_char(char, freetype.FT_LOAD_NO_HINTING)
            natural = face.glyph.advance.x
            target = int(round(ratio * face.size.x_ppem * 64))
            shift = (target - natural) // 2
            face.load_char(char, freetype.FT_LOAD_RENDER | freetype.FT_LOAD_NO_HINTING)
            _blit(image, face.glyph.bitmap, pen_x + face.glyph.bitmap_left + (shift >> 6), pen_y - face.glyph.bitmap_top)
            pen_x += target >> 6
    image.save(image_path)


def _built_widths(image_path: Path, font_path: Path) -> None:
    """ビルド済み Regular を 1em ごとに区切って描く。"""
    rows = [
        ("kanji", "永" * 10),
        ("hira", "あ" * 10),
        ("ku", "く" * 10),
        ("po", "ぽ" * 10),
        ("pu", "プ" * 10),
        ("cho", "ー" * 10),
        ("comma", "、" * 10),
        ("excl", "！" * 10),
        ("ques", "？" * 10),
        ("wave", "〜" * 10),
        ("H", "H" * 10),
        ("0", "0" * 10),
        ("fw0", "０" * 10),
    ]
    size = 48
    margin = 16
    text_x = 88
    gap = int(size * 1.45)
    image = Image.new("RGB", (text_x + size * 11 + margin, margin * 2 + gap * len(rows)), "white")
    draw = ImageDraw.Draw(image)
    face = freetype.Face(str(font_path))
    face.set_char_size(size * 64)
    for index, (label, text) in enumerate(rows):
        top = margin + index * gap
        baseline = top + size
        for mark in range(11):
            x = text_x + mark * size
            draw.line([(x, top), (x, top + gap - 8)], fill=(214, 222, 230))
        draw.text((8, top + 16), label, fill=(70, 70, 70))
        pen_x = text_x
        for char in text:
            face.load_char(char, freetype.FT_LOAD_RENDER | freetype.FT_LOAD_NO_HINTING)
            glyph = face.glyph
            _blit(image, glyph.bitmap, pen_x + glyph.bitmap_left, baseline - glyph.bitmap_top)
            pen_x += glyph.advance.x >> 6
    image.save(image_path)


_GLOW_ZIP = SOURCES / "upstream/glow/GlowSansJ-Condensed-v0.93.zip"
_GLOW_DIR = SOURCES / "upstream/glow/j-condensed"
_SOURCE_MIX_LINES = [
    "ファイル  編集  表示  設定",
    "2026/11/30  19:30    ¥1,234,567",
    "シツソン ツシソ  0O 1Il 8B",
    "がぎぐげご パピプペポ",
    "こんにちは、Ritsu UI JP。",
    "「保存」します。（中点・長音ー）",
    "The quick brown fox jumps.",
    "拡張漢字 岁 龘 龻 𠀡",
]
_SOURCE_MIX_WIDTHS = [
    ("kanji", "永" * 10),
    ("hira", "あ" * 10),
    ("kata", "ア" * 10),
    ("punct", "\u300c\u300d\u3001\u3002\u30fb\u30fc\uff08\uff09\u3010\u3011"),
    ("H", "H" * 10),
    ("0", "0" * 10),
    ("fw0", "０" * 10),
]


def write_source_mix() -> Path | None:
    """三つの素材を文字種で描き分ける。フォントは合成しない。"""
    if not _ensure_glow_faces():
        return None
    jp = SOURCES / "upstream/source-han/jp/SourceHanSansJP-Regular.otf"
    jp_bold = SOURCES / "upstream/source-han/jp/SourceHanSansJP-Bold.otf"
    full = SOURCES / "upstream/source-han/j/SourceHanSans-Regular.otf"
    glow = _GLOW_DIR / "GlowSansJ-Condensed-Regular.otf"
    glow_bold = _GLOW_DIR / "GlowSansJ-Condensed-Bold.otf"
    paths = (jp, jp_bold, full, glow, glow_bold)
    if any(not path.exists() for path in paths):
        return None
    _expect_mix_advances(jp, full, glow, glow_bold)
    SPECIMENS.mkdir(parents=True, exist_ok=True)
    regular = {
        "jp": _open_face(jp),
        "full": _open_face(full),
        "glow": _open_face(glow),
    }
    bold = {
        "jp": _open_face(jp_bold),
        "full": None,
        "glow": _open_face(glow_bold),
    }
    main = SPECIMENS / "source-mix.png"
    small = SPECIMENS / "source-mix-16.png"
    _paint_source_mix(main, regular, bold, 28)
    _paint_source_mix(small, regular, bold=None, size=16)
    return main


def _ensure_glow_faces() -> bool:
    names = (
        "GlowSansJ-Condensed-Regular.otf",
        "GlowSansJ-Condensed-Book.otf",
        "GlowSansJ-Condensed-Bold.otf",
    )
    if all((_GLOW_DIR / name).exists() for name in names):
        return True
    if not _GLOW_ZIP.exists():
        return False
    _GLOW_DIR.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(_GLOW_ZIP) as archive:
        for name in names:
            target = _GLOW_DIR / name
            if not target.exists():
                target.write_bytes(archive.read(name))
    return True


def _expect_mix_advances(jp: Path, full: Path, glow: Path, glow_bold: Path) -> None:
    """見本が幅 0.9 の Condensed を描いていることを、描く前に確認する。"""
    from fontTools.ttLib import TTFont

    def advance(path: Path, char: str) -> int:
        font = TTFont(path)
        try:
            cmap = font.getBestCmap() or {}
            name = cmap[ord(char)]
            return int(font["hmtx"][name][0])
        finally:
            font.close()

    if advance(jp, "永") != 1000 or advance(jp, "0") != 555:
        raise RuntimeError("源ノ角ゴシック JP の送りが想定と違う")
    if advance(full, "岁") != 1000:
        raise RuntimeError("源ノ角ゴシックの拡張漢字が見つからない")
    if advance(glow, "あ") != 900 or advance(glow, "、") != 900:
        raise RuntimeError("ヒカリ角ゴ Condensed の送りが 0.90em ではない")
    if advance(glow_bold, "あ") != 900:
        raise RuntimeError("ヒカリ角ゴ Condensed Bold の送りが 0.90em ではない")
    font = TTFont(jp)
    try:
        if ord("岁") in (font.getBestCmap() or {}):
            raise RuntimeError("岁は JP サブセットにある。拡張漢字の例に使えない")
    finally:
        font.close()


def _open_face(path: Path) -> freetype.Face:
    face = freetype.Face(str(path))
    face.select_charmap(freetype.FT_ENCODING_UNICODE)
    return face


def _paint_source_mix(
    path: Path,
    regular: dict[str, freetype.Face | None],
    bold: dict[str, freetype.Face | None] | None,
    size: int,
) -> None:
    width = 1180
    margin = 16
    text_x = 168
    blocks: list[tuple[str, dict[str, freetype.Face | None], list[str]]] = [
        (f"Regular {size}px", regular, _SOURCE_MIX_LINES),
    ]
    if bold is not None:
        blocks.append((f"Bold {size}px", bold, _SOURCE_MIX_LINES[:-1]))
    line_gap = int(size * 1.7)
    height = margin
    for _label, _faces, lines in blocks:
        height += 22 + line_gap * len(lines) + 8
    grid = size >= 28
    grid_size = 48
    grid_gap = int(grid_size * 1.45)
    if grid:
        height += 22 + grid_gap * len(_SOURCE_MIX_WIDTHS) + margin
    image = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)
    y = margin
    for label, faces, lines in blocks:
        draw.text((margin, y), label, fill=(70, 70, 70))
        y += 20
        for line in lines:
            _draw_mix_line(image, faces, line, text_x, y + size, size)
            y += line_gap
        y += 8
    if grid:
        draw.text((margin, y), "1em guides", fill=(70, 70, 70))
        y += 20
        for label, sample in _SOURCE_MIX_WIDTHS:
            top = y
            bottom = y + grid_gap - 8
            for index in range(11):
                x = text_x + index * grid_size
                draw.line([(x, top), (x, bottom)], fill=(214, 222, 230))
            draw.text((margin, y + 16), label, fill=(70, 70, 70))
            _draw_mix_line(image, regular, sample, text_x, y + grid_size, grid_size)
            y += grid_gap
    image.save(path)


def _draw_mix_line(
    image: Image.Image,
    faces: dict[str, freetype.Face | None],
    text: str,
    pen_x: int,
    pen_y: int,
    size: int,
) -> None:
    for face in faces.values():
        if face is not None:
            face.set_char_size(size * 64)
    for char in text:
        face = _mix_face(source_mix_role(ord(char)), ord(char), faces)
        if face is None:
            _missing_box(image, pen_x, pen_y, size)
            pen_x += size // 2
            continue
        face.load_char(char, freetype.FT_LOAD_RENDER | freetype.FT_LOAD_NO_HINTING)
        glyph = face.glyph
        _blit(image, glyph.bitmap, pen_x + glyph.bitmap_left, pen_y - glyph.bitmap_top)
        pen_x += glyph.advance.x >> 6


def _mix_face(
    role: str,
    code: int,
    faces: dict[str, freetype.Face | None],
) -> freetype.Face | None:
    def has(key: str) -> bool:
        face = faces.get(key)
        return face is not None and face.get_char_index(code) != 0

    if role in {"kana", "punct"}:
        return faces.get("glow") if has("glow") else None
    if role == "latin":
        return faces.get("jp") if has("jp") else None
    if role == "han":
        if has("jp"):
            return faces["jp"]
        if has("full"):
            return faces["full"]
        return None
    for key in ("jp", "full", "glow"):
        if has(key):
            return faces[key]
    return None


def _missing_box(image: Image.Image, left: int, baseline: int, size: int) -> None:
    draw = ImageDraw.Draw(image)
    draw.rectangle(
        [left + 1, baseline - size + 4, left + size // 2 - 2, baseline - 2],
        outline=(180, 40, 40),
    )


def _blit(image: Image.Image, bitmap, left: int, top: int) -> None:
    if bitmap.width == 0 or bitmap.rows == 0:
        return
    mode = "L"
    glyph = Image.frombytes(mode, (bitmap.width, bitmap.rows), bytes(bitmap.buffer), "raw", mode, bitmap.pitch, 1)
    if image.mode == "L":
        image.paste(0, (left, top), glyph)
    else:
        image.paste((0, 0, 0), (left, top), glyph)


LEADING = (
    "あいうえお漢字がぎぐ。括弧（）と長音ー、英語の g j p q y。\n"
    "次の行が濁点・半濁点・「」に重ならないかを見る。\n"
    "The quick brown fox jumps over the lazy dog.\n"
    "ファイル名 report_final-v2.txt と ¥1,234 を同じ行箱に置く。"
)
WIDTH = (
    "永永永永永永永永永永\n"
    "ああああああああああ\n"
    "くくくくくくくくくく\n"
    "ぽぽぽぽぽぽぽぽぽぽ\n"
    "ププププププププププ\n"
    "ーーーーーーーーーー\n"
    "　　　　　　　　　　\n"
    "、、、、、、、、、、\n"
    "！！！！！！！！！！\n"
    "？？？？？？？？？？\n"
    "〜〜〜〜〜〜〜〜〜〜\n"
    "００００００００００\n"
    "0000000000\n"
    "HHHHHHHHHH"
)
NOTATION = (
    "お嬢さん😍💕　こんにちは〜😊✨\n"
    "今日もお綺麗ですね💖😆　おじさん、嬉しいなぁ…🥹💗\n"
    "お仕事、頑張ってるのかな？💼✨　無理しないでね！！🙏💕\n"
    "また会えるのを、楽しみにしてます⭐😊"
)
CHAT = (
    "保存しました。\n"
    "未保存の変更があります。閉じる前に保存しますか？\n"
    "2026/12/01  08:27　report_final-v2.txt"
)
SYMBOLS = "♪ ♡ ♥ ★ ☆ ※ 々 〆 〜 ～ … ・ ！ ？ （笑）（汗）"
VOICED = "がぎぐげごぱぴぷぺぽ"
CLIP = "がぎぐげご（）【】gjpqy　か\u3099　e\u0301\u0323"


def hhea_line_em(ascent: int, descent: int, line_gap: int, upem: int) -> float:
    """hhea と OS/2 Typo。descent は負の値で入っている。"""
    return (ascent - descent + line_gap) / upem


def win_line_em(ascent: int, descent: int, upem: int) -> float:
    """OS/2 Win。ascent も descent も正の値。"""
    return (ascent + descent) / upem


def specimen_html(recipe: dict | None = None) -> str:
    recipe = recipe or load_recipe()
    presets = _presets()
    active = str(recipe["id"])
    faces = next((item["faces"] for item in presets if item["id"] == active), [])
    metrics = _metrics_of(faces)
    preferred = 400 if any(int(face["class"]) == 400 for face in faces) else (
        int(faces[0]["class"]) if faces else 400
    )
    family = _family(active)
    return _PAGE.substitute(
        family=f"'{family}', sans-serif",
        weight=preferred,
        face_css=_face_css(presets),
        intro=_intro(recipe, faces),
        metrics=_metrics_html(metrics),
        leading=_leading_html(metrics),
        weight_options=_weight_options(faces, preferred),
        weights=_weight_html(faces),
        presets=_preset_html(presets),
        marks=html.escape(_marks()),
        probe=html.escape(NOTATION + "\n" + CHAT),
        width=html.escape(WIDTH),
        notation=html.escape(NOTATION),
        chat=html.escape(CHAT),
        symbols=html.escape(SYMBOLS),
        width_note=html.escape(_width_note(recipe)),
        clip=html.escape(CLIP),
    )


def _digit_phrase(recipe: dict) -> str:
    if recipe["policy"].get("fullwidth_digits") == "trim":
        em = float(recipe["metrics"]["fullwidth_digit_advance_em"])
        space = recipe["metrics"].get("ideographic_space_advance_em")
        space_phrase = f"全角空白は {float(space):.2f} em。" if space is not None else "和文空白は 1 em。"
        return f"全角数字は輪郭のまま両側を同じだけ削って {em:.2f} em。全角英字は 1 em。{space_phrase}"
    return "全角数字と和文空白は 1 em。"


def _width_note(recipe: dict) -> str:
    if recipe["policy"].get("kana_fit") == "palt":
        return (
            "縦線は 1 em ごと。仮名199字はヒカリ角ゴ Condensed の輪郭に、その palt を一度焼いた送り。"
            "和文約物は源ノ角ゴシックの輪郭に、その palt を一度焼いた送り。"
            f"{_digit_phrase(recipe)}漢字は 1 em。半角英数字は源ノ角ゴシック JP の比例幅。"
        )
    if recipe["policy"].get("kana_fit") == "source":
        return (
            f"縦線は 1 em ごと。仮名と和文約物はヒカリ角ゴ Condensed の輪郭で、送りは {float(recipe['metrics']['hiragana_advance_em']):.2f} em。"
            "輪郭は縮めず、両側の余白を同じだけ削っている。"
            f"全角英数字も輪郭はそのまま、送りは {float(recipe['metrics'].get('fullwidth_alnum_advance_em', 1)):.2f} em。"
            f"括弧（）は {float(recipe['metrics'].get('parenthesis_advance_em', 0.85)):.2f} em。"
            "漢字は 1 em。欧文と半角数字は源ノ角ゴシック JP の比例幅。"
            "下の画像は同じ Regular と、素材の並び。"
        )
    return "縦線は 1 em ごと。漢字、全角空白、全角数字が線に乗る。かなは目標送りの分だけずれる。4 行目は全角空白。欧文は比例幅なので線には乗らない。"


def _presets() -> list[dict]:
    root = ROOT / "dist" / "presets"
    found = []
    if root.is_dir():
        directories = sorted((path for path in root.iterdir() if path.is_dir()), key=lambda path: path.name)
        for directory in directories:
            faces = _built_faces(directory)
            if faces:
                found.append({"id": directory.name, "faces": faces})
    return found


def _built_faces(directory: Path) -> list[dict]:
    faces = []
    for spec in weight_specs(load_recipe()):
        woff = directory / f"RitsuUIJP-{spec['style']}.woff2"
        ttf = directory / f"RitsuUIJP-{spec['style']}.ttf"
        if woff.is_file():
            faces.append({**spec, "woff": woff, "ttf": ttf if ttf.is_file() else None})
    return faces


def _metrics_of(faces: list[dict]) -> dict | None:
    ordered = sorted(faces, key=lambda face: (int(face["class"]) != 400, int(face["class"])))
    for face in ordered:
        if face["ttf"] is not None:
            return _read_metrics(face["ttf"], str(face["style"]))
    return None


def _read_metrics(path: Path, style: str) -> dict:
    font = TTFont(path, lazy=True)
    try:
        hhea = font["hhea"]
        os2 = font["OS/2"]
        upem = int(font["head"].unitsPerEm)
        return {
            "style": style,
            "upem": upem,
            "ascent": int(hhea.ascent),
            "descent": int(hhea.descent),
            "lineGap": int(hhea.lineGap),
            "typoAscender": int(os2.sTypoAscender),
            "typoDescender": int(os2.sTypoDescender),
            "typoLineGap": int(os2.sTypoLineGap),
            "winAscent": int(os2.usWinAscent),
            "winDescent": int(os2.usWinDescent),
            "xHeight": int(getattr(os2, "sxHeight", 0) or 0),
            "capHeight": int(getattr(os2, "sCapHeight", 0) or 0),
            "useTypo": bool(os2.fsSelection & 0x80),
        }
    finally:
        font.close()


def _family(preset_id: str) -> str:
    safe = "".join(ch for ch in preset_id if ch.isalnum() or ch in "-_")
    return "RitsuPreset-" + (safe or "x")


def _url(path: Path) -> str:
    relative = Path(os.path.relpath(path, SPECIMENS)).as_posix()
    return quote(relative, safe="/")


def _face_css(presets: list[dict]) -> str:
    rules = []
    for preset in presets:
        family = _family(preset["id"])
        for face in preset["faces"]:
            rules.append(
                "@font-face {\n"
                f'  font-family: "{family}";\n'
                f'  src: url("{_url(face["woff"])}") format("woff2");\n'
                f"  font-weight: {int(face['class'])};\n"
                "  font-style: normal;\n"
                "  font-display: block;\n"
                "}\n"
            )
    return "\n".join(rules)


def _intro(recipe: dict, faces: list[dict]) -> str:
    loaded = "、".join(f"{face['style']} {int(face['class'])}" for face in faces) or "なし"
    if faces:
        sight = (
            "ビルド済みの WOFF2 をブラウザで表示している。読み込まれない場合は sans-serif になる。"
            "出力は未ヒント。Windows の DirectWrite と GDI は別途確認する。"
            "file:// でフォントが読めないときは、リポジトリ直下で静的サーバを起動してこの HTML を開く。"
        )
    else:
        sight = "このプリセットの WOFF2 はまだ無い。build のあと specimen を再実行すると、ここにそのフォントが出る。"
    if recipe["policy"].get("kana_fit") == "palt":
        return (
            f"<p class=\"note\">プリセット {html.escape(str(recipe['id']))}。"
            f"状態 {html.escape(str(recipe['status']))}。"
            "仮名と約物の送りは、素材の palt を一度焼いた値。"
            "漢字と英数字は源ノ角ゴシック JP、拡張漢字は源ノ角ゴシック。"
            "仮名199字はヒカリ角ゴ Condensed。和文約物は源ノ角ゴシックのまま。"
            f"{_digit_phrase(recipe)}半角英数字は比例のまま。"
            f"読み込む面: {html.escape(loaded)}。</p>"
            f"<p class=\"note\">{sight}</p>"
        )
    hira = float(recipe["metrics"]["hiragana_advance_em"])
    kata = float(recipe["metrics"]["katakana_advance_em"])
    mix = ""
    if recipe["policy"].get("kana_fit") == "source":
        mix = (
            "漢字と英数字は源ノ角ゴシック JP、拡張漢字は源ノ角ゴシック、"
            "仮名と和文約物はヒカリ角ゴ Condensed の輪郭のまま、余白を削って目標送りまで詰めている。"
            "全角英数字も輪郭のまま余白を削る。括弧（）はさらに狭い。"
            "Regular の仮名は Book、Bold の仮名は Bold。"
        )
    return (
        f"<p class=\"note\">プリセット {html.escape(str(recipe['id']))}。"
        f"状態 {html.escape(str(recipe['status']))}。"
        f"ひらがなの目標送り {hira:.2f} em、"
        f"カタカナ {kata:.2f} em。"
        f"{html.escape(mix)}"
        f"読み込む面: {html.escape(loaded)}。</p>"
        f"<p class=\"note\">{sight}</p>"
    )


def _metrics_html(metrics: dict | None) -> str:
    if metrics is None:
        return "<p>TTF が無いので、行メトリクスの数値はまだ出せない。</p>"
    upem = metrics["upem"]
    hhea_units = metrics["ascent"] - metrics["descent"] + metrics["lineGap"]
    typo_units = metrics["typoAscender"] - metrics["typoDescender"] + metrics["typoLineGap"]
    win_units = metrics["winAscent"] + metrics["winDescent"]
    rows = [
        ("unitsPerEm", metrics["upem"], 1),
        ("hhea ascent", metrics["ascent"], metrics["ascent"] / upem),
        ("hhea descent", metrics["descent"], metrics["descent"] / upem),
        ("hhea lineGap", metrics["lineGap"], metrics["lineGap"] / upem),
        ("hhea 行箱", hhea_units, hhea_units / upem),
        ("OS/2 sTypoAscender", metrics["typoAscender"], metrics["typoAscender"] / upem),
        ("OS/2 sTypoDescender", metrics["typoDescender"], metrics["typoDescender"] / upem),
        ("OS/2 sTypoLineGap", metrics["typoLineGap"], metrics["typoLineGap"] / upem),
        ("OS/2 Typo 行箱", typo_units, typo_units / upem),
        ("OS/2 usWinAscent", metrics["winAscent"], metrics["winAscent"] / upem),
        ("OS/2 usWinDescent", metrics["winDescent"], metrics["winDescent"] / upem),
        ("OS/2 Win 行箱", win_units, win_units / upem),
        ("sxHeight", metrics["xHeight"], metrics["xHeight"] / upem),
        ("sCapHeight", metrics["capHeight"], metrics["capHeight"] / upem),
    ]
    body = []
    for name, units, em in rows:
        em_text = f"{em:.3f}"
        body.append(
            "<tr>"
            f"<th>{html.escape(name)}</th>"
            f"<td>{html.escape(str(units))}</td>"
            f"<td>{html.escape(em_text)}</td>"
            "</tr>"
        )
    typo_flag = "オン" if metrics["useTypo"] else "オフ"
    zero = ""
    if metrics["xHeight"] == 0 or metrics["capHeight"] == 0:
        zero = "<p>sxHeight または sCapHeight が 0 のときは、OS/2 にその値が無い。</p>"
    return (
        f"<p>{html.escape(metrics['style'])} の TTF から読んだ値。行箱は 1 行が占める高さ。</p>"
        "<table><thead><tr><th>項目</th><th>units</th><th>em</th></tr></thead>"
        f"<tbody>{''.join(body)}</tbody></table>"
        f"<p>USE_TYPO_METRICS は{typo_flag}。</p>"
        f"{zero}"
    )


def _leading_html(metrics: dict | None) -> str:
    cards = []
    if metrics is not None:
        upem = metrics["upem"]
        specs = [
            (
                "hhea",
                hhea_line_em(metrics["ascent"], metrics["descent"], metrics["lineGap"], upem),
                f"ascent {metrics['ascent']} / descent {metrics['descent']} / lineGap {metrics['lineGap']}",
            ),
            (
                "OS/2 Typo",
                hhea_line_em(metrics["typoAscender"], metrics["typoDescender"], metrics["typoLineGap"], upem),
                f"ascender {metrics['typoAscender']} / descender {metrics['typoDescender']} / lineGap {metrics['typoLineGap']}",
            ),
            (
                "OS/2 Win",
                win_line_em(metrics["winAscent"], metrics["winDescent"], upem),
                f"winAscent {metrics['winAscent']} / winDescent {metrics['winDescent']}",
            ),
        ]
        for name, ratio, detail in specs:
            cards.append(_card(f"{name} {ratio:.3f} em", detail, f"{ratio:.3f}", LEADING))
    cards.append(_card("normal", "ブラウザが採用した行メトリクス", "normal", LEADING))
    for value, detail in (
        ("1", "font-size と同じ"),
        ("1.15", "UI で詰めた行間"),
        ("1.3", ""),
        ("1.5", ""),
        ("1.7", "画像見本の行送り"),
    ):
        cards.append(_card(value, detail, value, LEADING))
    cards.append(_card("スライダーの行間", "上の操作に従う", "", LEADING))
    return "".join(cards)


def _card(label: str, detail: str, line_height: str, text: str) -> str:
    caption = label if not detail else f"{label}　{detail}"
    style = f' style="line-height:{html.escape(line_height)}"' if line_height else ""
    return (
        '<div class="card">'
        f'<p class="label">{html.escape(caption)}</p>'
        f'<div class="sample stripes"{style}>{html.escape(text)}</div>'
        "</div>"
    )


def _weight_options(faces: list[dict], preferred: int) -> str:
    if not faces:
        return '<option value="400">未ビルド</option>'
    options = []
    for face in faces:
        weight = int(face["class"])
        selected = " selected" if weight == preferred else ""
        options.append(
            f'<option value="{weight}"{selected}>{html.escape(str(face["style"]))} {weight}</option>'
        )
    return "".join(options)


def _weight_html(faces: list[dict]) -> str:
    if not faces:
        return "<p>ウェイトの比較は、ビルドした面があるとここに出る。</p>"
    line = "くぽプー、！？〜　あア永　H0　が【】"
    blocks = []
    for face in faces:
        weight = int(face["class"])
        blocks.append(
            '<div class="card">'
            f'<p class="label">{html.escape(str(face["style"]))} {weight}　line-height: normal</p>'
            f'<p class="sample base" style="font-weight:{weight}">{html.escape(line)}</p>'
            f'<div class="sample stripes" style="font-weight:{weight};line-height:normal">{html.escape(LEADING)}</div>'
            "</div>"
        )
    return "".join(blocks)


def _preset_html(presets: list[dict]) -> str:
    if not presets:
        return "<p>dist/presets/ に WOFF2 が無い。</p>"
    text = "くぽプー　あ、い。う！え？お〜\n０１２３４５６７８９　０１２３４５６７８９\nファイルを保存しますか？（上書き）"
    articles = []
    for preset in presets:
        family = _family(preset["id"])
        shown = [face for face in preset["faces"] if int(face["class"]) in (400, 700)] or preset["faces"][:1]
        rows = []
        for face in shown:
            weight = int(face["class"])
            rows.append(
                f'<p class="label">{html.escape(str(face["style"]))} {weight}</p>'
                f'<div class="sample stripes" style="font-weight:{weight}">{html.escape(text)}</div>'
            )
        names = "、".join(f"{face['style']} {int(face['class'])}" for face in preset["faces"])
        articles.append(
            f'<article class="card" style="--family: \'{family}\', sans-serif">'
            f"<h3>プリセット {html.escape(preset['id'])}</h3>"
            f'<p class="label">{html.escape(names)}</p>'
            f"{''.join(rows)}</article>"
        )
    return '<div class="compare">' + "".join(articles) + "</div>"


def _marks() -> str:
    nfd = unicodedata.normalize("NFD", VOICED)
    stack = "か\u3099\u309a　e\u0301\u0323　o\u0308\u0301"
    return f"NFC　{VOICED}\nNFD　{nfd}\n重ね　{stack}"


_PAGE = Template("""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>律ゴシック UI 試作見本</title>
<style>
:root {
  --bg: #f6f5f2;
  --card: #fff;
  --ink: #1c1b19;
  --label: #5c5852;
  --line: #c8c4bc;
  --mark: #b42318;
  --size: 16px;
  --lh: 1.7;
  --wght: $weight;
}
body.dark {
  --bg: #1c1b19;
  --card: #2a2826;
  --ink: #f3f1ec;
  --label: #b7b2a9;
  --line: #5c5852;
  --mark: #ffb4a8;
}
$face_css
body {
  margin: 24px;
  background: var(--bg);
  color: var(--ink);
  font-family: sans-serif;
}
.controls {
  display: flex;
  flex-wrap: wrap;
  gap: 12px 20px;
  align-items: center;
  position: sticky;
  top: 0;
  z-index: 1;
  background: var(--bg);
  padding: 12px 0;
  border-bottom: 1px solid var(--line);
}
label { font-size: 13px; }
nav { margin: 12px 0; font-size: 13px; line-height: 1.8; }
nav a { color: inherit; margin-right: 12px; }
section { scroll-margin-top: 72px; }
h2 { font-size: 15px; margin: 28px 0 8px; }
h3 { font-size: 14px; margin: 0 0 8px; }
.note { font-size: 13px; line-height: 1.6; }
.card {
  background: var(--card);
  border: 1px solid var(--line);
  padding: 12px 16px;
  margin: 8px 0;
}
.label { margin: 0 0 6px; font-size: 12px; color: var(--label); }
.sample, .emgrid, .vert {
  font-family: var(--family);
  font-weight: var(--wght);
  font-synthesis: none;
  margin: 0;
}
.sample, .vert {
  font-size: var(--size);
  line-height: var(--lh);
  white-space: pre-wrap;
}
.stripes {
  background-image: repeating-linear-gradient(
    to bottom,
    transparent 0,
    transparent calc(1lh - 1px),
    var(--line) calc(1lh - 1px),
    var(--line) 1lh
  );
}
.base {
  text-decoration: underline;
  text-decoration-thickness: 1px;
  text-decoration-color: var(--mark);
  text-underline-offset: 0;
  text-decoration-skip-ink: none;
}
.clipbox { overflow: hidden; line-height: 1; height: 1lh; white-space: nowrap; }
.nowrap { white-space: nowrap; }
.pair { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.emgrid {
  line-height: 1.5;
  white-space: pre-wrap;
  background-image: repeating-linear-gradient(
    to right,
    transparent 0,
    transparent calc(1em - 1px),
    var(--mark) calc(1em - 1px),
    var(--mark) 1em
  );
}
.emgrid.large { font-size: 32px; }
.emgrid.ui { font-size: 16px; }
.vert { writing-mode: vertical-rl; height: 16em; overflow: auto; }
.sup { font-variant-position: super; }
.sub { font-variant-position: sub; }
.compare { display: flex; gap: 12px; overflow-x: auto; align-items: flex-start; }
.compare article { min-width: 280px; flex: 1; }
img { max-width: 100%; height: auto; background: white; }
table { border-collapse: collapse; font-size: 13px; }
td, th { border-bottom: 1px solid var(--line); text-align: left; padding: 4px 16px 4px 0; font-variant-numeric: tabular-nums; }
textarea { width: 100%; min-height: 7em; font: 14px sans-serif; }
@media (max-width: 800px) {
  .pair { grid-template-columns: 1fr; }
}
</style>
</head>
<body style="--family: $family">
<div class="controls">
  <label>サイズ <input id="size" type="range" min="12" max="48" value="16" step="1"> <span id="size-out">16px</span></label>
  <label>行間 <input id="leading" type="range" min="1" max="2.2" value="1.7" step="0.05"> <span id="leading-out">1.70</span></label>
  <label>ウェイト <select id="weight">$weight_options</select></label>
  <label>地 <select id="theme"><option value="light">明</option><option value="dark">暗</option></select></label>
</div>
$intro
<nav>
  <a href="#lead">行間</a>
  <a href="#size">サイズ</a>
  <a href="#ident">識別</a>
  <a href="#width">字幅</a>
  <a href="#punct">約物</a>
  <a href="#notation">表記</a>
  <a href="#mix">混植</a>
  <a href="#digits">数字</a>
  <a href="#forms">全半角・空白・罫線・結合</a>
  <a href="#kern">カーニング</a>
  <a href="#script">上下付き</a>
  <a href="#locl">地域</a>
  <a href="#vert">縦書き</a>
  <a href="#emoji">顔文字</a>
  <a href="#ui">UI</a>
  <a href="#weights">ウェイト</a>
  <a href="#presets">プリセット</a>
  <a href="#probe">任意の文面</a>
</nav>

<section id="lead">
<h2>行間</h2>
<p class="note">各行の下端に横線を引いている。線と次の行の字形が触れるなら、その行高では足りない。hhea、OS/2 Typo、OS/2 Win はフォント内部の行箱で、CSS の単位なし数値は font-size に対する倍率。normal はブラウザがどれを採用したかの結果。</p>
$metrics
$leading
<div class="pair">
  <div class="card">
    <p class="label">line-height 1 で切り取る</p>
    <div class="sample clipbox">$clip</div>
  </div>
  <div class="card">
    <p class="label">同じ行高で、はみ出しを残す</p>
    <div class="sample nowrap" style="line-height:1">$clip</div>
  </div>
</div>
</section>

<section id="size">
<h2>サイズ</h2>
<p class="note">12、14、16px は UI の小サイズ。行間はスライダーに従う。</p>
<p class="label">12px</p>
<p class="sample" style="font-size:12px">ファイル 編集 設定　シツソン 0O 1Il 8B　がパ　H x あ</p>
<p class="label">14px</p>
<p class="sample" style="font-size:14px">ファイル 編集 設定　シツソン 0O 1Il 8B　がパ　H x あ</p>
<p class="label">16px</p>
<p class="sample" style="font-size:16px">ファイル 編集 設定　シツソン 0O 1Il 8B　がパ　H x あ</p>
<p class="label">20px</p>
<p class="sample" style="font-size:20px">ファイル 編集 設定　シツソン 0O 1Il 8B　がパ　H x あ</p>
</section>

<section id="ident">
<h2>識別</h2>
<div class="card"><div class="sample">0 O o Q　1 I l |　5 S　8 B　2 Z　6 b　9 g
ツ シ ソ ン　ツッ シジ ソゾ
がぎぐげご　パピプペポ　ばびぶべぼ
ぁぃぅぇぉっゃゅょゎ　ァィゥェォッャュョヮ
あいうえお　アイウエオ　永漢字</div></div>
</section>

<section id="width">
<h2>字幅</h2>
<p class="note">$width_note</p>
<div class="card"><p class="label">32px</p><div class="emgrid large">$width</div></div>
<div class="card"><p class="label">16px</p><div class="emgrid ui">$width</div></div>
<p class="label">ビルド済み Regular の 1em 目盛り</p>
<img src="kana-widths.png" alt="1em 目盛り">
<p class="label">素材とこのプリセット</p>
<img src="ud-compare.png" alt="素材比較">
</section>

<section id="punct">
<h2>約物</h2>
<p class="note">赤線は 1 em。読点・括弧・感嘆符が半角に寄り、疑問符だけ広く、波ダッシュが 1 em のままかを見る。全角空白の送りは字幅の節に出る。</p>
<div class="card"><div class="emgrid ui">、、、、、、、、、、
！！！！！！！！！！
？？？？？？？？？？
〜〜〜〜〜〜〜〜〜〜
「あ」「い」。（う）！え？お〜ん…
……——『引用』、（補足）。</div></div>
</section>

<section id="notation">
<h2>表記</h2>
<p class="note">おじさん構文は、文の途中に絵文字を挟む。このフォントは絵文字を持たないので、そこだけシステムのカラー絵文字になる。仮名と約物が絵文字の前後でどう空くか、四角のまま残る絵文字があるかを見る。</p>
<div class="card">
<p class="label">おじさん構文</p>
<div class="sample">$notation</div>
<p class="label">同じ文面。赤線は 1 em</p>
<div class="emgrid ui">$notation</div>
<p class="label">チャット</p>
<div class="sample">$chat</div>
<p class="label">記号</p>
<div class="sample">$symbols</div>
</div>
</section>

<section id="mix">
<h2>混植</h2>
<p class="note">下線は基線。和文と欧文の基線、x の高さを見る。</p>
<div class="card">
<p class="sample base" lang="ja">H x あ ア 永 8 g y　漢字かな交じり English</p>
<p class="sample" lang="ja">File ファイル.txt　Settings 設定
こんにちは、Ritsu UI JP。The quick brown fox jumps over the lazy dog.
漢字かな交じり English 123 と x-height。</p>
<p class="label">lang=en</p>
<p class="sample" lang="en">Adobe 2026　漢字 File</p>
</div>
</section>

<section id="digits">
<h2>数字</h2>
<div class="card">
<p class="label">既定</p>
<pre class="sample">1111111111
0000000000
8888888888
0123456789</pre>
<p class="label">tnum</p>
<pre class="sample" style="font-variant-numeric:tabular-nums">1111111111
0000000000
8888888888
0123456789</pre>
<p class="label">pnum</p>
<p class="sample" style="font-variant-numeric:proportional-nums">0123456789</p>
<p class="label">zero + tnum</p>
<p class="sample" style="font-variant-numeric:tabular-nums slashed-zero">0123456789</p>
<p class="label">zero + pnum</p>
<p class="sample" style="font-variant-numeric:proportional-nums slashed-zero">0123456789</p>
<p class="label">全角</p>
<p class="sample">０１２３４５６７８９</p>
<p class="sample">2026/11/30 19:30　¥1,234,567</p>
</div>
</section>

<section id="forms">
<h2>全半角・空白・罫線・結合</h2>
<div class="card"><div class="sample">AＡ aａ 0０ アｱ カｶ ヤﾔ
［　］ [ ]　全角空白を括弧の中に置く
┌─┬─┐
│ │ │
├─┼─┤
└─┴─┘
$marks</div></div>
</section>

<section id="kern">
<h2>カーニング</h2>
<p class="note">差が出る組だけを置いている。仮名同士の「すヘ」は 81 ユニット寄り、仮名と読点の「ア、」は 90 ユニット寄る。欧文の To は 74 ユニット。16px では 1 em が 16px なので、この大きさでも約 1.4px。以前の「っあ」「ファイル」「あ漢」は組が無く、差は 0。</p>
<div class="card">
<p class="label">kern あり</p>
<p class="sample">すヘ　アノ　クム　えへ　こっ　って
ア、す、ク。
To Ya AV</p>
<p class="label">kern なし</p>
<p class="sample" style="font-kerning:none">すヘ　アノ　クム　えへ　こっ　って
ア、す、ク。
To Ya AV</p>
</div>
</section>

<section id="script">
<h2>上下付き</h2>
<p class="note">符号化済みの上下付きと、sups / subs を指定した桁を並べる。</p>
<div class="card">
<p class="sample">H₂O　x²　¹²³⁴⁵⁶⁷⁸⁹　₀₁₂₃₄₅₆₇₈₉</p>
<p class="sample">H<span class="sup">2</span>O　x<span class="sup">2</span>　(<span class="sub">n</span>+1)</p>
</div>
</section>

<section id="locl">
<h2>地域別の字形</h2>
<p class="note">同じ符号を、言語だけ変えて並べる。言語を指定しないときは日本語のまま。差が無い行は、その言語向けの locl が無い。</p>
<div class="card">
<p class="label">ja</p>
<p class="sample" lang="ja">直骨才真返羽令</p>
<p class="label">zh-Hans</p>
<p class="sample" lang="zh-Hans">直骨才真返羽令</p>
<p class="label">zh-Hant</p>
<p class="sample" lang="zh-Hant">直骨才真返羽令</p>
<p class="label">zh-HK</p>
<p class="sample" lang="zh-HK">直骨才真返羽令</p>
<p class="label">ko</p>
<p class="sample" lang="ko">直骨才真返羽令</p>
</div>
</section>

<section id="symbols-added">
<h2>追加した記号</h2>
<p class="note">プリセット5に無かった記号のうち、Noto Sans Symbols か Symbols 2 にあったもの。四角のままなら、どちらの素材にも無い。</p>
<div class="card"><div class="sample">↯ ⌂ ⌃ ⌄ ⌀ ⋆ ⋄ ˘ ˚ ˛ ˜ ˝</div></div>
</section>

<section id="vert">
<h2>縦書き</h2>
<div class="card"><div class="sample vert">「縦書き」。かなーと約物、（括弧）を見る。
シツソンがぎ。</div></div>
</section>

<section id="emoji">
<h2>顔文字</h2>
<p class="note">VS15 はテキスト表示、VS16 はカラー表示。カラー絵文字はフォントの外へフォールバックする。</p>
<div class="card">
<p class="sample">(´･ω･`)　( ᐛ )　(ง •̀_•́)ง</p>
<p class="sample">&#x263A;&#xFE0E;　&#x263A;&#xFE0F;　&#x1F600;</p>
</div>
</section>

<section id="ui">
<h2>UI</h2>
<div class="card"><div class="sample">ファイル　編集　表示　設定　検索
書類/2026/報告書-最終.txt
2026/11/30  19:30     ¥1,234,567
通知　保存しました。未保存の変更があります。</div></div>
</section>

<section id="weights">
<h2>ウェイト</h2>
<p class="note">各面の normal と、下線の基線。ウェイトを切り替えて基線と行箱が揺れないかを見る。350 と 400 の仮名はどちらも Book で、漢字だけ太さが変わる。</p>
$weights
</section>

<section id="presets">
<h2>プリセット</h2>
<p class="note">dist/presets/ にあるビルド済みプリセットを、同じ文面・同じサイズ・同じ行間で並べる。</p>
$presets
</section>

<section id="probe">
<h2>任意の文面</h2>
<textarea id="probe">$probe</textarea>
<div class="card">
  <div class="sample stripes live"></div>
  <p class="sample base live"></p>
  <div class="sample vert live"></div>
</div>
</section>
<script>
const size = document.querySelector("#size");
const leading = document.querySelector("#leading");
const weight = document.querySelector("#weight");
const theme = document.querySelector("#theme");
const probe = document.querySelector("#probe");
const sizeOut = document.querySelector("#size-out");
const leadingOut = document.querySelector("#leading-out");
function apply() {
  const root = document.documentElement;
  root.style.setProperty("--size", size.value + "px");
  root.style.setProperty("--lh", leading.value);
  root.style.setProperty("--wght", weight.value);
  sizeOut.textContent = size.value + "px";
  leadingOut.textContent = Number(leading.value).toFixed(2);
  document.body.classList.toggle("dark", theme.value === "dark");
  const text = probe.value;
  document.querySelectorAll(".live").forEach((node) => {
    node.textContent = text;
  });
}
for (const node of [size, leading, weight, theme, probe]) node.addEventListener("input", apply);
apply();
</script>
</body>
</html>
""")
