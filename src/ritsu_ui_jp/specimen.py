"""見本と監査の HTML、および比較用の画像。

HTML はビルド済みの Web 用 WOFF2 をブラウザに組ませ、同じ実行で TTF を fontTools と HarfBuzz で測る。
画像は字ごとの FreeType で、カーニングや言語差は入らない。
"""

from __future__ import annotations

import hashlib
import html
import json
import logging
import os
import sys
import unicodedata
import zipfile
from pathlib import Path
from string import Template
from urllib.parse import quote

import freetype
import uharfbuzz as hb
from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw

from ritsu_ui_jp.build import kanji_stem, range_codes
from ritsu_ui_jp.config import ROOT, SPECIMENS, SOURCES, dist_dir, load_preset, load_recipe, weight_specs
from ritsu_ui_jp.layout import extract_kern_pairs, palt_adjustments
from ritsu_ui_jp.sets import source_mix_role
from ritsu_ui_jp.web import render_css

LINES = [
    "ファイル  編集  表示  設定",
    "2026/11/30  19:30    ¥1,234,567",
    "シツソン ツシソ  0O 1Il 8B",
    "がぎぐげご パピプペポ",
    "The quick brown fox jumps.",
    "こんにちは、Ritsu Sans UI JP。",
    "(´･ω･`)  ( ᐛ )  (ง •̀_•́)ง",
]


def write_specimens(preset: str | None = None) -> Path:
    recipe = load_preset(preset) if preset else load_recipe()
    fonts = dist_dir(str(recipe["id"]))
    SPECIMENS.mkdir(parents=True, exist_ok=True)
    regular = fonts / "RitsuSansUIJP-Regular.ttf"
    bold = fonts / "RitsuSansUIJP-Bold.ttf"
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
        (f"Ritsu {recipe['id']}", fonts / "RitsuSansUIJP-Regular.ttf"),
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
    built = fonts / "RitsuSansUIJP-Regular.ttf"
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
    "こんにちは、Ritsu Sans UI JP。",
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
VOICED = "がぎぐげごぱぴぷぺぽ"
LOCL_TEXT = "直骨海令\u553e"
LOCL_LANGS = (
    ("", "指定なし"),
    ("ja", "ja"),
    ("zh-Hans", "zh-Hans"),
    ("zh-Hant", "zh-Hant"),
    ("zh-HK", "zh-HK"),
    ("ko", "ko"),
)
KERN_PROBES = (("/", "A"), ("す", "ヘ"), ("ア", "、"), ("T", "o"), ("A", "V"), ("Y", "a"))
KANA_SAMPLES = "あいうくぽプー"
PUNCT_SAMPLES = "、。「！？〜・"
LEADING = (
    "あいうえお漢字がぎぐ。括弧（）と長音ー、英語の g j p q y。\n"
    "次の行が濁点・半濁点・「」に重ならないかを見る。\n"
    "The quick brown fox jumps over the lazy dog.\n"
    "ファイル名 report_final-v2.txt と ¥1,234 を同じ行箱に置く。"
)
WIDTH = "\n".join(
    (
        "永" * 10,
        "あ" * 10,
        "く" * 10,
        "ぽ" * 10,
        "プ" * 10,
        "ー" * 10,
        "\u3000" * 10,
        "、" * 10,
        "！" * 10,
        "？" * 10,
        "〜" * 10,
        "０" * 10,
        "0" * 10,
        "H" * 10,
    )
)
FW_WIDTH = "０１２３４５６７８９０１２３４５６７８９\n" + "\u3000" * 10
IDENT = (
    "0 O o Q　1 I l |　5 S　8 B　2 Z　6 b　9 g\n"
    "ツ シ ソ ン　ツッ シジ ソゾ\n"
    "がぎぐげご　パピプペポ　ばびぶべぼ\n"
    "ぁぃぅぇぉっゃゅょゎ　ァィゥェォッャュョヮ\n"
    "あいうえお　アイウエオ　永漢字"
)
SIZE_LINE = "ファイル 編集 設定　シツソン 0O 1Il 8B　がパ　H x あ"
NOTATION = (
    "お嬢さん😍💕　こんにちは〜😊✨\n"
    "今日もお綺麗ですね💖😆　おじさん、嬉しいなぁ…🥹💗\n"
    "お仕事、頑張ってるのかな？💼✨　無理しないでね！！🙏💕\n"
    "また会えるのを、楽しみにしてます⭐😊"
)
KAOMOJI = "(´･ω･`)　( ᐛ )　(ง •̀_•́)ง"
SYMBOL_PROBE = "♪♡♥★☆※々〆〜～…・！？↯⌂⌃⌄⌀⋆⋄˘˚˛˜˝┌─┬┐│├┼┤└┴┘"
EMOJI_PROBE = "😍💕😊✨💖😆🥹💗💼🙏⭐"
GATES = (
    ("skip", "OTS", "未導入。validate は実行しない"),
    ("skip", "FontBakery", "未導入。公開条件からは外していない"),
    ("skip", "Windows", "DirectWrite と GDI と Chromium は未実施"),
    ("skip", "Android / iOS", "実機が無い"),
    ("skip", "repro", "クリーンビルド 2 回の SHA-256 一致は未記録"),
    ("skip", "意匠", "実機での目視の承認は未了"),
)
_SOURCE_CACHE: dict[Path, tuple[dict, dict, dict] | None] = {}
_HB: dict[str, hb.Font] = {}


def hhea_line_em(ascent: int, descent: int, line_gap: int, upem: int) -> float:
    """hhea と OS/2 Typo。descent は負の値で入っている。"""
    return (ascent - descent + line_gap) / upem


def win_line_em(ascent: int, descent: int, upem: int) -> float:
    """OS/2 Win。ascent も descent も正の値。"""
    return (ascent + descent) / upem


def _e(value: object) -> str:
    return html.escape(str(value), quote=True)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _source_path(recipe: dict, key: str, spec: dict) -> Path:
    if key in {"kanji", "extra_han"}:
        file_name = kanji_stem(recipe, spec)
        master = file_name
    else:
        table = recipe["sources"].get("kana_master") or {}
        master = table.get(str(spec["class"]), table.get(spec["class"], spec["style"]))
        file_name = str(spec["style"])
    return SOURCES / recipe["sources"][key].format(file=file_name, master=master)


def _source_tables(path: Path) -> tuple[dict, dict, dict] | None:
    if path in _SOURCE_CACHE:
        return _SOURCE_CACHE[path]
    if not path.is_file():
        _SOURCE_CACHE[path] = None
        return None
    font = TTFont(path)
    try:
        cmap = font.getBestCmap() or {}
        adj = palt_adjustments(font)
        hmtx = font["hmtx"]
        advances = {name: int(hmtx[name][0]) for name in set(cmap.values())}
    finally:
        font.close()
    packed = (cmap, adj, advances)
    _SOURCE_CACHE[path] = packed
    return packed


def _raw_advance(path: Path, code: int) -> int | None:
    tables = _source_tables(path)
    if tables is None:
        return None
    cmap, _adj, advances = tables
    name = cmap.get(code)
    if name is None:
        return None
    return advances[name]


def _baked_advance(path: Path, code: int) -> int | None:
    tables = _source_tables(path)
    if tables is None:
        return None
    cmap, adj, advances = tables
    name = cmap.get(code)
    if name is None:
        return None
    return advances[name] + int(adj.get(name, (0, 0))[1])


def _hb_font(path: Path) -> hb.Font:
    key = str(path)
    font = _HB.get(key)
    if font is None:
        face = hb.Face(path.read_bytes())
        font = hb.Font(face)
        font.scale = (face.upem, face.upem)
        _HB[key] = font
    return font


def _shape(
    path: Path,
    order: list[str],
    text: str,
    language: str | None = None,
    features: dict | None = None,
    vertical: bool = False,
) -> tuple[list[str], list[int], list[tuple[int, int]]]:
    font = _hb_font(path)
    buf = hb.Buffer()
    buf.add_str(text)
    buf.guess_segment_properties()
    if language:
        buf.language = language
    if vertical:
        buf.direction = "TTB"
        buf.script = "Hani"
        if not language:
            buf.language = "ja"
    hb.shape(font, buf, features or {})
    names = [order[info.codepoint] for info in buf.glyph_infos]
    advances = [int(pos.x_advance) for pos in buf.glyph_positions]
    offsets = [(int(pos.x_offset), int(pos.y_offset)) for pos in buf.glyph_positions]
    return names, advances, offsets


def _add(checks: list[dict], status: str, name: str, detail: str) -> None:
    checks.append({"status": status, "name": name, "detail": detail})


def _vendor(font) -> str:
    raw = font["OS/2"].achVendID
    if isinstance(raw, bytes):
        raw = raw.decode("latin1", errors="replace")
    return str(raw).strip("\x00").strip()


def _english_names(font) -> dict[int, str]:
    return {
        rec.nameID: rec.toUnicode()
        for rec in font["name"].names
        if rec.platformID == 3 and rec.langID == 0x409
    }


def _japanese_names(font) -> dict[int, str]:
    return {
        rec.nameID: rec.toUnicode()
        for rec in font["name"].names
        if rec.platformID == 3 and rec.langID == 0x411
    }


def _layout_state(font, table_name: str) -> tuple[bool, str]:
    if table_name not in font:
        return False, "無い"
    table = font[table_name].table
    scripts = [str(record.ScriptTag) for record in table.ScriptList.ScriptRecord]
    features = [str(record.FeatureTag) for record in table.FeatureList.FeatureRecord]
    langs_ok = True
    for record in table.ScriptList.ScriptRecord:
        langs = [str(item.LangSysTag) for item in record.Script.LangSysRecord]
        if langs != sorted(langs):
            langs_ok = False
    ok = scripts == sorted(scripts) and features == sorted(features) and langs_ok
    return ok, f"script {' '.join(scripts)} / feature {' '.join(features)}"


def _feature_tags(font) -> set[str]:
    found = set()
    for table_name in ("GSUB", "GPOS"):
        if table_name not in font:
            continue
        for record in font[table_name].table.FeatureList.FeatureRecord:
            found.add(str(record.FeatureTag).strip())
    return found


def _advance_row(label: str, actual: int | None, expected: int | None, why: str) -> dict:
    if actual is None:
        status = "fail"
    elif expected is None:
        status = "note"
    elif actual == expected:
        status = "pass"
    else:
        status = "fail"
    return {"label": label, "actual": actual, "expected": expected, "why": why, "status": status}


def _group(checks: list[dict], name: str, rows: list[dict], extra_fail: str = "") -> None:
    if not rows and not extra_fail:
        return
    bad = [row for row in rows if row["status"] != "pass"]
    if extra_fail:
        status = "fail"
    elif any(row["status"] == "fail" for row in bad):
        status = "fail"
    elif bad:
        status = "note"
    else:
        status = "pass"
    shown = bad or rows
    detail = " ".join(
        f"{row['label']}:{row['actual']}"
        + ("" if row["status"] == "pass" else f"!={row['expected']}")
        for row in shown
    )
    if extra_fail:
        detail = f"{detail} {extra_fail}".strip()
    _add(checks, status, name, detail)


def _blank_face(style: str, weight: int, recipe: dict) -> dict:
    kanji = recipe.get("sources", {}).get("kanji_file") or {}
    kana = recipe.get("sources", {}).get("kana_master") or {}
    kanji_name = str(kanji.get(str(weight), kanji.get(weight, "")))
    kana_name = str(kana.get(str(weight), kana.get(weight, "")))
    return {
        "style": style,
        "weight": weight,
        "masters": f"漢字 {kanji_name} / 仮名 {kana_name}",
        "sha256": "",
        "glyphs": "",
        "cmap": "",
        "codes": None,
        "fs_text": "",
        "samples": {},
        "kern_slash": "",
        "origin_text": "",
        "side_text": "",
        "a_ymax": None,
        "kanji_ymax": None,
        "upem": None,
        "metrics": None,
        "advances": [],
        "kern_rows": [],
        "locl_names": {},
        "checks": [],
        "verdict": "fail",
    }


def _measured_advance(font, cmap: dict, code: int) -> int | None:
    name = cmap.get(code)
    if name is None:
        return None
    return int(font["hmtx"][name][0])


def _fill_face(face: dict, path: Path, spec: dict, recipe: dict) -> None:
    font = TTFont(path)
    try:
        _fill_open_face(face, font, path, spec, recipe)
    finally:
        font.close()


def _fill_open_face(face: dict, font, path: Path, spec: dict, recipe: dict) -> None:
    checks = face["checks"]
    style = face["style"]
    weight = face["weight"]
    cmap = font.getBestCmap() or {}
    order = font.getGlyphOrder()
    hmtx = font["hmtx"]
    upem = int(font["head"].unitsPerEm)
    face["upem"] = upem
    face["glyphs"] = int(font["maxp"].numGlyphs)
    face["cmap"] = len(cmap)
    face["codes"] = set(cmap)
    face["metrics"] = _read_metrics(path, style)
    _add(checks, "pass" if upem == int(recipe["metrics"]["upm"]) else "fail", "UPM", str(upem))
    _add(
        checks,
        "pass" if face["glyphs"] <= 65535 else "fail",
        "グリフ数",
        f"{face['glyphs']} cmap {face['cmap']}",
    )
    tags = _feature_tags(font)
    required = [str(item) for item in recipe["features"]["required"]]
    missing = [item for item in required if item not in tags]
    _add(checks, "pass" if not missing else "fail", "必須機能", "無い " + ",".join(missing) if missing else " ".join(required))
    banned = set(recipe["policy"].get("drop_features") or []) | set(recipe["features"]["omit"])
    still = sorted(banned & tags)
    _add(checks, "pass" if not still else "fail", "外す機能", "残っている " + ",".join(still) if still else "残っていない")
    for table_name in ("GSUB", "GPOS"):
        ok, detail = _layout_state(font, table_name)
        _add(checks, "pass" if ok else "fail", f"{table_name} の並び", detail)
    os2 = font["OS/2"]
    bits = int(os2.fsSelection)
    bold_bit = bool(bits & (1 << 5))
    regular_bit = bool(bits & (1 << 6))
    use_typo = bool(bits & (1 << 7))
    if style == "Bold":
        style_ok = bold_bit and not regular_bit
    elif style == "Regular":
        style_ok = regular_bit and not bold_bit
    else:
        # 非 RIBBI の bit 6 は上流と異なる暫定値。Windows の承認前は合格条件にしない。
        style_ok = not bold_bit
    style_ok = style_ok and use_typo == bool(recipe["names"]["use_typo_metrics"])
    face["fs_text"] = f"0x{bits:X}"
    _add(checks, "pass" if style_ok else "fail", "fsSelection", face["fs_text"] + (" USE_TYPO" if use_typo else " USE_TYPO オフ"))
    weight_ok = int(os2.usWeightClass) == weight
    _add(checks, "pass" if weight_ok else "fail", "usWeightClass", str(os2.usWeightClass))
    vendor = _vendor(font)
    vendor_ok = vendor == str(recipe["names"]["vendor_id"]) and int(os2.fsType) == int(recipe["names"]["fs_type"])
    _add(checks, "pass" if vendor_ok else "fail", "ベンダ", f"{vendor} fsType {os2.fsType}")
    _check_names(checks, font, recipe, spec)
    if recipe["policy"].get("kana_fit") == "palt":
        copyright = _english_names(font).get(0, "")
        need = ("adobe.com", "welai/glow-sans", "MPLUS_FONTS", "notofonts/symbols")
        lacked = [item for item in need if item not in copyright]
        _add(checks, "pass" if not lacked else "fail", "著作権表示", "足りない " + ", ".join(lacked) if lacked else "Adobe / Glow / M+ / Symbols")
    kana_path = _source_path(recipe, "kana", spec)
    kanji_path = _source_path(recipe, "kanji", spec)
    rows = _advance_rows(font, cmap, recipe, upem, kana_path, kanji_path)
    face["advances"] = rows
    face["samples"] = {row["label"]: row["actual"] for row in rows}
    _group(checks, "仮名の送り", [row for row in rows if row["why"] == "仮名の palt"])
    _group(checks, "約物の送り", [row for row in rows if row["why"] == "約物の palt"])
    digit_rows = [row for row in rows if row["why"] == "全角数字 0.85 em"]
    digit_values = [row["actual"] for row in digit_rows]
    extra = "" if len(set(digit_values)) <= 1 else "10字の幅が揃っていない"
    _group(checks, "全角数字", digit_rows, extra)
    _group(checks, "空白", [row for row in rows if row["why"] in {"全角空白", "半角空白"}])
    half_rows = [row for row in rows if row["why"] == "半角数字"]
    half_values = [row["actual"] for row in half_rows]
    extra = "" if len(set(half_values)) <= 1 else "10字の幅が揃っていない"
    _group(checks, "半角数字", half_rows, extra)
    _group(checks, "1 em", [row for row in rows if row["why"] == "1 em"])
    _group(checks, "半角英字", [row for row in rows if row["why"] == "半角英字"])
    _check_shared_dot(checks, font, cmap)
    _check_kern(checks, face, font, cmap, path, order)
    _check_locl(checks, face, cmap, path, order, style)
    _check_marks(checks, path, order)
    _check_vertical(checks, face, font, cmap, path, order)
    _check_sides(checks, face, font, cmap, recipe)
    _check_vorg(checks, font)
    _check_woff(checks, font, path)


def _check_names(checks: list[dict], font, recipe: dict, spec: dict) -> None:
    english = _english_names(font)
    japanese = _japanese_names(font)
    family = str(recipe["names"]["family_en"])
    family_ja = str(recipe["names"]["family_ja"])
    style = str(spec["style"])
    ribbi = bool(spec["ribbi"])
    name1 = english.get(1, "")
    name16 = english.get(16, "")
    if ribbi:
        ok = name1 == family and name16 == family
    else:
        ok = name1 == f"{family} {style}" and name16 == family
    excluded = str(recipe["names"]["name_id_1_excludes"])
    ok = ok and excluded not in name1 and japanese.get(16, "") == family_ja
    _add(checks, "pass" if ok else "fail", "名前", f"ID1 {name1} / ID16 {name16} / ja16 {japanese.get(16, '')}")


def _advance_rows(font, cmap: dict, recipe: dict, upem: int, kana_path: Path, kanji_path: Path) -> list[dict]:
    palt = recipe["policy"].get("kana_fit") == "palt"
    rows = []
    for char in "永漢":
        rows.append(_advance_row(char, _measured_advance(font, cmap, ord(char)), upem, "1 em"))
    full_em = recipe["metrics"].get("fullwidth_alnum_advance_em", recipe["metrics"].get("fullwidth_advance_em", 1))
    rows.append(_advance_row("Ａ", _measured_advance(font, cmap, ord("Ａ")), int(round(float(full_em) * upem)), "1 em"))
    if palt:
        for char in KANA_SAMPLES:
            rows.append(_advance_row(char, _measured_advance(font, cmap, ord(char)), _baked_advance(kana_path, ord(char)), "仮名の palt"))
        for char in PUNCT_SAMPLES:
            rows.append(_advance_row(char, _measured_advance(font, cmap, ord(char)), _baked_advance(kanji_path, ord(char)), "約物の palt"))
    digit_em = recipe["metrics"].get("fullwidth_digit_advance_em")
    if recipe["policy"].get("fullwidth_digits") == "trim" and digit_em is not None:
        target = int(round(float(digit_em) * upem))
        for char in "０１２３４５６７８９":
            rows.append(_advance_row(char, _measured_advance(font, cmap, ord(char)), target, "全角数字 0.85 em"))
    space_em = recipe["metrics"].get("ideographic_space_advance_em")
    if space_em is not None:
        rows.append(
            _advance_row("全角空白", _measured_advance(font, cmap, 0x3000), int(round(float(space_em) * upem)), "全角空白")
        )
    if recipe["policy"].get("latin") == "base":
        rows.append(_advance_row("半角空白", _measured_advance(font, cmap, 0x20), _raw_advance(kanji_path, 0x20), "半角空白"))
        rows.append(_advance_row("H", _measured_advance(font, cmap, ord("H")), _raw_advance(kanji_path, ord("H")), "半角英字"))
    if recipe["policy"].get("digits") == "base":
        for char in "0123456789":
            rows.append(_advance_row(char, _measured_advance(font, cmap, ord(char)), _raw_advance(kanji_path, ord(char)), "半角数字"))
    return rows


def _check_shared_dot(checks: list[dict], font, cmap: dict) -> None:
    dot = cmap.get(0x30FB)
    hyphen = cmap.get(0x2027)
    if dot is None or hyphen is None:
        _add(checks, "note", "中黒", "U+30FB か U+2027 が cmap に無い")
        return
    left = int(font["hmtx"][dot][0])
    right = int(font["hmtx"][hyphen][0])
    same = "同一グリフ" if dot == hyphen else "別グリフ"
    ok = left == right
    _add(checks, "pass" if ok else "fail", "中黒", f"U+30FB {left} U+2027 {right} {same}")


def _check_kern(checks: list[dict], face: dict, font, cmap: dict, path: Path, order: list[str]) -> None:
    pairs = extract_kern_pairs(font)
    rows = []
    failed = False
    for first, second in KERN_PROBES:
        name1 = cmap.get(ord(first))
        name2 = cmap.get(ord(second))
        if name1 is None or name2 is None:
            rows.append({"pair": first + second, "value": None, "raw": None, "shaped": None})
            failed = True
            continue
        value = int(pairs.get((name1, name2), 0))
        raw = int(font["hmtx"][name1][0])
        _names, advances, _offsets = _shape(path, order, first + second)
        shaped = advances[0] if advances else None
        if shaped != raw + value or (first == "/" and value == 0):
            failed = True
        rows.append({"pair": first + second, "value": value, "raw": raw, "shaped": shaped})
    face["kern_rows"] = rows
    slash = next((row for row in rows if row["pair"] == "/A"), None)
    face["kern_slash"] = "" if slash is None or slash["value"] is None else f"{slash['value']:+d}"
    detail = " ".join(
        f"{row['pair']} {row['value']} 素{row['raw']} 組版{row['shaped']}" for row in rows
    )
    _add(checks, "fail" if failed else "pass", "kern", detail)


def _check_locl(checks: list[dict], face: dict, cmap: dict, path: Path, order: list[str], style: str) -> None:
    names_by_lang = {}
    for language, label in LOCL_LANGS:
        names, _adv, _off = _shape(path, order, LOCL_TEXT, language=language or None)
        names_by_lang[label] = names
    face["locl_names"] = names_by_lang
    if any(len(names) != len(LOCL_TEXT) for names in names_by_lang.values()):
        _add(checks, "fail", "locl", "シェーピング結果の文字数が違う")
        return
    default = names_by_lang["指定なし"]
    cmap_names = [cmap.get(ord(char)) for char in LOCL_TEXT]
    failed = default != names_by_lang["ja"] or default != cmap_names
    zhs = names_by_lang["zh-Hans"]
    for index in (0, 2, 3, 4):
        if default[index] == zhs[index]:
            failed = True
    for label in ("zh-Hant", "zh-HK", "ko"):
        if names_by_lang[label] == default:
            failed = True
    detail = " / ".join(f"{label} {' '.join(names)}" for label, names in names_by_lang.items())
    _add(checks, "fail" if failed else "pass", "locl", detail)
    if style == "Regular":
        bone = cmap.get(ord("骨"))
        shared = sorted(code for code, name in cmap.items() if name == bone) if bone else []
        if len(shared) > 1:
            listed = " ".join(f"U+{code:04X}" for code in shared[:6])
            _add(checks, "note", "骨の既定", f"{bone} を {listed} が共有している")


def _check_marks(checks: list[dict], path: Path, order: list[str]) -> None:
    names, _adv, _off = _shape(path, order, "か\u3099")
    _add(checks, "pass" if len(names) == 1 else "fail", "ccmp", f"{len(names)} グリフ {' '.join(names)}")
    on = _shape(path, order, "e\u031b\u031b")
    off = _shape(path, order, "e\u031b\u031b", features={"mkmk": False})
    moved = len(on[2]) == 3 and on[2][-1] != off[2][-1]
    _add(
        checks,
        "pass" if moved else "fail",
        "mkmk",
        f"オン {on[2][-1] if on[2] else ''} / オフ {off[2][-1] if off[2] else ''}",
    )


def _check_vertical(checks: list[dict], face: dict, font, cmap: dict, path: Path, order: list[str]) -> None:
    name = cmap.get(ord("あ"))
    origin = None
    want = int(font["OS/2"].sTypoAscender)
    if name and "vmtx" in font and name in font["vmtx"].metrics:
        glyph = font["glyf"][name]
        ymax = None if glyph.yMax is None else int(glyph.yMax)
        tsb = int(font["vmtx"].metrics[name][1])
        if ymax is not None:
            origin = tsb + ymax
    face["origin_text"] = "" if origin is None else str(origin)
    _add(
        checks,
        "pass" if origin == want else "fail",
        "縦原点",
        f"あ {origin} sTypoAscender {want}",
    )
    sample = "「ー、"
    horizontal, _a, _b = _shape(path, order, sample)
    vertical, _c, _d = _shape(path, order, sample, vertical=True)
    changed = horizontal != vertical and len(horizontal) == len(vertical)
    _add(checks, "pass" if changed else "fail", "縦書き代替", f"横 {' '.join(horizontal)} / 縦 {' '.join(vertical)}")
    if name and name in font["glyf"]:
        glyph = font["glyf"][name]
        face["a_ymax"] = None if glyph.yMax is None else int(glyph.yMax)
    kanji = cmap.get(ord("漢"))
    if kanji and kanji in font["glyf"] and font["glyf"][kanji].yMax is not None:
        face["kanji_ymax"] = int(font["glyf"][kanji].yMax)


def _check_sides(checks: list[dict], face: dict, font, cmap: dict, recipe: dict) -> None:
    warn_at = int(recipe["metrics"].get("min_sidebearing_warn", 10))
    warned = 0
    worst = None
    glyf = font["glyf"]
    hmtx = font["hmtx"]
    for code in sorted(range_codes(recipe["kana"]["ranges"])):
        name = cmap.get(code)
        if name is None or name not in glyf:
            continue
        glyph = glyf[name]
        if glyph.numberOfContours == 0 or glyph.xMax is None or glyph.xMin is None:
            continue
        advance, lsb = hmtx[name]
        rsb = int(advance) - int(lsb) - (int(glyph.xMax) - int(glyph.xMin))
        margin = min(int(lsb), rsb)
        if margin < warn_at:
            warned += 1
            if worst is None or margin < worst[0]:
                worst = (margin, chr(code), "LSB" if int(lsb) <= rsb else "RSB")
    face["side_text"] = str(warned)
    if worst is None:
        _add(checks, "pass", "仮名の側辺", f"{warn_at} 未満は 0")
        return
    _add(
        checks,
        "note",
        "仮名の側辺",
        f"{warned} 字が {warn_at} 未満。最小は {worst[1]} の {worst[2]} {worst[0]}。送りは変えていない。約物は数えていない",
    )


def _check_vorg(checks: list[dict], font) -> None:
    if "VORG" not in font:
        _add(checks, "note", "VORG", "テーブルは無い。縦原点は vmtx と yMax で見ている")
        return
    table = font["VORG"]
    default = getattr(table, "defaultVertOriginY", "")
    records = len(getattr(table, "VOriginRecords", []) or [])
    _add(checks, "note", "VORG", f"default {default} records {records}")


def _check_woff(checks: list[dict], font, path: Path) -> None:
    index_path = path.parent / "web" / "index.json"
    style = path.stem.split("-", 1)[1]
    if not index_path.is_file():
        _add(checks, "fail", "WOFF2", "分割が無い")
        return
    entry = json.loads(index_path.read_text(encoding="utf-8")).get(style)
    if not entry:
        _add(checks, "fail", "WOFF2", "この面の分割が無い")
        return
    codes: list[int] = []
    missing = []
    for item in entry["slices"]:
        if not (path.parent / "web" / item["file"]).is_file():
            missing.append(item["file"])
        codes.extend(int(code) for code in item["unicodes"])
    cmap = set(font.getBestCmap() or {})
    same = not missing and set(codes) == cmap and len(codes) == len(cmap)
    if same:
        detail = f"{len(entry['slices'])} 枚。cmap の和が TTF と一致"
    elif missing:
        detail = "無い " + " ".join(missing[:4])
    else:
        detail = "TTF と違う"
    _add(checks, "pass" if same else "fail", "WOFF2", detail)


def _flag(checks: list[dict], name: str) -> str:
    for item in checks:
        if item["name"] == name:
            return item["status"].upper()
    return ""


def _symbol_notes(face: dict) -> None:
    codes = face.get("codes") or set()
    if not codes:
        return
    if ord("々") not in codes:
        _add(face["checks"], "fail", "々", "cmap に無い")
    missing = [char for char in SYMBOL_PROBE if ord(char) not in codes and char != "々"]
    if missing:
        _add(face["checks"], "note", "記号の未収録", " ".join(missing))
    else:
        _add(face["checks"], "pass", "記号の未収録", "見本に置いた記号は cmap にある")
    present_emoji = [char for char in EMOJI_PROBE if ord(char) in codes]
    if present_emoji:
        _add(face["checks"], "note", "絵文字", "cmap にある " + " ".join(present_emoji))
    else:
        _add(face["checks"], "note", "絵文字", "見本の絵文字は cmap に無い。仕様どおり OS へ落とす")
    missing_kao = []
    for char in dict.fromkeys(KAOMOJI):
        if char.isspace() or ord(char) < 128 or ord(char) in codes:
            continue
        missing_kao.append(char)
    if missing_kao:
        _add(face["checks"], "note", "顔文字の未収録", " ".join(f"{char} U+{ord(char):04X}" for char in missing_kao))


def _audit(recipe: dict) -> dict:
    logging.getLogger("fontTools").setLevel(logging.ERROR)
    present = {int(item) for item in recipe["weights"]["present"]}
    specs = [spec for spec in weight_specs(recipe) if int(spec["class"]) in present]
    directory = dist_dir(str(recipe["id"]))
    paths = {}
    if directory.is_dir():
        for path in directory.glob("RitsuSansUIJP-*.ttf"):
            paths[path.stem.split("-", 1)[1]] = path
    family: list[dict] = []
    missing = [str(spec["style"]) for spec in specs if str(spec["style"]) not in paths]
    _add(family, "pass" if not missing else "fail", "公開面", "足りない " + "、".join(missing) if missing else f"{len(specs)} 面")
    known = {str(spec["style"]) for spec in specs}
    extra = sorted(name for name in paths if name not in known)
    if extra:
        _add(family, "note", "余分な TTF", " ".join(extra))
    faces = []
    for spec in specs:
        path = paths.get(str(spec["style"]))
        if path is None:
            continue
        print(f"audit {spec['style']}", file=sys.stderr, flush=True)
        face = _blank_face(str(spec["style"]), int(spec["class"]), recipe)
        face["sha256"] = _sha256(path)
        try:
            _fill_face(face, path, spec, recipe)
        except Exception as exc:
            _add(face["checks"], "fail", "読取", f"{type(exc).__name__}: {exc}")
        face["verdict"] = "fail" if any(item["status"] == "fail" for item in face["checks"]) else "pass"
        faces.append(face)
    _family_relations(family, faces, recipe)
    regular = next((face for face in faces if face["weight"] == 400), faces[0] if faces else None)
    if regular is not None:
        _symbol_notes(regular)
        regular["verdict"] = "fail" if any(item["status"] == "fail" for item in regular["checks"]) else "pass"
    for face in faces:
        face.pop("codes", None)
    measured = family + [item for face in faces for item in face["checks"]]
    return {"family": family, "faces": faces, "regular": regular, "measured": measured, "gates": GATES}


def _family_relations(family: list[dict], faces: list[dict], recipe: dict) -> None:
    code_sets = [face.get("codes") for face in faces]
    if faces and all(item is not None for item in code_sets):
        same = len({frozenset(item) for item in code_sets}) == 1
        _add(family, "pass" if same else "fail", "cmap の一致", f"{len(faces)} 面 {len(code_sets[0])} 字" if same else "ウェイト間で違う")
    elif faces:
        _add(family, "fail", "cmap の一致", "読めていない面がある")
    counts = [face["glyphs"] for face in faces if isinstance(face["glyphs"], int)]
    if len(counts) == len(faces) and counts:
        same = len(set(counts)) == 1
        _add(family, "pass" if same else "fail", "グリフ数の一致", " ".join(str(item) for item in counts))
    by_weight = {face["weight"]: face for face in faces}
    if 350 in by_weight and 400 in by_weight:
        left = by_weight[350]
        right = by_weight[400]
        advance_ok = left["samples"].get("あ") == right["samples"].get("あ") and left["samples"].get("あ") is not None
        ymax_ok = left["a_ymax"] == right["a_ymax"] and left["a_ymax"] is not None
        _add(
            family,
            "pass" if advance_ok and ymax_ok else "fail",
            "350 と 400 の仮名",
            f"あ {left['samples'].get('あ')} / {right['samples'].get('あ')} yMax {left['a_ymax']} / {right['a_ymax']}",
        )
        _add(
            family,
            "note",
            "350 と 400 の漢字",
            f"漢の yMax {left['kanji_ymax']} / {right['kanji_ymax']}",
        )
    if 900 in {int(item) for item in recipe["weights"]["present"]}:
        _add(family, "note", "900 の仮名", "仮名マスターは ExtraBold、漢字は Heavy。黒みの差はウェイトの見本で見る")


def _table(headers: list[str], rows: list[tuple[str, list[object]]]) -> str:
    head = "".join(f"<th>{_e(item)}</th>" for item in headers)
    body = []
    for status, cells in rows:
        tds = "".join(f"<td>{_e(cell)}</td>" for cell in cells)
        body.append(f'<tr class="{_e(status)}">{tds}</tr>')
    return (
        '<div class="scroll"><table class="audit"><thead><tr>'
        + head
        + "</tr></thead><tbody>"
        + "".join(body)
        + "</tbody></table></div>"
    )


def _checks_table(checks: list[dict]) -> str:
    rows = [(item["status"], [item["status"].upper(), item["name"], item["detail"]]) for item in checks]
    return _table(["結果", "項目", "内容"], rows)


def _verdict_html(checks: list[dict]) -> str:
    fails = [item for item in checks if item["status"] == "fail"]
    if not checks:
        return '<p class="verdict fail">測定していない。</p>'
    if fails:
        unique = []
        for item in fails:
            if item["name"] not in unique:
                unique.append(item["name"])
        shown = "、".join(unique[:8])
        extra = "" if len(unique) <= 8 else f" ほか {len(unique) - 8}"
        text = f"測定 {len(checks)} 件のうち FAIL が {len(fails)} 件（{shown}{extra}）。未実施は合格に数えない。"
        kind = "fail"
    else:
        text = f"測定 {len(checks)} 件に FAIL は無い。未実施の OTS、FontBakery、実機、2 回ビルドは合格に数えない。"
        kind = "pass"
    return f'<p class="verdict {kind}">{_e(text)}</p>'


def _summary_table(faces: list[dict]) -> str:
    if not faces:
        return "<p>TTF が無い。build のあと specimen を再実行すると、ここに測定が入る。</p>"
    headers = ["面", "グリフ", "cmap", "fsSelection", "漢", "あ", "、", "０", "全角空白", "0", "/A", "locl", "ccmp", "mkmk", "原点", "仮名側辺", "判定"]
    rows = []
    for face in faces:
        rows.append(
            (
                face["verdict"],
                [
                    f"{face['style']} {face['weight']}",
                    face["glyphs"],
                    face["cmap"],
                    face["fs_text"],
                    face["samples"].get("漢", ""),
                    face["samples"].get("あ", ""),
                    face["samples"].get("、", ""),
                    face["samples"].get("０", ""),
                    face["samples"].get("全角空白", ""),
                    face["samples"].get("0", ""),
                    face["kern_slash"],
                    _flag(face["checks"], "locl"),
                    _flag(face["checks"], "ccmp"),
                    _flag(face["checks"], "mkmk"),
                    face["origin_text"],
                    face["side_text"],
                    face["verdict"].upper(),
                ],
            )
        )
    return _table(headers, rows)


def _advance_table(face: dict | None) -> str:
    if face is None or not face["advances"]:
        return "<p>送りの測定は、TTF が無いので出ていない。</p>"
    upem = face["upem"] or 1
    rows = []
    for item in face["advances"]:
        if item["label"] in set("１２３４５６７８９") or item["label"] in set("123456789"):
            continue
        actual = item["actual"]
        em = "" if actual is None or not upem else f"{actual / upem:.3f}"
        rows.append((item["status"], [item["label"], actual if actual is not None else "—", em, item["expected"] if item["expected"] is not None else "—", item["status"].upper(), item["why"]]))
    return _table(["文字", "送り", "em", "期待", "結果", "根拠"], rows)


def _kern_note(face: dict | None) -> str:
    if face is None or not face["kern_rows"]:
        return "<p>カーニングの測定は、TTF が無いので出ていない。</p>"
    lines = []
    for row in face["kern_rows"]:
        lines.append(f"{row['pair']}  kern {row['value']}  素の送り {row['raw']}  組版 {row['shaped']}")
    return f'<p class="measure">{_e(chr(10).join(lines))}</p>'


def _locl_table(face: dict | None) -> str:
    if face is None or not face["locl_names"]:
        return "<p>locl のグリフ名は、TTF が無いので出ていない。</p>"
    headers = ["文字", *[label for _lang, label in LOCL_LANGS]]
    rows = []
    default = face["locl_names"].get("指定なし") or []
    for index, char in enumerate(LOCL_TEXT):
        cells = [char]
        status = "pass"
        for _lang, label in LOCL_LANGS:
            names = face["locl_names"].get(label) or []
            if index >= len(names):
                cells.append("—")
                status = "fail"
                continue
            name = names[index]
            cells.append(name)
            if (
                label == "zh-Hans"
                and index in {0, 2, 3, 4}
                and index < len(default)
                and name == default[index]
            ):
                status = "fail"
        rows.append((status, cells))
    return _table(headers, rows)


def _mark_note(face: dict | None) -> str:
    if face is None:
        return ""
    lines = [f"{item['name']} {item['status'].upper()} {item['detail']}" for item in face["checks"] if item["name"] in {"ccmp", "mkmk"}]
    if not lines:
        return ""
    return f'<p class="measure">{_e(chr(10).join(lines))}</p>'


def _digit_note(face: dict | None) -> str:
    if face is None:
        return "<p>tnum、pnum、zero はこのフォントに入れていない。CSS で指定しても字形も幅も変わらない。変わって見えるときは別のフォントへ落ちている。</p>"
    lines = [f"{item['name']} {item['status'].upper()} {item['detail']}" for item in face["checks"] if item["name"] in {"全角数字", "半角数字"}]
    lines.append("tnum、pnum、zero は機能表に無い。下の CSS 指定で字形や幅が変われば、別のフォントへ落ちている。")
    return f'<p class="measure">{_e(chr(10).join(lines))}</p>'


def _vert_note(face: dict | None) -> str:
    if face is None:
        return ""
    lines = [f"{item['name']} {item['status'].upper()} {item['detail']}" for item in face["checks"] if item["name"] in {"縦原点", "縦書き代替", "VORG"}]
    if not lines:
        return ""
    return f'<p class="measure">{_e(chr(10).join(lines))}</p>'


def _symbol_note(face: dict | None) -> str:
    if face is None:
        return ""
    lines = [
        f"{item['name']} {item['status'].upper()} {item['detail']}"
        for item in face["checks"]
        if item["name"] in {"々", "記号の未収録", "絵文字", "顔文字の未収録"}
    ]
    if not lines:
        return ""
    return f'<p class="measure">{_e(chr(10).join(lines))}</p>'


def _weight_blocks(faces: list[dict], audit_faces: list[dict]) -> str:
    by_weight = {face["weight"]: face for face in audit_faces}
    if not faces and not audit_faces:
        return "<p>ウェイトの見本は、ビルドした面があるとここに出る。</p>"
    source = faces or [{"style": face["style"], "class": face["weight"]} for face in audit_faces]
    line = "くぽプー、！？〜　あア永漢　H0０　が【】"
    blocks = []
    for face in source:
        weight = int(face["class"])
        measured = by_weight.get(weight)
        label = f"{face['style']} {weight}"
        if measured is not None:
            label += f"　{measured['masters']}　あ {measured['samples'].get('あ', '')}　漢 {measured['samples'].get('漢', '')}"
        blocks.append(
            '<div class="card">'
            f'<p class="label">{_e(label)}　line-height:normal</p>'
            f'<p class="sample base" style="font-weight:{weight}">{_e(line)}</p>'
            f'<div class="sample stripes" style="font-weight:{weight};line-height:normal">{_e(LEADING)}</div>'
            "</div>"
        )
    return "".join(blocks)


def _log_html(audit: dict) -> str:
    parts = [_checks_table(audit["family"])]
    for face in audit["faces"]:
        parts.append(f"<h3>{_e(face['style'])} {_e(face['weight'])}</h3>")
        parts.append(f'<p class="label">{_e(face["masters"])}</p>')
        parts.append(f'<p class="label">SHA-256 {_e(face["sha256"])}</p>')
        parts.append(_checks_table(face["checks"]))
    return "".join(parts)


def _metrics_html(metrics: dict | None) -> str:
    if metrics is None:
        return "<p>TTF が無いので、行箱の数値は出ていない。</p>"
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
        ("OS/2 Typo ascender", metrics["typoAscender"], metrics["typoAscender"] / upem),
        ("OS/2 Typo descender", metrics["typoDescender"], metrics["typoDescender"] / upem),
        ("OS/2 Typo lineGap", metrics["typoLineGap"], metrics["typoLineGap"] / upem),
        ("OS/2 Typo 行箱", typo_units, typo_units / upem),
        ("OS/2 Win ascent", metrics["winAscent"], metrics["winAscent"] / upem),
        ("OS/2 Win descent", metrics["winDescent"], metrics["winDescent"] / upem),
        ("OS/2 Win 行箱", win_units, win_units / upem),
    ]
    body = _table(
        ["項目", "units", "em"],
        [("note", [name, units, f"{em:.3f}"]) for name, units, em in rows],
    )
    typo = "オン" if metrics["useTypo"] else "オフ"
    return body + f"<p>USE_TYPO_METRICS は{typo}。hhea、OS/2 Typo、OS/2 Win はフォント内部の行箱。</p>"


def _card(label: str, detail: str, line_height: str, text: str) -> str:
    caption = label if not detail else f"{label}　{detail}"
    style = f' style="line-height:{_e(line_height)}"' if line_height else ""
    return (
        '<div class="card">'
        f'<p class="label">{_e(caption)}</p>'
        f'<div class="sample stripes"{style}>{_e(text)}</div>'
        "</div>"
    )


def _leading_html(metrics: dict | None) -> str:
    cards = []
    if metrics is not None:
        upem = metrics["upem"]
        cards.append(
            _card(
                "hhea",
                f"{hhea_line_em(metrics['ascent'], metrics['descent'], metrics['lineGap'], upem):.3f} em",
                f"{hhea_line_em(metrics['ascent'], metrics['descent'], metrics['lineGap'], upem):.3f}",
                LEADING,
            )
        )
        typo = hhea_line_em(metrics["typoAscender"], metrics["typoDescender"], metrics["typoLineGap"], upem)
        cards.append(_card("OS/2 Typo", f"{typo:.3f} em", f"{typo:.3f}", LEADING))
        win = win_line_em(metrics["winAscent"], metrics["winDescent"], upem)
        cards.append(_card("OS/2 Win", f"{win:.3f} em", f"{win:.3f}", LEADING))
    cards.append(_card("line-height: normal", "ブラウザが採用した行箱", "normal", LEADING))
    for value, detail in (("1", "font-size と同じ"), ("1.15", "詰めた UI"), ("1.3", ""), ("1.5", ""), ("1.7", "")):
        cards.append(_card(value, detail, value, LEADING))
    cards.append(_card("スライダーの行間", "上の操作に従う", "", LEADING))
    return "".join(cards)


def _locl_visual() -> str:
    blocks = []
    for language, label in LOCL_LANGS:
        attr = ' lang="und"' if not language else f' lang="{_e(language)}"'
        blocks.append(f'<p class="label">{_e(label)}</p><p class="sample large"{attr}>{_e(LOCL_TEXT)}</p>')
    return "".join(blocks)


def _marks() -> str:
    nfd = unicodedata.normalize("NFD", VOICED)
    return f"NFC　{VOICED}\nNFD　{nfd}\n重ね　か\u3099　e\u0301\u0323　e\u031b\u031b"


def _intro(recipe: dict, faces: list[dict], audit: dict) -> str:
    loaded = "、".join(f"{face['style']} {int(face['class'])}" for face in faces) or "なし"
    if recipe["policy"].get("kana_fit") == "palt":
        body = (
            f"プリセット {_e(recipe['id'])}。状態 {_e(recipe['status'])}。"
            "仮名199字はヒカリ角ゴ Condensed の輪郭と palt を一度焼いた送り。"
            "和文約物は源ノ角ゴシックの輪郭と palt。漢字は 1 em。"
            "全角数字と全角空白は 0.85 em。半角英数字は源ノ角ゴシック JP のまま。"
            "言語を指定しない locl は日本語。"
            f"読み込む面: {_e(loaded)}。"
        )
    else:
        body = (
            f"プリセット {_e(recipe['id'])}。状態 {_e(recipe['status'])}。"
            "このページの送りの合否は、palt を焼く製品候補の契約で付けている。"
            f"読み込む面: {_e(loaded)}。"
        )
    method = (
        "ブラウザはこのページの分割した WOFF2 を組む。fsSelection、送り、locl、カーニング、結合、縦原点は、"
        "specimen 実行時の TTF を fontTools と HarfBuzz で測っている。"
        "file:// でフォントが読めないときは、リポジトリ直下で静的サーバを起動して開く。"
    )
    return f"<p class=\"note\">{body}</p><p class=\"note\">{method}</p>{_verdict_html(audit['measured'])}"


def _width_note(recipe: dict) -> str:
    if recipe["policy"].get("kana_fit") == "palt":
        return "赤線は 1 em。仮名と約物は palt を一度焼いた送りで、漢字の線には乗らない。下の 0.85 em の線は全角数字と全角空白用。半角英数字は比例なので線に乗らない。"
    return "赤線は 1 em。約物の幅もこの目盛りで見る。このプリセットは palt 焼きではない。"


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
    chunks = []
    for preset in presets:
        family = _family(preset["id"])
        sliced = []
        for face in preset["faces"]:
            if face.get("slices"):
                sliced.append({"weight": int(face["class"]), "slices": face["slices"]})
                continue
            if face.get("woff") is None:
                continue
            chunks.append(
                "@font-face {\n"
                f'  font-family: "{family}";\n'
                f'  src: url("{_url(face["woff"])}") format("woff2");\n'
                f"  font-weight: {int(face['class'])};\n"
                "  font-style: normal;\n"
                "  font-display: block;\n"
                "}\n"
            )
        if sliced:
            chunks.append(render_css(family, sliced, display="block"))
    return "\n".join(chunks)


def _presets() -> list[dict]:
    root = ROOT / "dist" / "presets"
    found = []
    if root.is_dir():
        directories = sorted((path for path in root.iterdir() if path.is_dir()), key=lambda path: path.name)
        for directory in directories:
            built = _built_faces(directory)
            if built:
                found.append({"id": directory.name, "faces": built})
    return found


def _built_faces(directory: Path) -> list[dict]:
    index = _web_index(directory)
    faces = []
    for spec in weight_specs(load_recipe()):
        face = _face_paths(directory, spec, index)
        if face.get("woff") is not None:
            faces.append(face)
    return faces


def _faces_in(directory: Path, recipe: dict) -> list[dict]:
    present = {int(item) for item in recipe["weights"]["present"]}
    index = _web_index(directory)
    faces = []
    for spec in weight_specs(recipe):
        if int(spec["class"]) not in present:
            continue
        face = _face_paths(directory, spec, index)
        if face.get("woff") is not None or face.get("ttf") is not None:
            faces.append(face)
    return faces


def _web_index(directory: Path) -> dict:
    path = directory / "web" / "index.json"
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _face_paths(directory: Path, spec: dict, index: dict) -> dict:
    style = str(spec["style"])
    ttf = directory / f"RitsuSansUIJP-{style}.ttf"
    entry = index.get(style) or {}
    slices = []
    for item in entry.get("slices") or []:
        file_path = directory / "web" / item["file"]
        if not file_path.is_file():
            continue
        slices.append(
            {
                "index": int(item["index"]),
                "name": item["file"],
                "url": _url(file_path),
                "unicodes": [int(code) for code in item["unicodes"]],
            }
        )
    single = directory / f"RitsuSansUIJP-{style}.woff2"
    woff = directory / "web" / slices[0]["name"] if slices else None
    if woff is None and single.is_file():
        woff = single
    if woff is not None and not woff.is_file():
        woff = None
    return {
        **spec,
        "slices": slices,
        "woff": woff,
        "ttf": ttf if ttf.is_file() else None,
    }


def _weight_options(faces: list[dict], preferred: int) -> str:
    usable = [face for face in faces if face.get("woff")]
    if not usable:
        return '<option value="400">未ビルド</option>'
    options = []
    for face in usable:
        weight = int(face["class"])
        selected = " selected" if weight == preferred else ""
        options.append(f'<option value="{weight}"{selected}>{_e(face["style"])} {weight}</option>')
    return "".join(options)


def _preset_html(presets: list[dict]) -> str:
    if len(presets) < 2:
        return "<p>dist には、この測定の対象にしたプリセットしか無い。</p>"
    text = "くぽプー　あ、い。う！え？お〜\n０１２３４５６７８９\nファイルを保存しますか？"
    articles = []
    for preset in presets:
        family = _family(preset["id"])
        shown = [face for face in preset["faces"] if int(face["class"]) in (400, 700)] or preset["faces"][:1]
        rows = []
        for face in shown:
            weight = int(face["class"])
            rows.append(
                f'<p class="label">{_e(face["style"])} {weight}</p>'
                f'<div class="sample stripes" style="font-weight:{weight}">{_e(text)}</div>'
            )
        articles.append(
            f'<article class="card" style="--family: \'{family}\', sans-serif">'
            f"<h3>プリセット {_e(preset['id'])}</h3>{''.join(rows)}</article>"
        )
    return '<p class="note">測定の対象は、このページを生成したプリセットだけ。ほかのディレクトリは同じ文面の見本で、合否は付けていない。</p><div class="compare">' + "".join(articles) + "</div>"


def specimen_html(recipe: dict | None = None) -> str:
    recipe = recipe or load_recipe()
    directory = dist_dir(str(recipe["id"]))
    faces = _faces_in(directory, recipe)
    presets = _presets()
    audit = _audit(recipe)
    regular = audit["regular"]
    metrics = None if regular is None else regular["metrics"]
    preferred = 400 if any(int(face["class"]) == 400 for face in faces) else (int(faces[0]["class"]) if faces else 400)
    family = _family(str(recipe["id"]))
    return _PAGE.substitute(
        face_css=_face_css(presets),
        family=f"'{family}', sans-serif",
        weight=preferred,
        weight_options=_weight_options(faces, preferred),
        intro=_intro(recipe, faces, audit),
        verdict="",
        summary=_summary_table(audit["faces"]),
        family_table=_checks_table(audit["family"]),
        advance_table=_advance_table(regular),
        width_note=_e(_width_note(recipe)),
        width=_e(WIDTH),
        fw_width=_e(FW_WIDTH),
        ident=_e(IDENT),
        size_line=_e(SIZE_LINE),
        kern_note=_kern_note(regular),
        locl_visual=_locl_visual(),
        locl_table=_locl_table(regular),
        mark_note=_mark_note(regular),
        marks=_e(_marks()),
        digit_note=_digit_note(regular),
        vert_note=_vert_note(regular),
        weights=_weight_blocks(faces, audit["faces"]),
        symbol_note=_symbol_note(regular),
        notation=_e(NOTATION),
        kaomoji=_e(KAOMOJI),
        symbols=_e(" ".join(SYMBOL_PROBE)),
        metrics=_metrics_html(metrics),
        leading=_leading_html(metrics),
        presets=_preset_html(presets),
        log=_log_html(audit),
        gates=_checks_table([{"status": status, "name": name, "detail": detail} for status, name, detail in audit["gates"]]),
        probe=_e(NOTATION + "\n" + "保存しました。\n未保存の変更があります。閉じる前に保存しますか？"),
    )


_PAGE = Template("""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>律ゴシック UI 見本と監査</title>
<style>
:root {
  --bg: #f4f1ea;
  --card: #fff;
  --ink: #1c1b19;
  --label: #5e594f;
  --line: #d5d0c8;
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
body { margin: 0; background: var(--bg); color: var(--ink); font-family: sans-serif; }
.wrap { max-width: 1100px; margin: 0 auto; padding: 0 24px 64px; }
.controls { position: sticky; top: 0; z-index: 2; background: var(--bg); border-bottom: 1px solid var(--line); }
.controls .wrap { display: flex; flex-wrap: wrap; gap: 12px 20px; align-items: center; padding-top: 12px; padding-bottom: 12px; }
label { font-size: 13px; }
nav { margin: 8px 0 20px; font-size: 13px; line-height: 1.9; }
nav a { color: inherit; margin-right: 12px; }
section { scroll-margin-top: 72px; }
h2 { font-size: 16px; margin: 32px 0 8px; }
h3 { font-size: 14px; margin: 20px 0 6px; }
.note, .measure { font-size: 13px; line-height: 1.65; }
.measure { white-space: pre-wrap; font-variant-numeric: tabular-nums; background: var(--card); border: 1px solid var(--line); padding: 10px 12px; }
.verdict { font-size: 15px; padding: 10px 12px; background: var(--card); border: 1px solid var(--line); }
.verdict.fail { border-color: var(--mark); }
.card { background: var(--card); border: 1px solid var(--line); padding: 12px 16px; margin: 8px 0; }
.label { margin: 8px 0 4px; font-size: 12px; color: var(--label); }
.sample, .emgrid, .em85, .vert, table.ui {
  font-family: var(--family);
  font-weight: var(--wght);
  font-synthesis: none;
}
.sample, .vert { font-size: var(--size); line-height: var(--lh); white-space: pre-wrap; margin: 0; }
.sample.large { font-size: 32px; line-height: 1.45; }
.stripes {
  background-image: repeating-linear-gradient(to bottom, transparent 0, transparent calc(1lh - 1px), var(--line) calc(1lh - 1px), var(--line) 1lh);
}
.base { text-decoration: underline; text-decoration-thickness: 1px; text-decoration-color: var(--mark); text-underline-offset: 0; text-decoration-skip-ink: none; }
.clipbox { overflow: hidden; line-height: 1; height: 1lh; white-space: nowrap; }
.emgrid, .em85 {
  line-height: 1.45;
  white-space: pre;
  font-size: 32px;
  margin: 0;
}
.emgrid.ui, .em85.ui { font-size: 16px; }
.emgrid {
  background-image: repeating-linear-gradient(to right, transparent 0, transparent calc(1em - 1px), var(--mark) calc(1em - 1px), var(--mark) 1em);
}
.em85 {
  background-image: repeating-linear-gradient(to right, transparent 0, transparent calc(0.85em - 1px), var(--mark) calc(0.85em - 1px), var(--mark) 0.85em);
}
.vert { writing-mode: vertical-rl; height: 18em; overflow: auto; }
.pair { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.compare { display: flex; gap: 12px; overflow-x: auto; align-items: flex-start; }
.compare article { min-width: 280px; flex: 1; }
.scroll { overflow-x: auto; margin: 8px 0 16px; }
table.audit { border-collapse: collapse; font-size: 12px; width: max-content; min-width: 100%; }
table.audit td, table.audit th, table.ui td, table.ui th {
  border-bottom: 1px solid var(--line);
  text-align: left;
  padding: 4px 12px 4px 0;
  vertical-align: top;
  font-variant-numeric: tabular-nums;
}
tr.fail { box-shadow: inset 3px 0 0 var(--mark); }
tr.note, tr.skip { box-shadow: inset 3px 0 0 var(--line); }
table.ui { border-collapse: collapse; font-size: var(--size); }
img { max-width: 100%; height: auto; background: white; }
textarea { width: 100%; min-height: 7em; font: 14px sans-serif; }
@media (max-width: 800px) { .pair { grid-template-columns: 1fr; } }
</style>
</head>
<body style="--family: $family">
<div class="controls"><div class="wrap">
  <label>サイズ <input id="size" type="range" min="10" max="48" value="16" step="1"> <span id="size-out">16px</span></label>
  <label>行間 <input id="leading" type="range" min="1" max="2.2" value="1.7" step="0.05"> <span id="leading-out">1.70</span></label>
  <label>ウェイト <select id="weight">$weight_options</select></label>
  <label>地 <select id="theme"><option value="light">明</option><option value="dark">暗</option></select></label>
</div></div>
<div class="wrap">
$intro
<nav>
  <a href="#audit">監査</a>
  <a href="#width">字幅</a>
  <a href="#size">サイズ</a>
  <a href="#ident">識別</a>
  <a href="#ui">UI</a>
  <a href="#lead">行間</a>
  <a href="#mix">混植</a>
  <a href="#kern">カーニング</a>
  <a href="#locl">地域</a>
  <a href="#marks">結合</a>
  <a href="#digits">数字</a>
  <a href="#vert">縦書き</a>
  <a href="#weights">ウェイト</a>
  <a href="#symbols">記号</a>
  <a href="#presets">プリセット</a>
  <a href="#images">画像</a>
  <a href="#log">測定</a>
  <a href="#probe">任意</a>
</nav>

<section id="audit">
<h2>監査</h2>
<p class="note">上の一文が、このページの測定結果。FAIL の行は赤線、注記は灰線。PNG は下の「画像」に分けてあり、字ごとの FreeType なのでカーニング、locl、ccmp、mkmk は入らない。OTS、FontBakery、Windows、Android、iOS、2 回ビルドは測定していない。</p>
$summary
<h3>ファミリー</h3>
$family_table
</section>

<section id="width">
<h2>字幅</h2>
<p class="note">$width_note</p>
$advance_table
<div class="card"><p class="label">32px　1 em</p><div class="emgrid">$width</div></div>
<div class="card"><p class="label">16px　1 em</p><div class="emgrid ui">$width</div></div>
<div class="card"><p class="label">32px　0.85 em</p><div class="em85">$fw_width</div></div>
<p class="sample">「あいうえお」、漢字。（括弧）！？〜……</p>
</section>

<section id="size">
<h2>サイズ</h2>
<p class="note">10、12、13、14、16px は UI の小サイズ。行間はスライダーに従う。</p>
<p class="label">10px</p><p class="sample" style="font-size:10px">$size_line</p>
<p class="label">12px</p><p class="sample" style="font-size:12px">$size_line</p>
<p class="label">13px</p><p class="sample" style="font-size:13px">$size_line</p>
<p class="label">14px</p><p class="sample" style="font-size:14px">$size_line</p>
<p class="label">16px</p><p class="sample" style="font-size:16px">$size_line</p>
<p class="label">20px</p><p class="sample" style="font-size:20px">$size_line</p>
<p class="label">32px</p><p class="sample" style="font-size:32px">$size_line</p>
</section>

<section id="ident">
<h2>識別</h2>
<div class="card"><p class="label">32px</p><div class="sample large">$ident</div></div>
<div class="card"><p class="label">12px</p><div class="sample" style="font-size:12px">$ident</div></div>
</section>

<section id="ui">
<h2>UI</h2>
<div class="card">
<p class="label">メニュー</p>
<p class="sample">ファイル　編集　表示　設定　検索</p>
<p class="label">設定</p>
<p class="sample">表示言語　日本語
フォントサイズ　14
行間　1.15</p>
<p class="label">ファイル一覧</p>
<table class="ui">
<tr><th>名前</th><th>更新</th><th>サイズ</th></tr>
<tr><td>報告書-最終.txt</td><td>08:27</td><td>128 KB</td></tr>
<tr><td>report_final-v2.txt</td><td>19:30</td><td>1,234 KB</td></tr>
<tr><td>2026-12-01.log</td><td>19:41</td><td>86 KB</td></tr>
</table>
<p class="label">プルダウン</p>
<p class="sample">すべてのファイル
文書
画像
report_final-v2.txt</p>
<p class="label">通知</p>
<p class="sample">保存しました。
未保存の変更があります。閉じる前に保存しますか？</p>
<p class="label">時刻と金額</p>
<p class="sample">2026/12/01  08:27
¥1,234,567</p>
<p class="label">長い項目を line-height:1 で切る</p>
<div class="sample clipbox">書類/2026/報告書-最終-社外提出用-report_final-v2.txt　がぎぐげご（）【】gjpqy</div>
</div>
</section>

<section id="lead">
<h2>行間</h2>
<p class="note">各行の下端に横線を引いている。線と次の行の字形が触れるなら、その行高では足りない。hhea、OS/2 Typo、OS/2 Win はフォント内部の行箱。line-height: normal はブラウザがどの行箱を採用したかの結果。</p>
$metrics
$leading
<div class="pair">
  <div class="card"><p class="label">line-height 1 で切る</p><div class="sample clipbox">がぎぐげご（）【】gjpqy　か&#x3099;　e&#x0301;&#x0323;</div></div>
  <div class="card"><p class="label">同じ行高ではみ出しを残す</p><div class="sample" style="line-height:1;white-space:nowrap">がぎぐげご（）【】gjpqy　か&#x3099;　e&#x0301;&#x0323;</div></div>
</div>
</section>

<section id="mix">
<h2>混植</h2>
<p class="note">赤線は基線。和文と欧文の基線、x の高さを見る。</p>
<div class="card">
<p class="sample base">H x あ ア 永 8 g y　漢字かな交じり English</p>
<p class="sample">File ファイル.txt　Settings 設定
こんにちは、Ritsu Sans UI JP。The quick brown fox jumps over the lazy dog.</p>
<p class="label">lang=en</p>
<p class="sample" lang="en">Adobe 2026　漢字 File</p>
</div>
</section>

<section id="kern">
<h2>カーニング</h2>
<p class="note">左が kern あり、右がなし。数値は Regular を HarfBuzz で組んだ結果。/A は class 0 の組で、素の送りに kern を足した値と組版後の送りが一致する。</p>
$kern_note
<div class="pair">
<div class="card"><p class="label">kern あり</p><p class="sample large">すヘ　アノ　クム　えへ　こっ　って
ア、す、ク。
To Ya AV
/A</p></div>
<div class="card"><p class="label">kern なし</p><p class="sample large" style="font-kerning:none">すヘ　アノ　クム　えへ　こっ　って
ア、す、ク。
To Ya AV
/A</p></div>
</div>
</section>

<section id="locl">
<h2>地域</h2>
<p class="note">同じ符号を、言語だけ変えて 32px で組む。文書全体は lang=ja なので、指定なしは lang=und。言語を指定しないときのグリフは日本語の cmap のまま。直、海、令、\u553eは zh-Hans で別グリフになる。骨の既定がほかの符号とグリフを共有していても、それだけでは不具合にしない。</p>
$locl_visual
$locl_table
</section>

<section id="marks">
<h2>結合</h2>
<p class="note">か に結合用濁点を足すと 1 グリフになる。e に同じ角を二つ重ねると、mkmk のオンとオフで位置が変わる。</p>
$mark_note
<div class="card"><div class="sample large">$marks</div></div>
</section>

<section id="forms">
<h2>全半角・空白・罫線</h2>
<div class="card"><div class="sample">AＡ aａ 0０ アｱ カｶ ヤﾔ
［　］ [ ]　［全角空白］
┌─┬─┐
│ │ │
├─┼─┤
└─┴─┘</div></div>
</section>

<section id="digits">
<h2>数字</h2>
$digit_note
<div class="card">
<p class="label">既定の半角数字</p>
<pre class="sample">1111111111
0000000000
8888888888
0123456789</pre>
<p class="label">CSS tabular-nums。機能 tnum は無い</p>
<pre class="sample" style="font-variant-numeric:tabular-nums">1111111111
0000000000
8888888888
0123456789</pre>
<p class="label">CSS proportional-nums。機能 pnum は無い</p>
<p class="sample" style="font-variant-numeric:proportional-nums">0123456789</p>
<p class="label">CSS slashed-zero。機能 zero は無い</p>
<p class="sample" style="font-variant-numeric:slashed-zero">0123456789</p>
<p class="label">全角数字。機能を指定しても 0.85 em のまま</p>
<p class="em85 ui">０１２３４５６７８９</p>
<p class="sample">2026/12/01 08:27　¥1,234,567</p>
</div>
</section>

<section id="vert">
<h2>縦書き</h2>
<p class="note">縦書きでは約物と長音が代替グリフになる。vpal は焼いていない。</p>
$vert_note
<div class="card"><div class="sample vert">「縦書き」。かなーと約物、（括弧）を見る。
シツソンがぎ。</div></div>
</section>

<section id="weights">
<h2>ウェイト</h2>
<p class="note">350 と 400 の仮名はどちらも Book で、漢字だけ太さが変わる。900 の仮名は ExtraBold、漢字は Heavy。各面の行箱は normal。基線の赤線がウェイトで揺れないかを見る。</p>
$weights
</section>

<section id="symbols">
<h2>記号と顔文字</h2>
<p class="note">絵文字はフォントに入れていない。四角のまま残る字は、記号素材に無かったもの。合字では補わない。VS15 はテキスト表示、VS16 はカラー表示。</p>
$symbol_note
<div class="card">
<p class="label">おじさん構文</p>
<div class="sample">$notation</div>
<p class="label">顔文字</p>
<div class="sample">$kaomoji</div>
<p class="label">記号</p>
<div class="sample">$symbols</div>
<p class="sample">&#x263A;&#xFE0E;　&#x263A;&#xFE0F;　&#x1F600;</p>
</div>
</section>

<section id="presets">
<h2>プリセット</h2>
$presets
</section>

<section id="images">
<h2>画像</h2>
<p class="note">ここだけ FreeType で字ごとに描いている。カーニング、locl、ccmp、mkmk は画像に出ない。上の見本がブラウザの組版。Meiryo UI、Yu Gothic UI、Tsim Sans はこの環境に無い。</p>
<p class="label">ビルド済み Regular の 1 em 目盛り</p>
<img src="kana-widths.png" alt="ビルド済み Regular。シェーピングなし">
<p class="label">素材とこのプリセット。シェーピングなし</p>
<img src="ud-compare.png" alt="素材比較。シェーピングなし">
<p class="label">未合成。仮名と約物はヒカリ角ゴ Condensed の素の 0.90 em で、製品の焼き込みではない</p>
<img src="source-mix.png" alt="未合成の素材並び">
<img src="source-mix-16.png" alt="未合成の素材並び 16px">
</section>

<section id="log">
<h2>測定の一覧</h2>
<p class="note">面ごとの測定。SHA-256 は、このページを書いたときの TTF。</p>
$log
<h3>未実施</h3>
$gates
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
</div>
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
  document.querySelectorAll(".live").forEach((node) => { node.textContent = text; });
}
for (const node of [size, leading, weight, theme, probe]) node.addEventListener("input", apply);
apply();
</script>
</body>
</html>
""")
