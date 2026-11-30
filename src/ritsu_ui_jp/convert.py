"""CFF を分解せず TrueType アウトラインへ移す。"""

from __future__ import annotations

from fontTools.misc.transform import Transform
from fontTools.pens.cu2quPen import Cu2QuPen
from fontTools.pens.recordingPen import DecomposingRecordingPen, replayRecording
from fontTools.pens.roundingPen import RoundingPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont, newTable


def otf_to_ttf(font: TTFont, max_error: float = 1.0) -> TTFont:
    """CFF アウトラインを glyf に置き換える。グリフ順と名前は維持する。"""
    if "CFF " not in font:
        raise ValueError("CFF テーブルがありません")
    glyph_order = list(font.getGlyphOrder())
    glyph_set = font.getGlyphSet()
    glyf = newTable("glyf")
    glyf.glyphOrder = glyph_order
    glyf.glyphs = {}
    total = len(glyph_order)
    for index, name in enumerate(glyph_order, start=1):
        glyf.glyphs[name] = draw_glyph(font, glyph_set, name, max_error, 1.0, 0, 0)
        if index % 4000 == 0 or index == total:
            print(f"  otf→ttf {index}/{total}", flush=True)
    font["loca"] = newTable("loca")
    font["glyf"] = glyf
    font["maxp"] = _maxp(len(glyph_order))
    font.sfntVersion = "\x00\x01\x00\x00"
    del font["CFF "]
    for table in ("VORG", "DSIG"):
        if table in font:
            del font[table]
    font.setGlyphOrder(glyph_order)
    return font


def draw_glyph(font, glyph_set, name: str, max_error: float, scale: float, dx: int, dy: int):
    pen = TTGlyphPen(glyph_set)
    sink = TransformPen(RoundingPen(pen), Transform(scale, 0, 0, scale, dx, dy))
    recorder = DecomposingRecordingPen(glyph_set)
    glyph_set[name].draw(recorder)
    if "glyf" in font:
        replayRecording(recorder.value, sink)
    else:
        replayRecording(recorder.value, Cu2QuPen(sink, max_error, reverse_direction=True))
    glyph = pen.glyph()
    _set_bounds(glyph)
    return glyph


def measure_width(glyph) -> tuple[int, int]:
    if glyph.numberOfContours <= 0 or not getattr(glyph, "coordinates", None):
        return 0, 0
    xs = [point[0] for point in glyph.coordinates]
    return int(min(xs)), int(max(xs))


def _set_bounds(glyph) -> None:
    if glyph.numberOfContours <= 0 or not getattr(glyph, "coordinates", None):
        glyph.xMin = glyph.yMin = glyph.xMax = glyph.yMax = 0
        return
    xs = [point[0] for point in glyph.coordinates]
    ys = [point[1] for point in glyph.coordinates]
    glyph.xMin, glyph.xMax = int(min(xs)), int(max(xs))
    glyph.yMin, glyph.yMax = int(min(ys)), int(max(ys))


def shift_glyph(glyph, dx: int, dy: int):
    if dx == 0 and dy == 0 or glyph.numberOfContours == 0:
        return glyph
    if glyph.isComposite():
        for component in glyph.components:
            component.x += dx
            component.y += dy
        return glyph
    glyph.coordinates.translate((dx, dy))
    _set_bounds(glyph)
    return glyph


def _maxp(num_glyphs: int):
    maxp = newTable("maxp")
    maxp.tableVersion = 0x00010000
    maxp.numGlyphs = num_glyphs
    maxp.maxPoints = 0
    maxp.maxContours = 0
    maxp.maxCompositePoints = 0
    maxp.maxCompositeContours = 0
    maxp.maxZones = 2
    maxp.maxTwilightPoints = 0
    maxp.maxStorage = 0
    maxp.maxFunctionDefs = 0
    maxp.maxInstructionDefs = 0
    maxp.maxStackElements = 0
    maxp.maxSizeOfInstructions = 0
    maxp.maxComponentElements = 0
    maxp.maxComponentDepth = 0
    return maxp
