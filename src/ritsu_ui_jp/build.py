"""Noto Sans JP を土台に、かな・欧文・数字・差分漢字を載せる。"""

from __future__ import annotations

import hashlib
import json
import unicodedata
from pathlib import Path

from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import OverlapMode, instantiateVariableFont

from ritsu_ui_jp.config import BUILD, SOURCES, WEIGHTS, dist_dir, load_recipe
from ritsu_ui_jp.convert import draw_glyph, measure_width, otf_to_ttf, shift_glyph
from ritsu_ui_jp.layout import (
    _strings,
    add_kern_pairs,
    add_single_subst,
    apply_style_bits,
    classify_new_glyphs,
    copy_mapped_feature,
    drop_features,
    extract_kern_pairs,
    fit_vertical_metrics,
    map_pairs_by_unicode,
    set_family_names,
)
from ritsu_ui_jp.sets import (
    differential_han,
    han_set,
    japanese_source_codes,
    official_kanji,
    prioritized,
    required_kanji,
)

DIGIT_CODES = [ord(ch) for ch in "0123456789"]
PUNCTUATION = {
    0x3000, 0x3001, 0x3002, 0x3008, 0x3009, 0x300A, 0x300B, 0x300C, 0x300D,
    0x300E, 0x300F, 0x3010, 0x3011, 0x3014, 0x3015, 0x30A0, 0x30FB, 0x30FC,
}


def _source(recipe: dict, key: str, **fields: str) -> Path:
    return SOURCES / recipe["sources"][key].format(**fields)


def _expect_policy(recipe: dict) -> None:
    """プリセットが今のビルドの処理と一致するときだけ進める。"""
    expected = {
        "kana_fit": "sidebearing",
        "hiragana_overflow": "ink-plus-sidebearing",
        "katakana_overflow": "keep-source",
        "fullwidth_digits": "em",
        "pnum": "same-outline",
        "zero": "nearest-static-master",
        "overlap": "remove",
        "vertical_metrics": "source-line-box",
        "vertical_alternates": "base",
        "mkmk": "copy-mapped",
        "kern": "kept-base-replaced-donor",
    }
    policy = recipe["policy"]
    for key, value in expected.items():
        if policy[key] != value:
            raise SystemExit(f"プリセット {recipe['id']} の {key}={policy[key]} は未対応です")
    if set(policy["drop_features"]) != {"palt", "halt", "vpal", "vhal"}:
        raise SystemExit(f"プリセット {recipe['id']} の drop_features は未対応です")


def build_all(weights: list[int] | None = None, out_dir: Path | None = None) -> dict:
    recipe = load_recipe()
    _expect_policy(recipe)
    selected = [item for item in WEIGHTS if weights is None or item["class"] in weights]
    if not selected:
        raise SystemExit("対象ウェイトがありません")
    out = out_dir or dist_dir()
    out.mkdir(parents=True, exist_ok=True)
    BUILD.mkdir(parents=True, exist_ok=True)
    print("文字集合を計算", flush=True)
    plan = make_plan(recipe)
    plan_path = BUILD / "plan.json"
    _write_json(plan_path, _public_plan(plan))
    print(
        f"  必須漢字 {len(plan['required'])} 欠落 {len(plan['missing'])} "
        f"差分候補 {len(plan['differential'])}",
        flush=True,
    )
    faces = []
    for spec in selected:
        faces.append(build_face(recipe, plan, spec, out))
    report = {
        "recipe_status": recipe["status"],
        "hiragana_advance_em": recipe["metrics"]["hiragana_advance_em"],
        "katakana_advance_em": recipe["metrics"]["katakana_advance_em"],
        "weights_available": [item["class"] for item in WEIGHTS],
        "weights_absent": [200, 800],
        "missing_required_kanji": plan["missing"],
        "faces": faces,
        "unapproved": unapproved_notes(recipe),
    }
    _write_json(BUILD / "build.json", report)
    return report


def build_face(recipe: dict, plan: dict, spec: dict, out_dir: Path) -> dict:
    weight = int(spec["class"])
    style = str(spec["style"])
    print(f"build {style} {weight}", flush=True)
    base = TTFont(_source(recipe, "kanji", file=spec["file"]))
    otf_to_ttf(base, float(recipe["curves"]["max_error"]))
    donor = _instance(_source(recipe, "kana_latin"), weight)
    biz_name = "Bold" if weight >= int(recipe["policy"]["zero_bold_from"]) else "Regular"
    biz = TTFont(_source(recipe, "slashed_zero", master=biz_name))
    symbols = [
        _instance(SOURCES / item["path"], weight, item.get("wdth"))
        for item in recipe["sources"]["symbol"]
    ]
    cjk = TTFont(_source(recipe, "extra_han", file=spec["file"]))
    replaced, exceptions = _replace_non_han(base, donor, recipe)
    digit_info = _build_digits(base, donor, biz, recipe)
    added, excluded = _add_codepoints(
        base,
        plan["add_list"],
        int(plan["mandatory_count"]),
        int(recipe["limits"]["hard"]),
        float(recipe["curves"]["max_error"]),
        cjk,
        symbols,
    )
    _import_mkmk_marks(base, donor, float(recipe["curves"]["max_error"]))
    mkmk = copy_mapped_feature(donor, base, "mkmk", "GPOS")
    print(f"  mkmk lookup {mkmk}", flush=True)
    _rebuild_kern(base, donor, replaced, recipe)
    dropped = []
    for table_name in ("GPOS",):
        dropped.extend(drop_features(base[table_name].table, set(recipe["policy"]["drop_features"])))
    info = dict(recipe["names"])
    info["copyright"] = _copyright()
    set_family_names(base, info, style, bool(spec["ribbi"]))
    apply_style_bits(base, weight, style)
    metrics = fit_vertical_metrics(base)
    _stamp(base)
    tmp = BUILD / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    ttf_tmp = tmp / f"RitsuUIJP-{style}.ttf"
    woff_tmp = tmp / f"RitsuUIJP-{style}.woff2"
    base.recalcTimestamp = False
    base.save(ttf_tmp, reorderTables=True)
    _save_woff2(ttf_tmp, woff_tmp)
    # 再読込できるものだけ公開先へ移す。
    TTFont(ttf_tmp)
    TTFont(woff_tmp)
    ttf_path = out_dir / ttf_tmp.name
    woff_path = out_dir / woff_tmp.name
    ttf_path.write_bytes(ttf_tmp.read_bytes())
    woff_path.write_bytes(woff_tmp.read_bytes())
    cmap = _cmap(TTFont(ttf_path))
    return {
        "weight": weight,
        "style": style,
        "ttf": str(ttf_path),
        "woff2": str(woff_path),
        "sha256": _sha256(ttf_path),
        "woff2_sha256": _sha256(woff_path),
        "glyphs": TTFont(ttf_path)["maxp"].numGlyphs,
        "cmap": len(cmap),
        "bytes": ttf_path.stat().st_size,
        "replaced": len(replaced),
        "kana_exceptions": exceptions,
        "digits": digit_info,
        "added": added,
        "excluded_budget": excluded,
        "dropped_features": sorted(set(dropped)),
        "metrics": metrics,
        "slashed_zero_master": biz_name,
        "mkmk_lookups": mkmk,
    }


def make_plan(recipe: dict | None = None) -> dict:
    recipe = recipe or load_recipe()
    ucd = SOURCES / "upstream/ucd"
    han = han_set(ucd / "PropList.txt")
    k = official_kanji(ucd / "Unihan.zip")
    japanese = japanese_source_codes(ucd / "Unihan.zip")
    regular = TTFont(_source(recipe, "kanji", file="Regular"), lazy=True)
    cjk = TTFont(_source(recipe, "extra_han", file="Regular"), lazy=True)
    j = set(_cmap(regular))
    c = set(_cmap(cjk))
    for spec in WEIGHTS:
        other = set(
            _cmap(TTFont(_source(recipe, "extra_han", file=spec["file"]), lazy=True))
        )
        c &= other
    required = required_kanji(j, han, k)
    missing = sorted(required - (j | c))
    diff = differential_han(c, han, required)
    corpus = _corpus_codes()
    mandatory = sorted((required - j) & c)
    optional = prioritized((diff | (corpus - j - han)) - set(mandatory), japanese)
    return {
        "han_count": len(han),
        "required": required,
        "missing": [f"U+{code:04X}" for code in missing],
        "differential": diff,
        "mandatory_count": len(mandatory),
        "add_list": mandatory + optional,
        "j": j,
        "non_han": j - han,
        "corpus": corpus,
    }


def unapproved_notes(recipe: dict) -> list[str]:
    hira = recipe["metrics"]["hiragana_advance_em"]
    kata = recipe["metrics"]["katakana_advance_em"]
    return [
        f"ひらがなの目標送り {hira}em は利用者の指示。輪郭が収まらない字は側辺を残して広くする",
        f"カタカナの目標送り {kata}em は試作案であり、意匠の承認は未了",
        "かな・欧文の採用素材 M PLUS U は第一候補の試作であり、比較見本の承認は未了",
        "M PLUS U に比例数字の別字形が無いため、同じアウトラインの字幅違いを pnum に使用",
        "斜線付き 0 は BIZ UDゴシック Regular/Bold の近い方を使用。中間ウェイトは補間していない",
        "palt/halt/vpal/vhal は既定字送りとの二重詰めを避けるため外した",
        "200 と 800 は素材に実ウェイトが無いため生成しない",
        "縦書き代替字形は Noto Sans JP のものを維持し、M PLUS の横書き字形へは差し替えていない",
        "ヒンティング命令は CFF 素材に無く、出力は未ヒント",
        "Windows / Android / iOS の実機確認は未了",
    ]


def _import_mkmk_marks(font: TTFont, donor: TTFont, max_error: float) -> None:
    """mkmk が参照し、基底に無い結合記号を M PLUS U から足す。"""
    src_cmap = _cmap(donor)
    present_codes = set(src_cmap) & set(_cmap(font))
    src_of = {name: code for code, name in src_cmap.items()}
    table = donor["GPOS"].table
    donor_names = set(donor.getGlyphOrder())
    needed: set[int] = set()
    for record in table.FeatureList.FeatureRecord:
        if record.FeatureTag != "mkmk":
            continue
        for lookup_id in record.Feature.LookupListIndex:
            used = _strings(table.LookupList.Lookup[lookup_id]) & donor_names
            if any(name not in src_of for name in used):
                continue
            needed.update(src_of[name] for name in used if src_of[name] not in present_codes)
    glyph_set = donor.getGlyphSet()
    present = set(font.getGlyphOrder())
    for code in sorted(needed):
        src_name = src_cmap[code]
        glyph = draw_glyph(donor, glyph_set, src_name, max_error, 1.0, 0, 0)
        dest = _unique(present, _glyph_name(code))
        _install(font, dest, glyph, int(donor["hmtx"][src_name][0]), new=True)
        _set_cmap(font, code, dest)
        present.add(dest)


def _replace_non_han(font: TTFont, donor: TTFont, recipe: dict):
    cmap = _cmap(font)
    donor_cmap = _cmap(donor)
    donor_set = donor.getGlyphSet()
    max_error = float(recipe["curves"]["max_error"])
    upm = int(recipe["metrics"]["upm"])
    targets = {
        "hiragana": int(round(float(recipe["metrics"]["hiragana_advance_em"]) * upm)),
        "katakana": int(round(float(recipe["metrics"]["katakana_advance_em"]) * upm)),
    }
    min_side = int(recipe["metrics"]["min_sidebearing"])
    replaced: set[int] = set()
    exceptions: list[str] = []
    for code, dest_name in sorted(cmap.items()):
        kind = _kind(code)
        if kind is None or code not in donor_cmap:
            continue
        src_name = donor_cmap[code]
        glyph, advance, reason = _draw_fitted(
            donor, donor_set, src_name, max_error, 1.0, kind, targets.get(kind, upm), min_side, upm
        )
        _install(font, dest_name, glyph, advance, new=False)
        replaced.add(code)
        if reason:
            exceptions.append(f"U+{code:04X}:{reason}:{advance}")
    return replaced, exceptions


def _build_digits(font: TTFont, donor: TTFont, biz: TTFont, recipe: dict) -> dict:
    cmap = _cmap(font)
    donor_cmap = _cmap(donor)
    donor_set = donor.getGlyphSet()
    max_error = float(recipe["curves"]["max_error"])
    side = int(recipe["metrics"]["pnum_sidebearing"])
    min_side = int(recipe["metrics"]["min_sidebearing"])
    drawn = []
    for code in DIGIT_CODES:
        src_name = donor_cmap[code]
        glyph = draw_glyph(donor, donor_set, src_name, max_error, 1.0, 0, 0)
        xmin, xmax = measure_width(glyph)
        drawn.append((code, glyph, xmin, xmax, int(donor["hmtx"][src_name][0])))
    tabular = max(item[4] for item in drawn)
    widest = max((item[3] - item[2]) + min_side * 2 for item in drawn)
    tabular = max(tabular, widest)
    pnum_map = {}
    tnum_map = {}
    advances = []
    for code, glyph, xmin, xmax, _src_adv in drawn:
        ink = xmax - xmin
        remain = tabular - ink
        shift_glyph(glyph, (remain // 2) - xmin, 0)
        _install(font, cmap[code], glyph, tabular, new=False)
        prop = draw_glyph(donor, donor_set, donor_cmap[code], max_error, 1.0, 0, 0)
        px0, px1 = measure_width(prop)
        prop_adv = (px1 - px0) + side * 2
        shift_glyph(prop, side - px0, 0)
        prop_name = f"ritsu.pnum.{code:04X}"
        _install(font, prop_name, prop, prop_adv, new=True)
        pnum_map[cmap[code]] = prop_name
        tnum_map[prop_name] = cmap[code]
        advances.append(prop_adv)
    scale = 1000 / int(biz["head"].unitsPerEm)
    slash_name = _slashed_zero_name(biz)
    slash = draw_glyph(biz, biz.getGlyphSet(), slash_name, max_error, scale, 0, 0)
    sx0, sx1 = measure_width(slash)
    slash_tab = shift_glyph(_clone(slash), (tabular - (sx1 - sx0)) // 2 - sx0, 0)
    zero_t = "ritsu.zero.tnum"
    _install(font, zero_t, slash_tab, tabular, new=True)
    prop_zero_adv = advances[0]
    slash_prop = draw_glyph(biz, biz.getGlyphSet(), slash_name, max_error, scale, 0, 0)
    zx0, zx1 = measure_width(slash_prop)
    shift_glyph(slash_prop, (prop_zero_adv - (zx1 - zx0)) // 2 - zx0, 0)
    zero_p = "ritsu.zero.pnum"
    _install(font, zero_p, slash_prop, prop_zero_adv, new=True)
    add_single_subst(font, "tnum", tnum_map)
    add_single_subst(font, "pnum", pnum_map)
    add_single_subst(
        font,
        "zero",
        {cmap[0x30]: zero_t, pnum_map[cmap[0x30]]: zero_p},
    )
    if len(set(advances)) < 2:
        raise RuntimeError("pnum の字幅差を作れませんでした")
    return {"tabular": tabular, "proportional": advances}


def _add_codepoints(font, codes, mandatory_count, hard_limit, max_error, cjk, symbol_fonts):
    cmap = _cmap(font)
    sources = [(cjk, cjk.getGlyphSet(), _cmap(cjk))]
    for item in symbol_fonts:
        sources.append((item, item.getGlyphSet(), _cmap(item)))
    present = set(font.getGlyphOrder())
    added = 0
    excluded: list[str] = []
    new_names: list[str] = []
    total = len(codes)
    for index, code in enumerate(codes, start=1):
        if code in cmap:
            continue
        if len(present) + 1 > hard_limit:
            excluded.extend(f"U+{item:04X}" for item in codes[index - 1 :] if item not in cmap)
            if index <= mandatory_count:
                raise RuntimeError("必須漢字をグリフ上限内に収められません")
            break
        chosen = None
        for src_font, src_set, src_cmap in sources:
            if code in src_cmap:
                chosen = (src_font, src_set, src_cmap[code])
                break
        if chosen is None:
            excluded.append(f"U+{code:04X}:no-source")
            continue
        src_font, src_set, src_name = chosen
        glyph = draw_glyph(src_font, src_set, src_name, max_error, 1.0, 0, 0)
        name = _unique(present, _glyph_name(code))
        advance = int(src_font["hmtx"][src_name][0])
        _install(font, name, glyph, advance, new=True)
        _set_cmap(font, code, name)
        if "vmtx" in font and "vmtx" in src_font:
            font["vmtx"][name] = src_font["vmtx"][src_name]
        present.add(name)
        new_names.append(name)
        added += 1
        if index % 5000 == 0 or index == total:
            print(f"  追加字形 {index}/{total}", flush=True)
    classify_new_glyphs(font, new_names)
    return added, excluded


def _rebuild_kern(font, donor, replaced: set[int], recipe: dict) -> None:
    base_pairs = extract_kern_pairs(font)
    donor_pairs = extract_kern_pairs(donor)
    # 差し替え前の Noto カーニングは、残したグリフ同士だけ使う。
    original = TTFont(_source(recipe, "kanji", file="Regular"))
    kept = map_pairs_by_unicode(base_pairs, original, font, _cmap_codes(font) - replaced)
    imported = map_pairs_by_unicode(donor_pairs, donor, font, replaced)
    kept.update(imported)
    drop_features(font["GPOS"].table, {"kern"})
    add_kern_pairs(font, kept)


def _draw_fitted(font, glyph_set, name, max_error, scale, kind, target, min_side, em):
    glyph = draw_glyph(font, glyph_set, name, max_error, scale, 0, 0)
    xmin, xmax = measure_width(glyph)
    src_adv = int(round(font["hmtx"][name][0] * scale))
    reason = ""
    if kind in {"hiragana", "katakana"}:
        ink = xmax - xmin
        remain = target - ink
        if remain >= min_side * 2:
            advance = target
            shift_glyph(glyph, (remain // 2) - xmin, 0)
        elif kind == "hiragana" and ink + min_side * 2 < src_adv:
            advance = ink + min_side * 2
            shift_glyph(glyph, ((advance - ink) // 2) - xmin, 0)
            reason = "wider-than-0.85em"
        else:
            advance = src_adv
            reason = "narrow-sidebearing"
    elif kind == "em" and src_adv != em:
        ink = xmax - xmin
        advance = em
        if ink < em:
            shift_glyph(glyph, ((em - ink) // 2) - xmin, 0)
        reason = "em-width"
    else:
        advance = src_adv
    return glyph, advance, reason


def _install(font, name: str, glyph, advance: int, new: bool) -> None:
    if new:
        order = list(font.getGlyphOrder())
        if name in order:
            raise RuntimeError(f"グリフ名が重複: {name}")
        font.setGlyphOrder(order + [name])
    old_ymax = 0
    if not new and name in font["glyf"]:
        old_ymax = int(getattr(font["glyf"][name], "yMax", 0) or 0)
    font["glyf"][name] = glyph
    lsb = int(getattr(glyph, "xMin", 0) or 0)
    font["hmtx"][name] = (int(advance), lsb)
    if new and "vmtx" in font:
        top = int(getattr(glyph, "yMax", 0) or 0)
        font["vmtx"][name] = (int(font["head"].unitsPerEm), int(font["OS/2"].sTypoAscender) - top)
    if not new and "vmtx" in font and name in font["vmtx"].metrics:
        vert_adv, tsb = font["vmtx"][name]
        new_ymax = int(getattr(glyph, "yMax", 0) or 0)
        font["vmtx"][name] = (vert_adv, int(tsb + (new_ymax - old_ymax)))


def _kind(code: int) -> str | None:
    if code in DIGIT_CODES:
        return None
    if code == 0x20 or 0x21 <= code <= 0x7E:
        return "ascii"
    if 0xFF10 <= code <= 0xFF19:
        return "em"
    if code in {0x3099, 0x309A}:
        return "mark"
    category = unicodedata.category(chr(code))
    if category in {"Lo", "Lm"} and 0x3041 <= code <= 0x3096:
        return "hiragana"
    kana_letter = category in {"Lo", "Lm"} and (
        0x30A1 <= code <= 0x30FA
        or 0x31F0 <= code <= 0x31FF
    )
    if kana_letter and code not in {0x30FB, 0x30FC, 0x30A0}:
        return "katakana"
    if code in PUNCTUATION or 0xFF01 <= code <= 0xFF60 or 0xFF61 <= code <= 0xFF9F:
        return "keep"
    return None


def _instance(path: Path, weight: int, width: int | None = None) -> TTFont:
    font = TTFont(path)
    limits = {"wght": weight}
    if width is not None:
        limits["wdth"] = width
    try:
        return instantiateVariableFont(font, limits, inplace=False, overlap=OverlapMode.REMOVE)
    except Exception as error:
        print(f"  overlap除去に失敗したためフラグ維持: {error}", flush=True)
        return instantiateVariableFont(
            TTFont(path), limits, inplace=False, overlap=OverlapMode.KEEP_AND_SET_FLAGS
        )


def _slashed_zero_name(font: TTFont) -> str:
    table = font["GSUB"].table
    for record in table.FeatureList.FeatureRecord:
        if record.FeatureTag != "zero":
            continue
        for lookup_id in record.Feature.LookupListIndex:
            lookup = table.LookupList.Lookup[lookup_id]
            for subtable in lookup.SubTable:
                mapping = getattr(subtable, "mapping", None)
                if mapping and "zero" in mapping:
                    return mapping["zero"]
    raise RuntimeError("BIZ UDゴシックに斜線付き 0 がありません")


def _cmap(font) -> dict[int, str]:
    return dict(font.getBestCmap() or {})


def _cmap_codes(font) -> set[int]:
    return set(_cmap(font))


def _set_cmap(font, code: int, name: str) -> None:
    for table in font["cmap"].tables:
        if not table.isUnicode() or table.format == 14:
            continue
        if table.format == 4 and code > 0xFFFF:
            continue
        table.cmap[code] = name
    if code > 0xFFFF:
        _ensure_format12(font)
        for table in font["cmap"].tables:
            if table.format == 12:
                table.cmap[code] = name


def _ensure_format12(font) -> None:
    from fontTools.ttLib.tables._c_m_a_p import CmapSubtable

    for table in font["cmap"].tables:
        if table.format == 12:
            return
    table = CmapSubtable.newSubtable(12)
    table.platformID = 3
    table.platEncID = 10
    table.language = 0
    table.cmap = {}
    for existing in font["cmap"].tables:
        if existing.isUnicode() and existing.format in {4, 12, 13}:
            table.cmap.update(existing.cmap)
    font["cmap"].tables.append(table)


def _unique(existing: set[str], name: str) -> str:
    if name not in existing:
        return name
    index = 1
    while f"{name}.{index}" in existing:
        index += 1
    return f"{name}.{index}"


def _glyph_name(code: int) -> str:
    if code <= 0xFFFF:
        return f"uni{code:04X}"
    return f"u{code:05X}"


def _clone(glyph):
    from copy import deepcopy

    return deepcopy(glyph)


def _stamp(font) -> None:
    font["head"].created = 0
    font["head"].modified = 0
    font["head"].checkSumAdjustment = 0
    if "post" in font:
        font["post"].isFixedPitch = 0
    if "DSIG" in font:
        del font["DSIG"]


def _save_woff2(ttf_path: Path, woff_path: Path) -> None:
    font = TTFont(ttf_path)
    font.flavor = "woff2"
    font.recalcTimestamp = False
    font.save(woff_path)


def _copyright() -> str:
    parts = [
        "Copyright 2014-2021 Adobe (http://www.adobe.com/).",
        "Copyright 2025 The M+ FONTS Project Authors (https://github.com/coz-m/MPLUS_FONTS).",
        "Copyright 2022 The BIZ UDGothic Project Authors (https://github.com/googlefonts/morisawa-biz-ud-gothic).",
        "Copyright 2022 The Noto Project Authors (https://github.com/notofonts/latin-greek-cyrillic).",
        "Copyright 2022 The Noto Project Authors (https://github.com/notofonts/canadian-aboriginal).",
        "Copyright 2022 The Noto Project Authors (https://github.com/notofonts/thai).",
    ]
    return " ".join(parts)


def _corpus_codes() -> set[int]:
    text = (Path(__file__).resolve().parents[2] / "data/corpus.txt").read_text(encoding="utf-8")
    return {ord(ch) for ch in text if unicodedata.category(ch) not in {"Cc", "Cf"}}


def _public_plan(plan: dict) -> dict:
    return {
        "han_count": plan["han_count"],
        "required_kanji": len(plan["required"]),
        "missing_required_kanji": plan["missing"],
        "differential": len(plan["differential"]),
        "add_list": len(plan["add_list"]),
        "required_non_han": len(plan["non_han"]),
    }


def _write_json(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    digest.update(path.read_bytes())
    return digest.hexdigest()
