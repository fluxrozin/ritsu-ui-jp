"""生成フォントを、ビルド内部の割当表を使わずに読み直して検査する。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import freetype
import uharfbuzz as hb
from fontTools.pens.boundsPen import BoundsPen
from fontTools.ttLib import TTFont

from ritsu_ui_jp.build import _corpus_codes, _master_name, kanji_stem, range_codes
from ritsu_ui_jp.config import BUILD, SOURCES, dist_dir, load_recipe, weight_specs
from ritsu_ui_jp.layout import extract_kern_pairs, glyph_unicodes, keep_named_pairs, map_pairs_by_unicode
from ritsu_ui_jp.sets import differential_han, han_set, official_kanji, required_kanji
from ritsu_ui_jp.web import assign_slices, parse_css, parse_slice_name

def validate(dist: Path | None = None, recipe: dict | None = None) -> dict:
    recipe = recipe or load_recipe()
    dist = dist or dist_dir(str(recipe["id"]))
    coverage = recipe["coverage"]
    han = han_set(SOURCES / coverage["proplist"], coverage)
    required = required_kanji(
        _source_cmap(recipe, "kanji", "Regular"),
        han,
        official_kanji(SOURCES / coverage["unihan"], coverage),
    )
    non_han = _source_cmap(recipe, "kanji", "Regular") - han
    cjk = _source_cmap(recipe, "extra_han", "Regular")
    diff = differential_han(cjk, han, required)
    checks: list[dict] = []
    faces = []
    paths = sorted(dist.glob("RitsuSansUIJP-*.ttf"))
    checks.append(_weight_check(paths, recipe))
    if not paths:
        checks.append(_check("fonts", "FAIL", "TTF がありません"))
        return _finish(checks, faces)
    cmaps = []
    for path in paths:
        font = TTFont(path)
        style = path.stem.split("-", 1)[1]
        cmap = font.getBestCmap() or {}
        cmaps.append(set(cmap))
        source_uvs = _uvs(TTFont(_source_path(recipe, "kanji", style), lazy=True))
        face_checks, summary = _face_checks(path, font, cmap, required, non_han, diff, source_uvs, recipe)
        checks.extend(face_checks)
        faces.append(summary)
        checks.append(_woff_check(path, font, style))
        font.close()
    if len({tuple(sorted(item)) for item in cmaps}) == 1:
        checks.append(_check("cmap-equal", "PASS", f"{len(cmaps)} faces"))
    else:
        checks.append(_check("cmap-equal", "FAIL", "ウェイト間で cmap が違います"))
    checks.append(_web_css_check(dist, paths))
    checks.append(_artifact_check(paths))
    checks.append(_check("windows", "NOT_RUN", "この環境から Windows の DirectWrite/GDI を実行していない"))
    checks.append(_check("android-ios", "NOT_RUN", "実機がない"))
    checks.append(_check("visual-approval", "NOT_RUN", "実機での意匠確認は未了"))
    report = _finish(checks, faces)
    BUILD.mkdir(parents=True, exist_ok=True)
    (BUILD / "validation.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return report


def _face_checks(path, font, cmap, required, non_han, diff, source_uvs, recipe) -> tuple[list[dict], dict]:
    style = path.stem.split("-", 1)[1]
    checks = []
    missing_kanji = sorted(code for code in required if code not in cmap)
    missing_non = sorted(code for code in non_han if code not in cmap)
    missing_corpus = sorted(code for code in _corpus_codes(recipe) if code not in cmap)
    checks.append(_check(
        f"{style}-required-kanji",
        "PASS" if not missing_kanji else "FAIL",
        f"missing {len(missing_kanji)}",
    ))
    checks.append(_check(
        f"{style}-required-non-han",
        "PASS" if not missing_non else "FAIL",
        f"missing {len(missing_non)}",
    ))
    checks.append(_check(
        f"{style}-corpus",
        "PASS" if not missing_corpus else "FAIL",
        "missing " + " ".join(f"U+{code:04X}" for code in missing_corpus) if missing_corpus else "ok",
    ))
    bad = []
    order = font.getGlyphOrder()
    notdef = order[0]
    for code in list(required) + list(non_han):
        name = cmap.get(code)
        if name is None or name == notdef:
            bad.append(code)
            continue
        glyph = font["glyf"][name]
        if _needs_ink(code) and glyph.numberOfContours == 0:
            bad.append(code)
    checks.append(_check(
        f"{style}-ink",
        "PASS" if not bad else "FAIL",
        f"empty-or-notdef {len(bad)}",
    ))
    glyphs = font["maxp"].numGlyphs
    checks.append(_check(
        f"{style}-glyph-limit",
        "PASS" if glyphs <= 65535 else "FAIL",
        str(glyphs),
    ))
    output_uvs = _uvs(font)
    checks.append(_check(
        f"{style}-uvs",
        "PASS" if output_uvs == source_uvs else "FAIL",
        f"out {len(output_uvs)} src {len(source_uvs)}",
    ))
    present = {tag for tag, _ in _feature_tags(font)}
    required_tags = list(recipe["features"]["required"])
    missing_tags = [tag for tag in required_tags if tag not in present]
    checks.append(_check(
        f"{style}-features",
        "PASS" if not missing_tags else "FAIL",
        "missing " + ",".join(missing_tags) if missing_tags else "ok",
    ))
    banned = set(recipe["policy"].get("drop_features") or []) | set(recipe["features"]["omit"])
    still = sorted(banned & present)
    checks.append(_check(
        f"{style}-dropped-features",
        "PASS" if not still else "FAIL",
        "still " + ",".join(still) if still else "ok",
    ))
    names = {rec.nameID: rec.toUnicode() for rec in font["name"].names if rec.platformID == 3 and rec.langID == 0x409}
    family = recipe["names"]["family_en"]
    excluded = recipe["names"]["name_id_1_excludes"]
    named_ok = family in names.get(16, "") and excluded not in names.get(1, "")
    checks.append(_check(f"{style}-name", "PASS" if named_ok else "FAIL", names.get(4, "")))
    upem = font["head"].unitsPerEm
    checks.append(_weight_class_check(font, recipe, style))
    checks.extend(_layout_order_checks(font, style))
    if recipe["policy"].get("kana_fit") == "palt":
        checks.extend(_palt_source_checks(path, font, recipe, style))
    else:
        min_side = int(recipe["metrics"]["min_sidebearing"])
        hira_target = int(round(float(recipe["metrics"]["hiragana_advance_em"]) * upem))
        kata_target = int(round(float(recipe["metrics"]["katakana_advance_em"]) * upem))
        mismatches, samples = _fitted_kana_check(
            font, cmap, upem, min_side, hira_target, kata_target, recipe["policy"].get("kana_fit") == "source"
        )
        checks.append(_check(
            f"{style}-kana-advance",
            "PASS" if samples and not mismatches else "FAIL",
            " ".join(mismatches or samples),
        ))
    kanji = cmap.get(0x6F22)
    kanji_adv = font["hmtx"][kanji][0] if kanji else None
    checks.append(_check(
        f"{style}-kanji-advance",
        "PASS" if kanji_adv == upem else "FAIL",
        str(kanji_adv),
    ))
    space_em = recipe["metrics"].get("ideographic_space_advance_em")
    if space_em is not None:
        want = int(round(float(space_em) * upem))
        name = cmap.get(0x3000)
        actual = font["hmtx"][name][0] if name else None
        half = cmap.get(0x0020)
        half_adv = font["hmtx"][half][0] if half else None
        checks.append(_check(
            f"{style}-ideographic-space",
            "PASS" if actual == want else "FAIL",
            f"full {actual} want {want} half {half_adv}",
        ))
    if recipe["policy"].get("digits") == "base":
        digit_errors = _source_digit_check(path, font, upem, recipe, style)
        fw = recipe["metrics"].get("fullwidth_alnum_advance_em")
        digit_em = recipe["metrics"].get("fullwidth_digit_advance_em")
        if recipe["policy"].get("fullwidth_digits") == "trim" and digit_em is not None:
            kept = f"全角数字は {digit_em} em。半角数字は比例のまま。tnum/pnum/zero は未合成"
        elif fw is not None:
            kept = f"半角数字は源ノ角ゴシック JP の比例のまま。全角数字の送りは {fw} em。tnum/pnum/zero は未合成"
        else:
            kept = "源ノ角ゴシック JP の比例数字を維持。tnum/pnum/zero は未合成"
        digit_detail = kept if not digit_errors else "; ".join(digit_errors)
    else:
        digit_errors = _digit_contract(path, upem)
        digit_detail = "; ".join(digit_errors) if digit_errors else "ok"
    checks.append(_check(
        f"{style}-digits",
        "PASS" if not digit_errors else "FAIL",
        digit_detail,
    ))
    shaped = _shape(path, "か\u3099", {})
    checks.append(_check(
        f"{style}-ccmp",
        "PASS" if len(shaped[0]) == 1 else "FAIL",
        str(len(shaped[0])),
    ))
    mkmk_on = _shape(path, "e\u031b\u031b", {})
    mkmk_off = _shape(path, "e\u031b\u031b", {"mkmk": False})
    mkmk_moved = (
        len(mkmk_on[1]) == 3
        and (mkmk_on[1][-1].x_offset, mkmk_on[1][-1].y_offset)
        != (mkmk_off[1][-1].x_offset, mkmk_off[1][-1].y_offset)
    )
    checks.append(_check(
        f"{style}-mkmk",
        "PASS" if mkmk_moved else "FAIL",
        f"{mkmk_on[1][-1].x_offset},{mkmk_on[1][-1].y_offset}" if mkmk_on[1] else "empty",
    ))
    if recipe["policy"].get("regional_locl") == "full-japanese":
        checks.extend(_locl_checks(path, font, recipe, style))
    if recipe["policy"].get("kern") == "kana-pair-donor":
        checks.extend(_kern_source_checks(path, font, recipe, style))
    if recipe["policy"].get("vertical_alternates") == "base":
        checks.extend(_vertical_source_checks(path, font, recipe, style))
    adopted = len(diff & set(cmap))
    summary = {
        "style": style,
        "glyphs": glyphs,
        "cmap": len(cmap),
        "missing_required_kanji": len(missing_kanji),
        "missing_required_non_han": len(missing_non),
        "differential_adopted": adopted,
        "differential_total": len(diff),
        "differential_excluded": len(diff) - adopted,
    }
    return checks, summary


def _fitted_kana_check(font, cmap, upem, min_side, hira_target, kata_target, keep_source):
    def expected(code: int, target: int, hiragana: bool) -> int | None:
        name = cmap.get(code)
        if name is None:
            return None
        glyph = font["glyf"][name]
        ink = int(glyph.xMax) - int(glyph.xMin)
        if target - ink >= min_side * 2:
            return target
        if hiragana and ink + min_side * 2 < upem:
            return ink + min_side * 2
        return upem

    samples = []
    mismatches = []
    for ch, target, hiragana in (
        ("あ", hira_target, True),
        ("い", hira_target, True),
        ("う", hira_target, True),
        ("ア", kata_target, False),
        ("イ", kata_target, False),
        ("ウ", kata_target, False),
    ):
        actual = font["hmtx"][cmap[ord(ch)]][0]
        want = target if keep_source else expected(ord(ch), target, hiragana)
        samples.append(f"{ch}:{actual}")
        if want != actual:
            mismatches.append(f"{ch}:{actual}!={want}")
    return mismatches, samples


_SHAPE: dict[str, tuple] = {}
_PALT_OFF = {"palt": True, "kern": False, "vkrn": False}
_LOCL_OFF = {
    "locl": True,
    "ccmp": False,
    "calt": False,
    "liga": False,
    "dlig": False,
    "vert": False,
    "vrt2": False,
}
_VERT_FEATURES = {"vert": True, "vrt2": True, "locl": False, "ccmp": False}
_LOCL_QUOTES = ("“中文”", "‘中文’")
_LOCL_HAN = "直骨海令\u553e"
_LOCL_LANGS = (None, "ja", "zh-Hans", "zh-Hant", "zh-HK", "ko")
_VERT_LANGS = ("ja", "zh-Hans", "zh-Hant", "zh-HK", "ko")


def _weight_class_check(font, recipe: dict, style: str) -> dict:
    spec = next(item for item in weight_specs(recipe) if item["style"] == style)
    actual = int(font["OS/2"].usWeightClass)
    want = int(spec["class"])
    return _check(
        f"{style}-weight-class",
        "PASS" if actual == want else "FAIL",
        str(actual) if actual == want else f"{actual}!={want}",
    )


def _layout_order_checks(font, style: str) -> list[dict]:
    checks = []
    for table_name in ("GSUB", "GPOS"):
        if table_name not in font:
            checks.append(_check(f"{style}-{table_name}-order", "FAIL", "無い"))
            continue
        table = font[table_name].table
        scripts = [str(record.ScriptTag) for record in table.ScriptList.ScriptRecord]
        features = [str(record.FeatureTag) for record in table.FeatureList.FeatureRecord]
        langs_ok = True
        for record in table.ScriptList.ScriptRecord:
            langs = [str(item.LangSysTag) for item in record.Script.LangSysRecord]
            if langs != sorted(langs):
                langs_ok = False
        ok = scripts == sorted(scripts) and features == sorted(features) and langs_ok
        checks.append(_check(f"{style}-{table_name}-order", "PASS" if ok else "FAIL", " ".join(features)))
    if "GSUB" in font:
        gaps = _language_feature_gaps(font["GSUB"].table)
        checks.append(_check(
            f"{style}-langsys",
            "PASS" if not gaps else "FAIL",
            " ".join(gaps) if gaps else "ccmp vert を維持",
        ))
    return checks


def _language_feature_gaps(table) -> list[str]:
    """locl を持つ言語から、その script の既定機能が落ちていないかを見る。"""
    gaps = []
    for script in table.ScriptList.ScriptRecord:
        fallback = _fallback_tags(table, script)
        for lang in script.Script.LangSysRecord:
            tags = _lang_tags(table, lang.LangSys)
            if "locl" not in tags:
                continue
            missing = [tag for tag in ("ccmp", "vert", "vrt2") if tag in fallback and tag not in tags]
            if missing:
                gaps.append(f"{script.ScriptTag}/{lang.LangSysTag.strip()}:{'+'.join(missing)}")
    return gaps


def _fallback_tags(table, script) -> set[str]:
    source = getattr(script, "DefaultLangSys", None)
    if source is None:
        for record in table.ScriptList.ScriptRecord:
            fallback = getattr(record.Script, "DefaultLangSys", None)
            if str(record.ScriptTag).strip() == "DFLT" and fallback is not None:
                source = fallback
                break
    if source is None:
        return set()
    return {str(table.FeatureList.FeatureRecord[index].FeatureTag).strip() for index in source.FeatureIndex} - {"locl"}


def _lang_tags(table, langsys) -> set[str]:
    return {str(table.FeatureList.FeatureRecord[index].FeatureTag).strip() for index in langsys.FeatureIndex}


def _palt_source_checks(path: Path, font, recipe: dict, style: str) -> list[dict]:
    """焼いた送りと位置を、素材の palt を HarfBuzz で組んだ値と比べる。"""
    kana_font = TTFont(_source_path(recipe, "kana", style))
    base_font = TTFont(_source_path(recipe, "kanji", style))
    try:
        out = font.getBestCmap() or {}
        kana = range_codes(recipe["kana"]["ranges"])
        exclude = range_codes(recipe["palt"]["exclude"]["ranges"]) | kana
        kana_advance = []
        base_advance = []
        place_bad = []
        place = {"compared": 0, "uncompared": 0, "mismatch": 0}
        kana_path = _source_path(recipe, "kana", style)
        base_path = _source_path(recipe, "kanji", style)
        for code in sorted(kana):
            _compare_palt(font, out, code, kana_font, kana_path, kana_advance, place_bad, place)
        covered = _palt_coverage(base_font)
        source_cmap = base_font.getBestCmap() or {}
        base_count = 0
        for code in sorted(set(out) & set(source_cmap)):
            if code in exclude or source_cmap[code] not in covered:
                continue
            base_count += 1
            _compare_palt(font, out, code, base_font, base_path, base_advance, place_bad, place)
        return [
            _check(
                f"{style}-kana-advance",
                "PASS" if not kana_advance else "FAIL",
                " ".join(kana_advance[:8]) if kana_advance else f"palt {len(kana)}",
            ),
            _check(
                f"{style}-palt-advance",
                "PASS" if not base_advance else "FAIL",
                " ".join(base_advance[:8]) if base_advance else f"palt {base_count}",
            ),
            _count_check(f"{style}-palt-placement", place, place_bad),
        ]
    finally:
        kana_font.close()
        base_font.close()


def _compare_palt(
    font, out: dict, code: int, source, source_path: Path, advance_bad: list, place_bad: list, place: dict
) -> None:
    shaped = _shape_first(source_path, chr(code), _PALT_OFF)
    out_name = out.get(code)
    source_name = (source.getBestCmap() or {}).get(code)
    label = f"U+{code:04X}"
    if shaped is None or out_name is None or source_name is None:
        advance_bad.append(f"{label}:missing")
        place["uncompared"] += 1
        return
    offset, advance = shaped
    actual = int(font["hmtx"][out_name][0])
    if actual != advance:
        advance_bad.append(f"{label}:{actual}!={advance}")
    source_left = _outline_x_min(source, source_name)
    output_left = _outline_x_min(font, out_name)
    if source_left is None or output_left is None:
        place["uncompared"] += 1
        return
    place["compared"] += 1
    # 焼いた輪郭の左端は、素材の本当の左端に palt の XPlacement を足した位置。
    delta = output_left - (source_left + offset)
    if abs(delta) > 1:
        place["mismatch"] += 1
        if len(place_bad) < 8:
            place_bad.append(f"{label}:{delta:.2f}!={offset}")


def _palt_coverage(font) -> set[str]:
    if "GPOS" not in font:
        return set()
    table = font["GPOS"].table
    names: set[str] = set()
    for record in table.FeatureList.FeatureRecord:
        if record.FeatureTag != "palt":
            continue
        for lookup_id in record.Feature.LookupListIndex:
            lookup = table.LookupList.Lookup[lookup_id]
            subtables = [item.ExtSubTable for item in lookup.SubTable] if lookup.LookupType == 9 else list(lookup.SubTable)
            for subtable in subtables:
                coverage = getattr(subtable, "Coverage", None)
                if coverage is not None:
                    names.update(coverage.glyphs)
    return names


def _locl_checks(path: Path, font, recipe: dict, style: str) -> list[dict]:
    source_path = _source_path(recipe, "extra_han", style)
    source = TTFont(source_path)
    try:
        counts = {"compared": 0, "uncompared": 0, "mismatch": 0}
        samples: list[str] = []
        for language in _LOCL_LANGS:
            label = language or "und"
            for text in _LOCL_QUOTES:
                _compare_locl_advances(path, source_path, text, language, label, counts, samples)
            _compare_locl_glyphs(path, font, source_path, source, _LOCL_HAN, language, label, counts, samples)
        return [_count_check(f"{style}-locl", counts, samples)]
    finally:
        source.close()


def _compare_locl_advances(path, source_path, text, language, label, counts, samples) -> None:
    output = _shape_advances(path, text, language)
    source = _shape_advances(source_path, text, language)
    if output is None or source is None:
        counts["uncompared"] += 1
        return
    counts["compared"] += len(output)
    if output != source:
        counts["mismatch"] += 1
        if len(samples) < 8:
            samples.append(f"{label} {text}:{output}!={source}")


def _compare_locl_glyphs(path, font, source_path, source, text, language, label, counts, samples) -> None:
    output = _shape_names(path, text, language, _LOCL_OFF, script="hani")
    wanted = _shape_names(source_path, text, language, _LOCL_OFF, script="hani")
    if not output or not wanted:
        counts["uncompared"] += 1
        return
    if len(output) != len(wanted):
        counts["compared"] += 1
        counts["mismatch"] += 1
        if len(samples) < 8:
            samples.append(f"{label} {text}:len {len(output)}!={len(wanted)}")
        return
    for out_name, src_name in zip(output, wanted, strict=True):
        counts["compared"] += 1
        if not _same_shaped_glyph(font, out_name, source, src_name):
            counts["mismatch"] += 1
            if len(samples) < 8:
                samples.append(f"{label} {text}:{out_name}!={src_name}")


def _shape_advances(path: Path, text: str, language: str | None) -> list[int] | None:
    font, _order = _shape_font(path)
    _infos, positions = _shape_buffer(font, text, language, _LOCL_OFF, False, script="hani")
    if not positions:
        return None
    return [int(pos.x_advance) for pos in positions]


def _same_shaped_glyph(font, out_name: str, source, src_name: str) -> bool:
    out_codes = _glyph_codes(font, out_name)
    src_codes = _glyph_codes(source, src_name)
    if out_codes or src_codes:
        return out_codes == src_codes
    if int(font["hmtx"][out_name][0]) != int(source["hmtx"][src_name][0]):
        return False
    out_bounds = _outline_bounds(font, out_name)
    src_bounds = _outline_bounds(source, src_name)
    if out_bounds is None or src_bounds is None:
        return out_bounds is src_bounds
    return all(abs(left - right) <= 1 for left, right in zip(out_bounds, src_bounds, strict=True))


def _glyph_codes(font, name: str) -> tuple[int, ...]:
    return tuple(sorted(code for code, glyph in (font.getBestCmap() or {}).items() if glyph == name))


def _outline_bounds(font, name: str) -> tuple[float, float, float, float] | None:
    glyph_set = font.getGlyphSet()
    if name not in glyph_set:
        return None
    pen = BoundsPen(glyph_set)
    glyph_set[name].draw(pen)
    if not pen.bounds:
        return None
    return pen.bounds


def _outline_x_min(font, name: str) -> float | None:
    bounds = _outline_bounds(font, name)
    if bounds is None:
        return None
    return bounds[0]


def _kern_source_checks(path: Path, font, recipe: dict, style: str) -> list[dict]:
    base = TTFont(_source_path(recipe, "kanji", style))
    donor = TTFont(_source_path(recipe, "kana", style))
    try:
        kana = range_codes(recipe["kana"]["ranges"])
        output_pairs = extract_kern_pairs(font)
        expected = keep_named_pairs(extract_kern_pairs(base), base, kana)
        imported = map_pairs_by_unicode(extract_kern_pairs(donor), donor, font, set(font.getBestCmap() or {}))
        out_codes = glyph_unicodes(font)
        imported = {
            pair: value
            for pair, value in imported.items()
            if out_codes.get(pair[0], set()) & kana or out_codes.get(pair[1], set()) & kana
        }
        counts = {"compared": 0, "uncompared": 0, "mismatch": 0}
        samples: list[str] = []
        _compare_kern_maps(expected, glyph_unicodes(base), output_pairs, out_codes, counts, samples)
        _compare_kern_maps(imported, out_codes, output_pairs, out_codes, counts, samples)
        for text in _kern_probe_gaps(path, _source_path(recipe, "kanji", style), _source_path(recipe, "kana", style)):
            counts["compared"] += 1
            counts["mismatch"] += 1
            if len(samples) < 8:
                samples.append(text)
        return [_count_check(f"{style}-kern-source", counts, samples)]
    finally:
        base.close()
        donor.close()


def _compare_kern_maps(expected, expected_codes, actual, actual_codes, counts, samples) -> None:
    actual_by_code, actual_by_name = _kern_keys(actual, actual_codes)
    for (first, second), value in expected.items():
        left = expected_codes.get(first) or set()
        right = expected_codes.get(second) or set()
        if left and right:
            key = (min(left), min(right))
            got = actual_by_code.get(key)
            label = f"U+{key[0]:04X},U+{key[1]:04X}"
            counts["compared"] += 1
            if got != value:
                counts["mismatch"] += 1
                if len(samples) < 8:
                    samples.append(f"{label}:{got}!={value}")
            continue
        got = actual_by_name.get((first, second))
        if got is None:
            counts["uncompared"] += 1
            continue
        counts["compared"] += 1
        if got != value:
            counts["mismatch"] += 1
            if len(samples) < 8:
                samples.append(f"{first},{second}:{got}!={value}")


def _kern_keys(pairs, codes) -> tuple[dict[tuple[int, int], int], dict[tuple[str, str], int]]:
    by_code: dict[tuple[int, int], int] = {}
    by_name: dict[tuple[str, str], int] = {}
    for (first, second), value in pairs.items():
        left = codes.get(first) or set()
        right = codes.get(second) or set()
        if left and right:
            by_code[(min(left), min(right))] = value
        else:
            by_name[(first, second)] = value
    return by_code, by_name


def _kern_probe_gaps(output: Path, base: Path, donor: Path) -> list[str]:
    gaps = []
    for text, source, features in (
        ("/A", base, {"kern": True, "locl": False}),
        ("Б…", base, {"kern": True, "locl": True}),
        ("すヘ", donor, {"kern": True, "palt": False}),
        ("x,", base, {"kern": True, "locl": False}),
        ("/ì", base, {"kern": True, "locl": False}),
    ):
        left = _kern_delta(output, text, features)
        right = _kern_delta(source, text, features)
        if left is None or right is None or left != right:
            gaps.append(f"{text}:{left}!={right}")
    return gaps


def _kern_delta(path: Path, text: str, features: dict) -> int | None:
    font, order = _shape_font(path)
    infos, positions = _shape_buffer(font, text, None, features, False)
    if not infos:
        return None
    tt = TTFont(path, lazy=True)
    try:
        raw = int(tt["hmtx"][order[infos[0].codepoint]][0])
    finally:
        tt.close()
    return int(positions[0].x_advance) - raw


def _vertical_source_checks(path: Path, font, recipe: dict, style: str) -> list[dict]:
    source_path = _source_path(recipe, "kanji", style)
    source = TTFont(source_path)
    try:
        advance = {"compared": 0, "uncompared": 0, "mismatch": 0}
        advance_bad = []
        out_v = font["vmtx"].metrics if "vmtx" in font else {}
        src_v = source["vmtx"].metrics if "vmtx" in source else {}
        out_cmap = font.getBestCmap() or {}
        src_cmap = source.getBestCmap() or {}
        for code in sorted(set(src_cmap) & set(out_cmap)):
            out_name = out_cmap[code]
            src_name = src_cmap[code]
            if out_name not in out_v or src_name not in src_v:
                advance["uncompared"] += 1
                continue
            advance["compared"] += 1
            if int(out_v[out_name][0]) != int(src_v[src_name][0]):
                advance["mismatch"] += 1
                if len(advance_bad) < 8:
                    advance_bad.append(f"U+{code:04X}:{out_v[out_name][0]}!={src_v[src_name][0]}")
        origin = {"compared": 0, "uncompared": 0, "mismatch": 0}
        origin_bad = []
        for code in sorted(range_codes(recipe["kana"]["ranges"])):
            name = out_cmap.get(code)
            src_name = src_cmap.get(code)
            if name is None or src_name is None:
                origin["uncompared"] += 1
                continue
            actual = _vertical_origin(font, name)
            wanted = _vertical_origin(source, src_name)
            if actual is None or wanted is None:
                origin["uncompared"] += 1
                continue
            origin["compared"] += 1
            # 曲線変換の端は 1 ユニット前後まで動く。整数にした差が 1 を超えたときだけ見る。
            if abs(round(actual) - round(wanted)) > 1:
                origin["mismatch"] += 1
                if len(origin_bad) < 8:
                    origin_bad.append(f"U+{code:04X}:{actual:.2f}!={wanted:.2f}")
        sample = "「ー、あ漢"
        shape = {"compared": 0, "uncompared": 0, "mismatch": 0}
        shape_bad = []
        order = _shape_font(path)[1]
        hb_font = _shape_font(path)[0]
        src_hb = _shape_font(source_path)[0]
        for language in _VERT_LANGS:
            infos, positions = _shape_buffer(hb_font, sample, language, _VERT_FEATURES, True)
            _src_infos, src_positions = _shape_buffer(src_hb, sample, language, _VERT_FEATURES, True)
            if not positions or not src_positions:
                shape["uncompared"] += 1
                continue
            if len(positions) != len(src_positions):
                shape["compared"] += 1
                shape["mismatch"] += 1
                if len(shape_bad) < 8:
                    shape_bad.append(f"{language}:len")
                continue
            for info, pos, src_pos in zip(infos, positions, src_positions, strict=True):
                shape["compared"] += 1
                vadv = int(font["vmtx"][order[info.codepoint]][0])
                if int(pos.y_offset) != int(src_pos.y_offset) or int(pos.y_advance) != int(src_pos.y_advance):
                    shape["mismatch"] += 1
                    if len(shape_bad) < 8:
                        shape_bad.append(f"{language}:offset")
                elif int(pos.y_advance) != -vadv:
                    shape["mismatch"] += 1
                    if len(shape_bad) < 8:
                        shape_bad.append(f"{language}:{order[info.codepoint]}")
        checks = [
            _count_check(f"{style}-vertical-advance", advance, advance_bad),
            _count_check(f"{style}-vertical-origin", origin, origin_bad),
            _count_check(f"{style}-vertical-shape", shape, shape_bad),
        ]
        return checks
    finally:
        source.close()


def _vertical_origin(font, name: str) -> float | None:
    if "vmtx" not in font or name not in font["vmtx"].metrics:
        return None
    tsb = int(font["vmtx"].metrics[name][1])
    bounds = _outline_bounds(font, name)
    if bounds is None:
        return float(tsb)
    return tsb + bounds[3]


def _shape_font(path: Path):
    key = str(path)
    cached = _SHAPE.get(key)
    if cached is None:
        face = hb.Face(path.read_bytes())
        font = hb.Font(face)
        font.scale = (face.upem, face.upem)
        order = TTFont(path, lazy=True).getGlyphOrder()
        cached = (font, order)
        _SHAPE[key] = cached
    return cached


def _shape_first(path: Path, text: str, features: dict) -> tuple[int, int] | None:
    font, _order = _shape_font(path)
    _infos, positions = _shape_buffer(font, text, None, features, False)
    if not positions:
        return None
    pos = positions[0]
    return int(pos.x_offset), int(pos.x_advance)


def _shape_names(
    path: Path, text: str, language: str | None, features: dict, vertical: bool = False, script: str | None = None
) -> list[str]:
    font, order = _shape_font(path)
    infos, _positions = _shape_buffer(font, text, language, features, vertical, script)
    return [order[info.codepoint] for info in infos]


def _shape_buffer(font, text: str, language: str | None, features: dict, vertical: bool, script: str | None = None):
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
    elif script:
        buf.script = script
    hb.shape(font, buf, features)
    return buf.glyph_infos, buf.glyph_positions


def _count_check(name: str, counts: dict, samples: list[str]) -> dict:
    status = "PASS" if counts["compared"] and not counts["mismatch"] else "FAIL"
    detail = f"compared {counts['compared']} uncompared {counts['uncompared']} mismatch {counts['mismatch']}"
    if samples:
        detail += " " + " ".join(samples[:8])
    return _check(name, status, detail)


def _artifact_check(paths: list[Path]) -> dict:
    report_path = BUILD / "build.json"
    if not report_path.is_file():
        return _check("artifacts", "FAIL", "build.json がありません")
    report = json.loads(report_path.read_text(encoding="utf-8"))
    built = {item["style"]: item for item in report.get("faces") or []}
    found = {path.stem.split("-", 1)[1]: path for path in paths}
    if set(built) != set(found):
        return _check("artifacts", "FAIL", f"build {' '.join(sorted(built))} / disk {' '.join(sorted(found))}")
    bad = []
    for style, path in sorted(found.items()):
        item = built[style]
        if _file_sha256(path) != item.get("sha256"):
            bad.append(style)
        listed = {int(slice_info["index"]): slice_info for slice_info in item.get("web_slices") or []}
        disk = {}
        web = path.parent / "web"
        for slice_path in web.glob(f"RitsuSansUIJP-{style}.*.woff2"):
            _slice_style, index = parse_slice_name(slice_path.name)
            disk[index] = slice_path
        if set(listed) != set(disk):
            bad.append(f"{style}-slices")
            continue
        for index, slice_path in disk.items():
            if _file_sha256(slice_path) != listed[index].get("sha256"):
                bad.append(f"{style}.{index}")
    dist = paths[0].parent
    if _file_sha256(dist / "web" / "RitsuSansUIJP.css") != report.get("web_css_sha256"):
        bad.append("css")
    if _file_sha256(dist / "web" / "index.json") != report.get("web_index_sha256"):
        bad.append("index")
    if bad:
        return _check("artifacts", "FAIL", " ".join(bad))
    return _check("artifacts", "PASS", f"{len(found)} faces")


def _file_sha256(path: Path) -> str:
    if not path.is_file():
        return ""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _source(recipe: dict, key: str, file_name: str) -> Path:
    return SOURCES / recipe["sources"][key].format(file=file_name)


def _source_digit_check(path: Path, font, upem: int, recipe: dict, style: str) -> list[str]:
    """英数字をベースのままにしたとき、送りが素材と一致するかを見る。"""
    source = TTFont(_source_path(recipe, "kanji", style))
    try:
        src_cmap = source.getBestCmap() or {}
        out_cmap = font.getBestCmap() or {}
        fw = recipe["metrics"].get("fullwidth_alnum_advance_em")
        digit_em = recipe["metrics"].get("fullwidth_digit_advance_em")
        if recipe["policy"].get("fullwidth_digits") == "trim" and digit_em is not None:
            fw_target = int(round(float(digit_em) * upem))
            digit_trimmed = True
        elif fw is not None:
            fw_target = int(round(float(fw) * upem))
            digit_trimmed = False
        else:
            fw_target = upem
            digit_trimmed = False
        errors = []
        for char in ("0", "A", "０"):
            code = ord(char)
            if code not in src_cmap or code not in out_cmap:
                errors.append(f"{char} missing")
                continue
            src_adv = source["hmtx"][src_cmap[code]][0]
            out_adv = font["hmtx"][out_cmap[code]][0]
            if char == "０" and (digit_trimmed or fw is not None):
                want = fw_target
            else:
                want = src_adv
            if out_adv != want:
                errors.append(f"{char}:{out_adv}!={want}")
        full = _shape(path, "０１２３４５６７８９", {})
        advances = [pos.x_advance for pos in full[1]]
        if any(adv != fw_target for adv in advances):
            errors.append(f"fullwidth digits are not {fw_target}")
        return errors
    finally:
        source.close()


def _digit_contract(path: Path, upem: int) -> list[str]:
    errors = []
    default = _shape(path, "0123456789", {})
    tnum = _shape(path, "0123456789", {"tnum": True})
    pnum = _shape(path, "0123456789", {"pnum": True})
    both = _shape(path, "0123456789", {"tnum": True, "pnum": True})
    zero = _shape(path, "0", {"zero": True})
    zero_t = _shape(path, "0", {"tnum": True, "zero": True})
    zero_p = _shape(path, "0", {"pnum": True, "zero": True})
    full = _shape(path, "０１２３４５６７８９", {})
    full_p = _shape(path, "０１２３４５６７８９", {"pnum": True})

    def advances(result):
        return [pos.x_advance for pos in result[1]]

    def gids(result):
        return [info.codepoint for info in result[0]]

    if len(set(advances(default))) != 1:
        errors.append("default digits are not tabular")
    if advances(tnum) != advances(default) or gids(tnum) != gids(default):
        errors.append("tnum differs from default tabular digits")
    if len(set(advances(pnum))) < 2:
        errors.append("pnum has no width difference")
    if gids(both) != gids(pnum):
        errors.append("tnum+pnum did not resolve to pnum")
    if gids(zero) == gids(_shape(path, "0", {})):
        errors.append("zero feature did not change the glyph")
    if advances(zero_t) != advances(_shape(path, "0", {"tnum": True})):
        errors.append("tnum+zero changed the tabular width")
    if advances(zero_p) != [advances(pnum)[0]]:
        errors.append("pnum+zero changed the proportional width")
    plain = diagonal_ratio(path, gids(_shape(path, "0", {}))[0])
    slashed = diagonal_ratio(path, gids(zero)[0])
    if slashed < plain + 0.08:
        errors.append(f"slashed zero is not darker on the diagonal ({plain:.2f} -> {slashed:.2f})")
    if plain > 0.55:
        errors.append("default zero looks slashed")
    if any(adv != upem for adv in advances(full)):
        errors.append("fullwidth digits are not em-wide")
    if gids(full) != gids(full_p):
        errors.append("pnum changed fullwidth digits")
    return errors


def diagonal_ratio(path: Path, glyph_id: int) -> float:
    face = freetype.Face(str(path))
    face.set_char_size(220 * 64)
    face.load_glyph(glyph_id, freetype.FT_LOAD_RENDER | freetype.FT_LOAD_NO_HINTING)
    bitmap = face.glyph.bitmap
    width, rows, pitch = bitmap.width, bitmap.rows, bitmap.pitch
    if width < 8 or rows < 8:
        return 0.0
    return ratio_from_bitmap(bitmap.buffer, width, rows, pitch)


def ratio_from_bitmap(buffer, width: int, rows: int, pitch: int) -> float:
    """斜線0は右上から左下へ抜ける。両対角を見て濃い方を返す。"""

    def score(anti: bool) -> float:
        dark = 0
        total = 0
        for y in range(int(rows * 0.2), int(rows * 0.8)):
            t = y / max(rows - 1, 1)
            x = int((1 - t if anti else t) * (width - 1))
            if buffer[y * pitch + x] > 40:
                dark += 1
            total += 1
        return dark / total if total else 0.0

    return max(score(False), score(True))


def _shape(path: Path, text: str, features: dict):
    data = Path(path).read_bytes()
    face = hb.Face(data)
    font = hb.Font(face)
    font.scale = (face.upem, face.upem)
    buf = hb.Buffer()
    buf.add_str(text)
    buf.guess_segment_properties()
    hb.shape(font, buf, features)
    return buf.glyph_infos, buf.glyph_positions


def _woff_check(ttf: Path, font, style: str) -> dict:
    if (ttf.parent / f"RitsuSansUIJP-{style}.woff2").is_file():
        return _check(f"{style}-woff2", "FAIL", "一枚の WOFF2 が残っています")
    expected = {index: codes for index, codes in assign_slices(set(font.getBestCmap() or {}))}
    web = ttf.parent / "web"
    found: dict[int, Path] = {}
    for path in web.glob(f"RitsuSansUIJP-{style}.*.woff2"):
        _slice_style, index = parse_slice_name(path.name)
        found[index] = path
    if set(found) != set(expected):
        return _check(f"{style}-woff2", "FAIL", f"束 {len(found)} / 割当 {len(expected)}")
    advances = {
        code: int(font["hmtx"].metrics[name][0]) for code, name in (font.getBestCmap() or {}).items()
    }
    bad = []
    for index, path in sorted(found.items()):
        sliced = TTFont(path, lazy=True)
        try:
            cmap = sliced.getBestCmap() or {}
            if set(cmap) != set(expected[index]):
                bad.append(str(index))
                continue
            for code, name in cmap.items():
                if int(sliced["hmtx"].metrics[name][0]) != advances[code]:
                    bad.append(f"{index}:U+{code:04X}")
                    break
        finally:
            sliced.close()
    if bad:
        return _check(f"{style}-woff2", "FAIL", " ".join(bad[:8]))
    return _check(f"{style}-woff2", "PASS", f"{len(found)} 枚")


def _web_css_check(dist: Path, paths: list[Path]) -> dict:
    css_path = dist / "web" / "RitsuSansUIJP.css"
    if not css_path.is_file():
        return _check("web-css", "FAIL", "CSS がありません")
    text = css_path.read_text(encoding="utf-8")
    if "font-display: swap;" not in text:
        return _check("web-css", "FAIL", "font-display が swap ではありません")
    rules = parse_css(text)
    by_file: dict[tuple[str, int], set[int]] = {}
    for rule in rules:
        style, index = parse_slice_name(Path(rule["file"]).name)
        by_file[(style, index)] = set(rule["unicodes"])
        if not (dist / "web" / Path(rule["file"]).name).is_file():
            return _check("web-css", "FAIL", f"無い {rule['file']}")
    bad = []
    for path in paths:
        style = path.stem.split("-", 1)[1]
        font = TTFont(path, lazy=True)
        try:
            weight = int(font["OS/2"].usWeightClass)
            codes = set(font.getBestCmap() or {})
        finally:
            font.close()
        assigned = assign_slices(codes)
        seen: set[int] = set()
        for index, unicodes in assigned:
            got = by_file.get((style, index))
            if got != set(unicodes):
                bad.append(f"{style}.{index}")
                continue
            seen.update(unicodes)
            rule_weights = {rule["weight"] for rule in rules if Path(rule["file"]).name == f"RitsuSansUIJP-{style}.{index}.woff2"}
            if rule_weights != {weight}:
                bad.append(f"{style}.{index}-weight")
        if seen != codes:
            bad.append(style)
    if bad:
        return _check("web-css", "FAIL", " ".join(bad[:8]))
    return _check("web-css", "PASS", f"{len(rules)} 枚")


def _feature_tags(font) -> list[tuple[str, str]]:
    found = []
    for table_name in ("GSUB", "GPOS"):
        if table_name not in font:
            continue
        for record in font[table_name].table.FeatureList.FeatureRecord:
            found.append((record.FeatureTag, table_name))
    return found


def _uvs(font) -> set[tuple[int, int, int | None]]:
    """UVS の行き先をグリフ ID で比べる。post format 3 では名前が保存されない。"""
    gids = {name: index for index, name in enumerate(font.getGlyphOrder())}
    found = set()
    for table in font["cmap"].tables:
        if table.format != 14:
            continue
        for base, records in table.uvsDict.items():
            for record in records:
                selector = record[0] if not hasattr(record, "varSelector") else record.varSelector
                name = record[1] if not hasattr(record, "glyphName") else record.glyphName
                found.add((int(base), int(selector), None if name is None else gids.get(name)))
    return found


def _needs_ink(code: int) -> bool:
    category = __import__("unicodedata").category(chr(code))
    return category not in {"Cc", "Cf", "Zs", "Zl", "Zp"}


def _source_path(recipe: dict, key: str, style: str) -> Path:
    spec = next(item for item in weight_specs(recipe) if item["style"] == style)
    if key in {"kanji", "extra_han"}:
        file_name = kanji_stem(recipe, spec)
        master = file_name
    else:
        file_name = style
        master = _master_name(recipe, int(spec["class"]), key)
    return SOURCES / recipe["sources"][key].format(file=file_name, master=master)


def _source_cmap(recipe: dict, key: str, style: str) -> set[int]:
    return set(TTFont(_source_path(recipe, key, style), lazy=True).getBestCmap() or {})


def _weight_check(paths: list[Path], recipe: dict) -> dict:
    """公開ウェイトのスタイルが、過不足なく出力にあるかを見る。"""
    present = {int(item) for item in recipe["weights"]["present"]}
    expected = [
        str(item["style"])
        for item in weight_specs(recipe)
        if int(item["class"]) in present
    ]
    found = {path.stem.split("-", 1)[1] for path in paths}
    missing = [style for style in expected if style not in found]
    extra = sorted(found - set(expected))
    if not missing and not extra:
        return _check("weights", "PASS", f"{len(expected)} faces")
    detail = []
    if missing:
        detail.append("missing " + " ".join(missing))
    if extra:
        detail.append("extra " + " ".join(extra))
    return _check("weights", "FAIL", "; ".join(detail))


def _check(name: str, status: str, detail: str) -> dict:
    return {"name": name, "status": status, "detail": detail}


def _finish(checks: list[dict], faces: list[dict]) -> dict:
    counts = {status: sum(item["status"] == status for item in checks) for status in ("PASS", "FAIL", "NOT_RUN", "NA")}
    failed = [item for item in checks if item["status"] == "FAIL"]
    return {"counts": counts, "failed": failed, "checks": checks, "faces": faces}
