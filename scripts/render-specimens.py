# /// script
# requires-python = ">=3.14"
# dependencies = ["Pillow==13.0.0", "fonttools==4.69.1"]
# ///
"""承認済み試作と主素材から README の PNG を描く。"""

import hashlib
from io import BytesIO
import json
from pathlib import Path
import tomllib
from zipfile import ZipFile

from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw, ImageFont, features

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "docs/evidence/2026-12-06"
OUT = ROOT / "docs/assets"
APPROVED_ZIP = ROOT / "build/RitsuSansUIJP-candidate.zip"
SOURCE = "upstream/source-han/jp/SourceHanSansJP-Regular.otf"
FACES = [(100, "Thin"), (300, "Light"), (350, "DemiLight"), (400, "Regular"),
         (500, "Medium"), (700, "Bold"), (900, "Black")]
LINES = (
    "設定 / Account settings",
    "通知をオンにする（すべて）",
    "更新 2026/12/06  09:41",
    "合計 ¥12,480  ／  １２３４５",
    "「メッセージ」、メール。アカウント",
    "0O  1Il  5S  8B  2Z",
    "ツシソン　がが　ぱぱ　ゃっァッ",
    "保存しました。変更を反映します。",
)
WEIGHT_LINES = ("設定を保存する　Account 01", "ツシソン　0O 1Il　¥12,480")
INK = "#20242b"
PANEL = "#f4f5f7"


def check_text(blob: bytes, lines: tuple[str, ...]) -> None:
    with TTFont(BytesIO(blob), lazy=True) as face:
        missing = set(map(ord, "".join(lines))) - face.getBestCmap().keys()
    if missing:
        raise SystemExit(f"見本文字の欠落: {sorted(missing)}")


def font(blob: bytes, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(BytesIO(blob), size, layout_engine=ImageFont.Layout.RAQM)


def comparison(regular: bytes, source: bytes) -> None:
    for blob in (regular, source):
        check_text(blob, LINES)
    size_rows = [(12, 18), (14, 22), (16, 25)]
    width = 316
    height = sum(len(LINES) * pitch + 52 for _, pitch in size_rows) + 46
    image = Image.new("RGB", (2 * width + 34, height), "white")
    draw = ImageDraw.Draw(image)
    label = font(source, 15)
    for column, (blob, name) in enumerate(((regular, "律ゴシック UI Regular"),
                                          (source, "源ノ角ゴシック JP Regular"))):
        x = 10 + column * (width + 14)
        draw.text((x + 12, 11), name, font=label, fill=INK, language="ja")
        y = 36
        for pixels, pitch in size_rows:
            panel_height = len(LINES) * pitch + 42
            draw.rectangle((x, y, x + width, y + panel_height), fill=PANEL)
            draw.text((x + 12, y + 9), f"{pixels} px", font=label, anchor="lt", fill=INK)
            text_font = font(blob, pixels)
            for row, text in enumerate(LINES):
                draw.text((x + 12, y + 45 + row * pitch), text, font=text_font,
                          anchor="ls", fill=INK, language="ja")
            y += panel_height + 10
    image.save(OUT / "regular-comparison.png", optimize=True)


def weights(faces: dict[str, bytes]) -> None:
    image = Image.new("RGB", (438, 7 * 52 + 14), "white")
    draw = ImageDraw.Draw(image)
    label = font(faces["Regular"], 14)
    for row, (weight, style) in enumerate(FACES):
        blob = faces[style]
        check_text(blob, WEIGHT_LINES)
        y = row * 52 + 7
        draw.rectangle((7, y, 430, y + 49), fill=PANEL)
        draw.text((19, y + 7), f"{weight}  {style}", font=label, fill=INK)
        text_font = font(blob, 14)
        for index, text in enumerate(WEIGHT_LINES):
            draw.text((151, y + 20 + 19 * index), text, font=text_font,
                      anchor="ls", fill=INK, language="ja")
    image.save(OUT / "weights.png", optimize=True)


def main() -> None:
    if not features.check("raqm"):
        raise SystemExit("Pillow の libraqm が必要です")
    evidence = json.loads((EVIDENCE / "manifest.json").read_text(encoding="utf-8"))
    with APPROVED_ZIP.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != evidence["approved_zip_sha256"]:
            raise SystemExit("意匠承認済み ZIP と SHA-256 が違います")
    with ZipFile(APPROVED_ZIP) as archive:
        faces = {style: archive.read(f"RitsuSansUIJP-{style}.ttf") for _, style in FACES}
    lock = tomllib.loads((ROOT / "configs/sources.lock.toml").read_text(encoding="utf-8"))
    expected = next(item["sha256"] for item in lock["file"] if item["path"] == SOURCE)
    source = (ROOT / "sources" / SOURCE).read_bytes()
    if hashlib.sha256(source).hexdigest() != expected:
        raise SystemExit("比較素材とロックの SHA-256 が違います")
    OUT.mkdir(parents=True, exist_ok=True)
    comparison(faces["Regular"], source)
    weights(faces)


if __name__ == "__main__":
    main()
