"""素材フェイスの実測を JSON にする。"""

from __future__ import annotations

import json

from fontTools.ttLib import TTFont

from ritsu_ui_jp.config import BUILD, SOURCES, load_recipe, weight_specs


def inspect_sources():
    rows = []
    for spec in weight_specs(load_recipe()):
        rows.append(_row(SOURCES / "upstream/noto/jp" / f"NotoSansJP-{spec['file']}.otf", spec["class"]))
        rows.append(_row(SOURCES / "upstream/noto/cjkjp" / f"NotoSansCJKjp-{spec['file']}.otf", spec["class"]))
    rows.append(_row(SOURCES / "upstream/mplus/MPLUSU-VF.ttf", None))
    rows.append(_row(SOURCES / "upstream/biz/BIZUDGothic-Regular.ttf", 400))
    BUILD.mkdir(parents=True, exist_ok=True)
    path = BUILD / "inventory.json"
    path.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def _row(path, weight):
    font = TTFont(path, lazy=True)
    name = next(rec.toUnicode() for rec in font["name"].names if rec.nameID == 1 and rec.platformID == 3)
    outline = "glyf" if "glyf" in font else "CFF " if "CFF " in font else "other"
    axes = []
    if "fvar" in font:
        axes = [axis.axisTag for axis in font["fvar"].axes]
    gsub = sorted({rec.FeatureTag for rec in font["GSUB"].table.FeatureList.FeatureRecord}) if "GSUB" in font else []
    return {
        "file": str(path.name),
        "name": name,
        "weight_class": font["OS/2"].usWeightClass if weight is None else weight,
        "glyphs": font["maxp"].numGlyphs,
        "cmap": len(font.getBestCmap() or {}),
        "upm": font["head"].unitsPerEm,
        "outline": outline,
        "axes": axes,
        "gsub": gsub,
    }
