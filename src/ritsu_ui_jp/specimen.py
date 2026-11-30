"""比較用の HTML と画像。画像の目視判定は別途行う。"""

from __future__ import annotations

from pathlib import Path

import freetype
from PIL import Image, ImageDraw

from ritsu_ui_jp.config import SPECIMENS, SOURCES, dist_dir

LINES = [
    "ファイル  編集  表示  設定",
    "2026/11/30  19:30    ¥1,234,567",
    "シツソン ツシソ  0O 1Il 8B",
    "がぎぐげご パピプペポ",
    "The quick brown fox jumps.",
    "こんにちは、Ritsu UI JP。",
    "(´･ω･`)  ( ᐛ )  (ง •̀_•́)ง",
]


def write_specimens() -> Path:
    SPECIMENS.mkdir(parents=True, exist_ok=True)
    regular = dist_dir() / "RitsuUIJP-Regular.ttf"
    bold = dist_dir() / "RitsuUIJP-Bold.ttf"
    if regular.exists():
        _render(regular, SPECIMENS / "ui-regular.png", 28)
        _render(regular, SPECIMENS / "ui-regular-16.png", 16)
    if bold.exists():
        _render(bold, SPECIMENS / "ui-bold.png", 28)
    _compare_ud(SPECIMENS / "ud-compare.png")
    _kana_widths(SPECIMENS / "kana-widths.png")
    html = SPECIMENS / "index.html"
    html.write_text(_html(), encoding="utf-8")
    return html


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


def _compare_ud(image_path: Path) -> None:
    samples = [
        ("Noto Sans JP", SOURCES / "upstream/noto/jp/NotoSansJP-Regular.otf"),
        ("M PLUS U", SOURCES / "upstream/mplus/MPLUSU-VF.ttf"),
        ("M PLUS 1", SOURCES / "upstream/mplus/MPLUS1-VF.ttf"),
        ("M PLUS 2", SOURCES / "upstream/mplus/MPLUS2-VF.ttf"),
        ("BIZ UD", SOURCES / "upstream/biz/BIZUDGothic-Regular.ttf"),
        ("BIZ UDP", SOURCES / "upstream/biz/BIZUDPGothic-Regular.ttf"),
        ("Ritsu", dist_dir() / "RitsuUIJP-Regular.ttf"),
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


def _kana_widths(image_path: Path) -> None:
    """未承認の仮字幅 0.85 / 0.90 / 0.95 em を、M PLUS U Regular の輪郭で並べる。"""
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


def _blit(image: Image.Image, bitmap, left: int, top: int) -> None:
    if bitmap.width == 0 or bitmap.rows == 0:
        return
    mode = "L"
    glyph = Image.frombytes(mode, (bitmap.width, bitmap.rows), bytes(bitmap.buffer), "raw", mode, bitmap.pitch, 1)
    if image.mode == "L":
        image.paste(0, (left, top), glyph)
    else:
        image.paste((0, 0, 0), (left, top), glyph)


def _html() -> str:
    return """<!DOCTYPE html>
<html lang="ja">
<meta charset="utf-8">
<title>律ゴシック UI 試作見本</title>
<style>
@font-face {
  font-family: "Ritsu UI JP";
  src: url("../dist/presets/1/RitsuUIJP-Regular.woff2") format("woff2");
  font-weight: 400;
  font-display: block;
}
@font-face {
  font-family: "Ritsu UI JP";
  src: url("../dist/presets/1/RitsuUIJP-Bold.woff2") format("woff2");
  font-weight: 700;
  font-display: block;
}
body { margin: 24px; background: #f6f5f2; color: #1c1b19; }
.sample { font-family: "Ritsu UI JP", sans-serif; }
.row { background: white; border: 1px solid #ddd; padding: 12px 16px; margin: 8px 0; }
.menu { font-size: 12px; }
.body { font-size: 16px; }
.num { font-size: 14px; font-variant-numeric: tabular-nums; }
.prop { font-size: 14px; font-variant-numeric: proportional-nums; }
.zero { font-size: 14px; font-variant-numeric: tabular-nums slashed-zero; }
.bold { font-weight: 700; font-size: 16px; }
</style>
<p>このページは試作フォントを明示指定している。読み込まれない場合はフォールバックの sans-serif になる。</p>
<div class="sample row menu">ファイル　編集　表示　設定　検索</div>
<div class="sample row body">こんにちは、Ritsu UI JP。The quick brown fox jumps over the lazy dog.</div>
<div class="sample row num">2026/11/30 19:30　¥1,234,567　0123456789</div>
<div class="sample row prop">proportional 0123456789</div>
<div class="sample row zero">slashed 0123456789</div>
<div class="sample row bold">太字 シツソン がぎぐげご 漢字</div>
<div class="sample row body">(´･ω･`)　( ᐛ )　(ง •̀_•́)ง</div>
</html>
"""
