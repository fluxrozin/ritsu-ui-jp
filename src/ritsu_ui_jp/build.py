"""漢字ベースに、かな・欧文・数字・差分漢字を載せる。"""

from __future__ import annotations

import hashlib
import json
import unicodedata
import zipfile
from pathlib import Path
from tempfile import NamedTemporaryFile

from fontTools.otlLib.builder import buildLookup, buildSingleSubstSubtable
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import OverlapMode, instantiateVariableFont

from ritsu_ui_jp.config import FONT_TIMESTAMP, ROOT, SOURCES, dist_dir, load_lock, load_recipe, weight_specs
from ritsu_ui_jp.web import finalize_web, public_slices, publish_style_web
from ritsu_ui_jp.convert import draw_glyph, measure_width, otf_to_ttf, shift_glyph
from ritsu_ui_jp.layout import (
    _strings,
    add_kern_pairs,
    install_localized_feature,
    apply_style_bits,
    classify_new_glyphs,
    copy_mapped_feature,
    drop_features,
    extract_kern_pairs,
    fit_vertical_metrics,
    glyph_unicodes,
    keep_named_pairs,
    map_pairs_by_unicode,
    normalize_layout,
    palt_adjustments,
    second_class_zero_adjustments,
    set_family_names,
)
from ritsu_ui_jp.sets import (
    differential_han,
    han_set,
    japanese_source_codes,
    official_kanji,
    parse_property_ranges,
    prioritized,
    required_kanji,
)


def _source(recipe: dict, key: str, **fields: str) -> Path:
    return SOURCES / recipe["sources"][key].format(**fields)


def _verify_sources(recipe: dict, specs: list[dict]) -> None:
    """ビルドが開く素材を、ロックのハッシュか固定 ZIP の中身と照合する。"""
    lock = {item["path"]: item["sha256"] for item in load_lock()["file"]}
    seen: set[Path] = set()
    checked_zips: set[str] = set()
    for path in _recipe_sources(recipe, specs):
        if path in seen:
            continue
        seen.add(path)
        rel = path.relative_to(SOURCES).as_posix()
        if rel in lock:
            _require_sha256(path, lock[rel])
            continue
        if _verify_zip_member(path, lock, checked_zips):
            continue
        raise SystemExit(f"ロックに無い素材を使います: {rel}")


def _recipe_sources(recipe: dict, specs: list[dict]) -> list[Path]:
    paths = [SOURCES / recipe["coverage"][key] for key in ("proplist", "unihan", "unicode_data", "emoji_data")]
    kana_key = "kana"
    for spec in specs:
        weight = int(spec["class"])
        stem = kanji_stem(recipe, spec)
        paths.append(_source(recipe, "kanji", file=stem))
        if "extra_han" in recipe["sources"]:
            paths.append(_source(recipe, "extra_han", file=stem))
        paths.append(_source(recipe, kana_key, master=_master_name(recipe, weight, kana_key), file=str(spec["style"])))
        if "marks" in recipe["sources"]:
            paths.append(_source(recipe, "marks", master=_master_name(recipe, weight, "marks"), file=str(spec["style"])))
    for item in recipe["sources"].get("symbol") or []:
        paths.append(SOURCES / item["path"])
    return paths


def _require_sha256(path: Path, expected: str) -> None:
    if not path.is_file():
        raise SystemExit(f"素材がありません: {path}")
    actual = _sha256(path)
    if actual != expected:
        raise SystemExit(f"ハッシュ不一致: {path.relative_to(SOURCES).as_posix()} {actual}")


def _verify_zip_member(path: Path, lock: dict[str, str], checked: set[str] | None = None) -> bool:
    """ロックした ZIP の中のファイルと、展開済みのバイト列を比べる。"""
    if path.suffix.lower() not in {".otf", ".ttf"}:
        return False
    checked = checked if checked is not None else set()
    for rel_zip, digest in lock.items():
        if not rel_zip.endswith(".zip"):
            continue
        zip_path = SOURCES / rel_zip
        if not zip_path.is_file():
            continue
        with zipfile.ZipFile(zip_path) as archive:
            if path.name not in archive.namelist():
                continue
            if rel_zip not in checked:
                _require_sha256(zip_path, digest)
                checked.add(rel_zip)
            if not path.is_file() or archive.read(path.name) != path.read_bytes():
                raise SystemExit(f"展開済みの素材が ZIP と違います: {path.name}")
            return True
    return False


def _expect_policy(recipe: dict) -> None:
    """レシピが今のビルドの処理と一致するときだけ進める。"""
    policy = recipe["policy"]
    expected = {
        "kana_fit": "palt",
        "hiragana_overflow": "palt",
        "katakana_overflow": "palt",
        "punctuation": "base-palt",
        "fullwidth_digits": "trim",
        "pnum": "base",
        "zero": "base",
        "latin": "base",
        "digits": "base",
        "overlap": "remove",
        "vertical_metrics": "source-line-box",
        "vertical_alternates": "base",
        "mkmk": "copy-mapped",
        "kern": "kana-pair-donor",
        "sidebearing_after_palt": "warn",
        "regional_locl": "full-japanese",
        "symbols": "missing-category",
    }
    for key, value in expected.items():
        if policy.get(key) != value:
            raise SystemExit(f"レシピの {key}={policy.get(key)} は未対応です")
    drops = {"palt", "halt", "vpal", "vhal", "hwid", "fwid", "pwid"}
    if set(policy["drop_features"]) != drops:
        raise SystemExit("レシピの drop_features は未対応です")
    if recipe.get("metrics", {}).get("fullwidth_digit_advance_em") is None:
        raise SystemExit("レシピに全角数字の送りがありません")
    if "kana" not in recipe["sources"]:
        raise SystemExit("レシピに kana 素材がありません")
    if "ranges" not in recipe.get("kana", {}):
        raise SystemExit("レシピに仮名の範囲がありません")
    if recipe["features"]["hints"]:
        raise SystemExit("レシピのヒント生成は未対応です")
    weight_specs(recipe)


def build_all(weights: list[int] | None = None, out_dir: Path | None = None, recipe: dict | None = None) -> dict:
    recipe = recipe or load_recipe()
    _expect_policy(recipe)
    present = {int(item) for item in recipe["weights"]["present"]}
    known = weight_specs(recipe)
    selected = [
        item
        for item in known
        if item["class"] in present and (weights is None or item["class"] in weights)
    ]
    if not selected:
        raise SystemExit("対象ウェイトがありません")
    _verify_sources(recipe, selected)
    out = out_dir or dist_dir()
    out.mkdir(parents=True, exist_ok=True)
    print("文字集合を計算", flush=True)
    plan = make_plan(recipe)
    plan_path = out / "plan.json"
    _write_json(plan_path, _public_plan(plan))
    print(
        f"  必須漢字 {len(plan['required'])} 欠落 {len(plan['missing'])} "
        f"差分候補 {len(plan['differential'])}",
        flush=True,
    )
    faces = []
    web_faces = []
    for spec in selected:
        face = build_face(recipe, plan, spec, out)
        web_faces.append(face.pop("web_face"))
        faces.append(face)
    web = finalize_web(out, str(recipe["names"]["family_en"]), web_faces)
    report = {
        "recipe_status": recipe["status"],
        "hiragana_advance_em": recipe["metrics"].get("hiragana_advance_em"),
        "katakana_advance_em": recipe["metrics"].get("katakana_advance_em"),
        "fullwidth_alnum_advance_em": recipe["metrics"].get("fullwidth_alnum_advance_em"),
        "parenthesis_advance_em": recipe["metrics"].get("parenthesis_advance_em"),
        "kana_latin": recipe["sources"]["kana"],
        "marks": recipe["sources"]["marks"],
        "weights_available": [item["class"] for item in known],
        "weights_absent": [200, 800],
        "missing_required_kanji": plan["missing"],
        "faces": faces,
        "web_css_sha256": web["css_sha256"],
        "web_index_sha256": web["index_sha256"],
        "unapproved": unapproved_notes(recipe),
    }
    _write_json(out / "build.json", report)
    return report


def build_face(recipe: dict, plan: dict, spec: dict, out_dir: Path) -> dict:
    weight = int(spec["class"])
    style = str(spec["style"])
    print(f"build {style} {weight}", flush=True)
    stem = kanji_stem(recipe, spec)
    base = TTFont(_source(recipe, "kanji", file=stem))
    otf_to_ttf(base, float(recipe["curves"]["max_error"]))
    donor = _open_weighted(recipe, "kana", weight)
    marks = donor if "marks" not in recipe["sources"] else _open_weighted(recipe, "marks", weight)
    symbols = [
        _instance(SOURCES / item["path"], weight, item.get("wdth"))
        for item in recipe["sources"]["symbol"]
    ]
    cjk = TTFont(_source(recipe, "extra_han", file=stem))
    replaced, exceptions = _bake_palt(base, donor, recipe)
    exceptions.extend(_tighten_fullwidth_digits(base, recipe))
    _set_ideographic_space(base, recipe)
    digit_info = {"mode": "base"}
    added, excluded = _add_codepoints(
        base,
        plan["add_list"],
        int(plan["mandatory_count"]),
        int(recipe["limits"]["hard"]),
        float(recipe["curves"]["max_error"]),
        cjk,
        symbols,
    )
    _import_regional_locl(base, cjk, recipe)
    _add_missing_symbols(base, symbols, recipe)
    _import_mkmk_marks(base, marks, float(recipe["curves"]["max_error"]))
    mkmk = copy_mapped_feature(marks, base, "mkmk", "GPOS")
    _classify_enclosing_marks(base)
    print(f"  mkmk lookup {mkmk}", flush=True)
    _rebuild_kern_palt(base, donor, replaced)
    dropped = []
    for table_name in ("GSUB", "GPOS"):
        if table_name in base:
            dropped.extend(drop_features(base[table_name].table, set(recipe["policy"]["drop_features"])))
    normalize_layout(base)
    info = dict(recipe["names"])
    info["copyright"] = _copyright_for(recipe)
    info["manufacturer"] = _manufacturer(recipe)
    set_family_names(base, info, style, bool(spec["ribbi"]))
    apply_style_bits(base, weight, style, info)
    metrics = fit_vertical_metrics(base)
    _stamp(base)
    ttf_path = out_dir / f"RitsuSansUIJP-{style}.ttf"
    base.recalcTimestamp = False
    with NamedTemporaryFile(dir=out_dir, delete_on_close=False) as temporary:
        base.save(temporary, reorderTables=True)
        temporary.flush()
        # 再読込できるものだけ出力先へ移す。
        with TTFont(temporary.name):
            pass
        Path(temporary.name).replace(ttf_path)
    web_face = publish_style_web(ttf_path, out_dir)
    cmap = _cmap(TTFont(ttf_path))
    return {
        "weight": weight,
        "style": style,
        "ttf": str(ttf_path),
        "sha256": _sha256(ttf_path),
        "web_slices": public_slices(web_face),
        "web_face": web_face,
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
        "slashed_zero_master": "none",
        "kana_master": _master_name(recipe, weight, "kana") if "{master}" in recipe["sources"].get("kana", "") else "variable",
        "mkmk_lookups": mkmk,
    }


def make_plan(recipe: dict | None = None) -> dict:
    recipe = recipe or load_recipe()
    coverage = recipe["coverage"]
    han = han_set(SOURCES / coverage["proplist"], coverage)
    k = official_kanji(SOURCES / coverage["unihan"], coverage)
    japanese = japanese_source_codes(SOURCES / coverage["unihan"])
    known = weight_specs(recipe)
    regular_spec = next(item for item in known if item["class"] == 400)
    regular_stem = kanji_stem(recipe, regular_spec)
    regular = TTFont(_source(recipe, "kanji", file=regular_stem), lazy=True)
    cjk = TTFont(_source(recipe, "extra_han", file=regular_stem), lazy=True)
    j = set(_cmap(regular))
    c = set(_cmap(cjk))
    present = {int(item) for item in recipe["weights"]["present"]}
    for spec in known:
        if spec["class"] not in present:
            continue
        other = set(
            _cmap(TTFont(_source(recipe, "extra_han", file=kanji_stem(recipe, spec)), lazy=True))
        )
        c &= other
    required = required_kanji(j, han, k)
    missing = sorted(required - (j | c))
    diff = differential_han(c, han, required)
    corpus = _corpus_codes(recipe)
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


def _candidate_note(recipe: dict) -> str:
    if recipe.get("status") == "candidate":
        return "この設定が製品仕様の対象。出力は未ヒント。実機確認は未了"
    return "この設定は製品候補ではない。出力は未ヒント"


def unapproved_notes(recipe: dict) -> list[str]:
    common = [
        "palt/halt/vpal/vhal は既定字送りとの二重詰めを避けるため外した",
        "200 と 800 は素材に実ウェイトが無いため生成しない",
        "Windows / Android / iOS の実機確認は未了",
    ]
    return [
        "仮名199字はヒカリ角ゴ J Condensed の輪郭に、その palt の位置と送りを一度だけ焼いた。0.85em への再調整はしていない",
        "横書きの cmap にある源ノ角ゴシックのグリフは、源ノ角ゴシックの palt を一度焼いた。仮名、ASCII、全角英数字、半角は焼いていない",
        "仮名同士のカーニングはヒカリ角ゴ。仮名が片側だけの組はヒカリ角ゴにあればそれ、無ければ捨てる。両側とも仮名でない組は源ノ角ゴシックのまま。余白は戻さない",
        "350 と 400 の仮名は Book、900 の仮名は ExtraBold。漢字は ExtraLight、Light、Normal、Regular、Medium、Bold、Heavy",
        _fullwidth_digit_note(recipe),
        "側辺が min_sidebearing_warn を下回っても送りは変えない。hwid、fwid、pwid は焼いた幅を戻さないよう外した",
        _repertoire_note(recipe),
        "mkmk は M PLUS U から写す。縦書き代替と縦送りは源ノ角ゴシック JP のまま。vpal は焼いていない",
        _candidate_note(recipe),
        *common,
    ]


def _import_mkmk_marks(font: TTFont, donor: TTFont, max_error: float) -> None:
    """mkmk が参照し、基底に無い結合記号を marks 素材から足す。"""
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
    scale = _em_scale(donor, int(font["head"].unitsPerEm))
    for code in sorted(needed):
        src_name = src_cmap[code]
        glyph = draw_glyph(donor, glyph_set, src_name, max_error, scale, 0, 0)
        dest = _unique(present, _glyph_name(code))
        advance = int(round(donor["hmtx"][src_name][0] * scale))
        _install(font, dest, glyph, advance, new=True)
        _set_cmap(font, code, dest)
        present.add(dest)


def _tighten_advance(
    glyph, src_adv: int, full_src: int, full_tgt: int, min_side: int, spill: bool = False
) -> tuple[int, int, int, str]:
    """輪郭は変えず余白を削る。戻り値は送り、左から削った量、右から削った量、理由。"""
    if src_adv <= 0 or full_src <= 0 or full_tgt >= full_src or glyph.numberOfContours <= 0:
        return src_adv, 0, 0, ""
    desired = int(round(src_adv * full_tgt / full_src))
    delta = src_adv - desired
    if delta <= 0:
        return src_adv, 0, 0, ""
    xmin, xmax = measure_width(glyph)
    room_l = xmin - min_side
    room_r = src_adv - xmax - min_side
    even = min(delta // 2, max(0, room_l), max(0, room_r))
    left = right = even
    if spill:
        rest = delta - left - right
        extra_l = min(rest, max(0, room_l - left))
        left += extra_l
        rest -= extra_l
        right += min(rest, max(0, room_r - right))
    if left <= 0 and right <= 0:
        return src_adv, 0, 0, "kept-sidebearing"
    if left:
        shift_glyph(glyph, -left, 0)
    advance = src_adv - left - right
    reason = "" if advance == desired else "partial-sidebearing"
    return advance, left, right, reason


def _fullwidth_digit_note(recipe: dict) -> str:
    em = float(recipe["metrics"]["fullwidth_digit_advance_em"])
    return (
        f"半角英数字は源ノ角ゴシック JP の比例のまま。全角数字は輪郭を保ったまま両側を同じだけ削って {em:.2f}em。"
        f"{_ideographic_space_note(recipe)}tnum、pnum、斜線付き 0 は合成していない"
    )


def _ideographic_space_note(recipe: dict) -> str:
    em = recipe["metrics"].get("ideographic_space_advance_em")
    if em is None:
        return "全角英字と和文空白は 1em。"
    return f"全角英字は 1em。全角空白は輪郭が無いので送りだけ {float(em):.2f}em。半角空白は変えていない。"


def _set_ideographic_space(font: TTFont, recipe: dict) -> None:
    """全角空白は中身が無いので、送りだけを変える。"""
    target = recipe["metrics"].get("ideographic_space_advance_em")
    if target is None:
        return
    name = _cmap(font).get(0x3000)
    if name is None:
        raise SystemExit("全角空白がありません")
    advance = int(round(float(target) * int(recipe["metrics"]["upm"])))
    _lsb = font["hmtx"][name][1]
    font["hmtx"][name] = (advance, _lsb)


def _tighten_fullwidth_digits(font: TTFont, recipe: dict) -> list[str]:
    """全角数字だけ、輪郭を保って両側の余白を同じだけ削る。全角英字は触らない。"""
    target = recipe["metrics"]["fullwidth_digit_advance_em"]
    upm = int(recipe["metrics"]["upm"])
    full_tgt = int(round(float(target) * upm))
    min_side = int(recipe["metrics"].get("min_sidebearing_warn", 0))
    cmap = _cmap(font)
    exceptions: list[str] = []
    for code in range(0xFF10, 0xFF1A):
        name = cmap.get(code)
        if name is None:
            continue
        glyph = font["glyf"][name]
        src_adv = int(font["hmtx"][name][0])
        advance, left, right, reason = _tighten_advance(glyph, src_adv, src_adv, full_tgt, min_side)
        if left or right:
            font["hmtx"][name] = (advance, int(getattr(glyph, "xMin", 0) or 0))
        if reason or advance != full_tgt:
            exceptions.append(f"U+{code:04X}:{reason or 'advance'}:{advance}")
    return exceptions


def _repertoire_note(_recipe: dict) -> str:
    return (
        "拡張漢字は源ノ角ゴシック 2.005 の日本語版。"
        "地域別 locl は同じ日本語版から写す。言語を指定しないときは日本語のまま。"
        "足りない記号は Noto Sans Symbols と Symbols 2 から、6.3万グリフまで足す。"
        "絵文字と、日本語版に無い漢字は未収録。tnum、pnum、斜線付き 0 は足さない"
    )


def resolve_locl_endpoints(
    src_name: str,
    dst_name: str,
    source_codes: dict[str, set[int]],
    base_cmap: dict[int, str],
    present: set[str],
) -> tuple[str, str, bool] | None:
    """出力グリフ名へ写す。戻り値は入力、行き先、行き先の輪郭をコピーするか。"""
    src = _locl_output_glyph(src_name, source_codes, base_cmap, present)
    if src is None:
        return None
    dst = _locl_output_glyph(dst_name, source_codes, base_cmap, present)
    if dst is None:
        return src, dst_name, True
    return src, dst, False


def _locl_output_glyph(
    name: str, source_codes: dict[str, set[int]], base_cmap: dict[int, str], present: set[str]
) -> str | None:
    """完全版のグリフを、符号位置か同名グリフで出力側へ対応させる。"""
    for code in sorted(source_codes.get(name, ())):
        found = base_cmap.get(code)
        if found:
            return found
    if name in present:
        return name
    return None


def _import_regional_locl(font: TTFont, source: TTFont, recipe: dict) -> None:
    """JAN 以外の locl と、その行き先グリフを日本語版から写す。"""
    if "GSUB" not in source:
        raise SystemExit("地域別 locl の素材に GSUB がありません")
    src_table = source["GSUB"].table
    present = set(font.getGlyphOrder())
    source_names = set(source.getGlyphOrder())
    jobs: list[tuple[str, str, list[int]]] = []
    lookup_ids: list[int] = []
    for script in src_table.ScriptList.ScriptRecord:
        records = [(lang.LangSysTag, lang.LangSys) for lang in script.Script.LangSysRecord]
        for lang_tag, langsys in records:
            if lang_tag.strip() == "JAN":
                continue
            ids = []
            for index in langsys.FeatureIndex:
                record = src_table.FeatureList.FeatureRecord[index]
                if record.FeatureTag == "locl":
                    ids.extend(record.Feature.LookupListIndex)
            ids = list(dict.fromkeys(ids))
            if ids:
                jobs.append((script.ScriptTag, lang_tag, ids))
                lookup_ids.extend(ids)
    source_codes: dict[str, set[int]] = {}
    for code, name in _cmap(source).items():
        source_codes.setdefault(name, set()).add(code)
    base_cmap = _cmap(font)
    mappings: dict[int, dict[str, str]] = {}
    needed: set[str] = set()
    for lookup_id in dict.fromkeys(lookup_ids):
        mapping: dict[str, str] = {}
        lookup = src_table.LookupList.Lookup[lookup_id]
        subtables = [item.ExtSubTable for item in lookup.SubTable] if lookup.LookupType == 7 else list(lookup.SubTable)
        for subtable in subtables:
            if subtable.LookupType != 1 or not hasattr(subtable, "mapping"):
                continue
            for src_name, dst_name in subtable.mapping.items():
                if dst_name not in source_names:
                    continue
                resolved = resolve_locl_endpoints(src_name, dst_name, source_codes, base_cmap, present)
                if resolved is None:
                    continue
                out_src, out_dst, copy = resolved
                mapping[out_src] = out_dst
                if copy:
                    needed.add(dst_name)
        mappings[lookup_id] = mapping
    hard = int(recipe["limits"]["hard"])
    if len(present) + len(needed) > hard:
        raise SystemExit(f"地域別 locl がグリフ上限を超えます: {len(present) + len(needed)}")
    glyph_set = source.getGlyphSet()
    max_error = float(recipe["curves"]["max_error"])
    new_names = []
    for name in sorted(needed):
        glyph = draw_glyph(source, glyph_set, name, max_error, 1.0, 0, 0)
        advance = int(source["hmtx"][name][0])
        _install(font, name, glyph, advance, new=True)
        if "vmtx" in font and "vmtx" in source and name in source["vmtx"].metrics:
            font["vmtx"][name] = source["vmtx"][name]
        present.add(name)
        new_names.append(name)
    classify_new_glyphs(font, new_names)
    # OpenType は機能配列の記述順ではなく LookupList の番号順に適用する。
    # 元の番号が小さい lookup を先に登録し、比例幅が全角より先に効く逆転を避ける。
    built = {}
    gsub = font["GSUB"].table
    for lookup_id in sorted(mappings):
        mapping = {src: dst for src, dst in mappings[lookup_id].items() if dst in present}
        if not mapping:
            continue
        built[lookup_id] = buildLookup([buildSingleSubstSubtable(mapping)], flags=0, table="GSUB")
        gsub.LookupList.Lookup.append(built[lookup_id])
        gsub.LookupList.LookupCount = len(gsub.LookupList.Lookup)
    copied = 0
    for script, lang, ids in jobs:
        lookups = [built[lookup_id] for lookup_id in ids if lookup_id in built]
        if lookups:
            copied += install_localized_feature(font, script, lang, "locl", lookups)
    print(f"  locl グリフ {len(new_names)} 言語機能 {copied}", flush=True)


def _symbol_codes(recipe: dict) -> set[int]:
    coverage = recipe["coverage"]
    prefix = str(coverage["symbol_prefix"])
    found: set[int] = set()
    path = SOURCES / coverage["unicode_data"]
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = line.split(";")
        if len(parts) > 2 and parts[2].startswith(prefix):
            found.add(int(parts[0], 16))
    if not recipe["features"]["emoji"]:
        found -= parse_property_ranges(SOURCES / coverage["emoji_data"], "Emoji")
    return found


def _add_missing_symbols(font: TTFont, symbol_fonts: list[TTFont], recipe: dict) -> None:
    """cmap に無い記号だけを足す。警告線で止める。"""
    codes = sorted(_symbol_codes(recipe) - set(_cmap(font)))
    limit = int(recipe["limits"]["warn"])
    added, excluded = _add_codepoints(
        font,
        codes,
        0,
        limit,
        float(recipe["curves"]["max_error"]),
        symbol_fonts[0] if symbol_fonts else font,
        symbol_fonts[1:] if symbol_fonts else [],
    )
    print(f"  記号 {added} 未収録 {len(excluded)}", flush=True)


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


def kanji_stem(recipe: dict, spec: dict) -> str:
    """漢字ファイル名。レシピの kanji_file が、スタイル名と同じ既定を置き換える。"""
    table = recipe.get("sources", {}).get("kanji_file") or {}
    if isinstance(table, dict):
        found = table.get(spec["class"], table.get(str(spec["class"])))
        if found:
            return str(found)
    return str(spec["file"])


def range_codes(ranges) -> set[int]:
    found: set[int] = set()
    for start, end in ranges:
        found.update(range(int(start), int(end) + 1))
    return found


def baked_advance(font: TTFont, code: int) -> int | None:
    """素材の送りに、そのグリフの palt の XAdvance を一度足した値。"""
    name = (font.getBestCmap() or {}).get(code)
    if name is None:
        return None
    _dx, dw = palt_adjustments(font).get(name, (0, 0))
    return int(font["hmtx"][name][0]) + int(dw)


def _bake_palt(font: TTFont, donor: TTFont, recipe: dict) -> tuple[set[int], list[str]]:
    """仮名はヒカリ角ゴの輪郭と palt、それ以外の対象はベースの palt を一度焼く。"""
    kana = range_codes(recipe["kana"]["ranges"])
    exclude = range_codes(recipe["palt"]["exclude"]["ranges"]) | kana
    base_cmap = _cmap(font)
    donor_cmap = _cmap(donor)
    missing = sorted(code for code in kana if code not in base_cmap or code not in donor_cmap)
    if missing:
        shown = " ".join(f"U+{code:04X}" for code in missing[:12])
        extra = "" if len(missing) <= 12 else f" ほか {len(missing) - 12}"
        raise SystemExit(f"仮名リストの字が素材にありません: {shown}{extra}")
    donor_palt = palt_adjustments(donor)
    base_palt = palt_adjustments(font)
    max_error = float(recipe["curves"]["max_error"])
    scale = _em_scale(donor, int(recipe["metrics"]["upm"]))
    warn_at = int(recipe["metrics"].get("min_sidebearing_warn", 0))
    donor_set = donor.getGlyphSet()
    replaced: set[int] = set()
    exceptions: list[str] = []
    for code in sorted(kana):
        src_name = donor_cmap[code]
        dx, dw = donor_palt.get(src_name, (0, 0))
        placed = int(round(dx * scale))
        glyph = draw_glyph(donor, donor_set, src_name, max_error, scale, placed, 0)
        advance = int(round(donor["hmtx"][src_name][0] * scale)) + int(round(dw * scale))
        dest = base_cmap[code]
        _install(font, dest, glyph, advance, new=False)
        replaced.add(code)
        note = _sidebearing_note(glyph, advance, warn_at, code)
        if note:
            exceptions.append(note)
    # 同じグリフを複数の符号が指す（・と U+2027 など）。符号ごとに足すと palt が二重になる。
    seen: set[str] = set()
    for code, name in sorted(base_cmap.items()):
        if code in exclude or name not in base_palt or name in seen:
            continue
        seen.add(name)
        dx, dw = base_palt[name]
        if dx == 0 and dw == 0:
            continue
        glyph = _shift_existing(font, name, dx)
        advance = int(font["hmtx"][name][0]) + int(dw)
        _install(font, name, glyph, advance, new=False)
        note = _sidebearing_note(glyph, advance, warn_at, code)
        if note:
            exceptions.append(note)
    print(f"  palt 仮名 {len(replaced)} 側辺警告 {len(exceptions)}", flush=True)
    return replaced, exceptions


def _shift_existing(font: TTFont, name: str, dx: int):
    glyph = font["glyf"][name]
    if dx:
        shift_glyph(glyph, dx, 0)
        if glyph.isComposite():
            glyph.recalcBounds(font["glyf"])
    return glyph


def _sidebearing_note(glyph, advance: int, warn_at: int, code: int) -> str:
    if warn_at <= 0 or glyph.numberOfContours == 0:
        return ""
    left = int(getattr(glyph, "xMin", 0) or 0)
    right = int(advance - int(getattr(glyph, "xMax", 0) or 0))
    if left < warn_at or right < warn_at:
        return f"U+{code:04X}:sidebearing {left},{right}"
    return ""


def _rebuild_kern_palt(font, donor, kana: set[int]) -> None:
    """仮名が絡む組だけヒカリ角ゴ。それ以外はグリフ名のまま源ノ角ゴシックを残す。"""
    for item, label in ((font, "ベース"), (donor, "仮名")):
        bad = second_class_zero_adjustments(item)
        if bad:
            raise SystemExit(f"{label}の第2グリフ側 Class 0 に調整があります: {bad[0]}")
    base_pairs = extract_kern_pairs(font)
    donor_pairs = extract_kern_pairs(donor)
    codes = _cmap_codes(font)
    kept = keep_named_pairs(base_pairs, font, kana)
    donor_mapped = map_pairs_by_unicode(donor_pairs, donor, font, codes)
    codes_of = glyph_unicodes(font)
    imported = {
        pair: value
        for pair, value in donor_mapped.items()
        if codes_of.get(pair[0], set()) & kana or codes_of.get(pair[1], set()) & kana
    }
    kept.update(imported)
    drop_features(font["GPOS"].table, {"kern"})
    add_kern_pairs(font, kept)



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
        font["vmtx"][name] = (vert_adv, int(tsb - (new_ymax - old_ymax)))



def _master_name(recipe: dict, weight: int, key: str | None = None) -> str:
    table = recipe["sources"].get(f"{key}_master") if key else None
    if isinstance(table, dict):
        found = table.get(weight, table.get(str(weight)))
        if found:
            return str(found)
    return "Bold" if weight >= int(recipe["policy"]["zero_bold_from"]) else "Regular"


def _open_weighted(recipe: dict, key: str, weight: int) -> TTFont:
    path = _source(recipe, key, master=_master_name(recipe, weight, key))
    return _instance(path, weight)


def _em_scale(font: TTFont, upm: int) -> float:
    return upm / int(font["head"].unitsPerEm)


def _instance(path: Path, weight: int, width: int | None = None) -> TTFont:
    font = TTFont(path)
    if "fvar" not in font:
        if width is not None:
            raise SystemExit(f"{path.name} に wdth 軸がありません")
        return font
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


def _stamp(font) -> None:
    font["head"].created = FONT_TIMESTAMP
    font["head"].modified = FONT_TIMESTAMP
    font["head"].checkSumAdjustment = 0
    if "post" in font:
        font["post"].isFixedPitch = 0
    if "DSIG" in font:
        del font["DSIG"]


def _classify_enclosing_marks(font: TTFont) -> None:
    names = [name for code, name in _cmap(font).items() if unicodedata.category(chr(code)) == "Me"]
    classify_new_glyphs(font, names, glyph_class=3)


def _copyright_for(_recipe: dict) -> str:
    return " ".join(
        [
            "Copyright 2014-2025 Adobe (http://www.adobe.com/).",
            "Copyright 2021 Project Welai (https://github.com/welai/glow-sans).",
            "Copyright 2021 The M+ FONTS Project Authors (https://github.com/coz-m/MPLUS_FONTS).",
            "Copyright 2025 The M+ FONTS Project Authors (https://github.com/coz-m/MPLUS_FONTS).",
            "Copyright 2022 The Noto Project Authors (https://github.com/notofonts/latin-greek-cyrillic).",
            "Copyright 2022 The Noto Project Authors (https://github.com/notofonts/canadian-aboriginal).",
            "Copyright 2022 The Noto Project Authors (https://github.com/notofonts/thai).",
            "Copyright 2022 The Noto Project Authors (https://github.com/notofonts/symbols).",
        ]
    )


def _manufacturer(_recipe: dict) -> str:
    return "Adobe; Project Welai; The M+ FONTS Project; The Noto Project"


def license_header(recipe: dict) -> str:
    glow_notice = _locked_license("licenses/glow-sans-v0.93-OFL.txt").splitlines()[0]
    return "\n".join([_copyright_for(recipe), glow_notice, "", _license_notice(recipe), ""])


def license_body(_recipe: dict) -> str:
    """採用した主素材のライセンス原文。"""
    return _locked_license("licenses/source-han-sans-LICENSE.txt")


def _locked_license(rel: str) -> str:
    path = SOURCES / rel
    digest = next(item["sha256"] for item in load_lock()["file"] if item["path"] == rel)
    _require_sha256(path, digest)
    return path.read_text(encoding="utf-8")


def _license_notice(_recipe: dict) -> str:
    return "\n".join(
        [
            "This modified font mixes Source Han Sans JP, Source Han Sans,",
            "kana from Glow Sans J Condensed with its proportional alternates baked in,",
            "Japanese punctuation from Source Han Sans JP with proportional alternates baked in,",
            "mark positioning from M PLUS U, and supplementary symbols from Noto Sans,",
            "including U+141B from Noto Sans Canadian Aboriginal and U+0E07 from Noto Sans Thai.",
            "Additional symbols come from Noto Sans Symbols and Noto Sans Symbols 2.",
            "Regional alternate glyphs come from Source Han Sans.",
        ]
    )


def _corpus_codes(recipe: dict) -> set[int]:
    text = (ROOT / recipe["coverage"]["corpus"]).read_text(encoding="utf-8")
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
    with NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete_on_close=False) as temporary:
        json.dump(payload, temporary, ensure_ascii=False, indent=2)
        temporary.write("\n")
        temporary.flush()
        Path(temporary.name).replace(path)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    digest.update(path.read_bytes())
    return digest.hexdigest()
