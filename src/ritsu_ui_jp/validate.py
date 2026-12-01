"""生成フォントを、ビルド内部の割当表を使わずに読み直して検査する。"""

from __future__ import annotations

import json
from pathlib import Path

import freetype
import uharfbuzz as hb
from fontTools.ttLib import TTFont

from ritsu_ui_jp.build import _corpus_codes, _master_name, baked_advance, kanji_stem
from ritsu_ui_jp.config import BUILD, SOURCES, dist_dir, load_recipe, weight_specs
from ritsu_ui_jp.sets import differential_han, han_set, official_kanji, required_kanji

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
    paths = sorted(dist.glob("RitsuUIJP-*.ttf"))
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
        woff = path.with_suffix(".woff2")
        checks.append(_woff_check(path, woff, style))
    if len({tuple(sorted(item)) for item in cmaps}) == 1:
        checks.append(_check("cmap-equal", "PASS", f"{len(cmaps)} faces"))
    else:
        checks.append(_check("cmap-equal", "FAIL", "ウェイト間で cmap が違います"))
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
    if recipe["policy"].get("kana_fit") == "palt":
        mismatches, samples = _palt_advance_check(font, recipe, style)
        checks.append(_check(
            f"{style}-kana-advance",
            "PASS" if samples and not mismatches else "FAIL",
            " ".join(mismatches or samples),
        ))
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


def _palt_advance_check(font, recipe: dict, style: str) -> tuple[list[str], list[str]]:
    """焼いた送りが、そのウェイト自身の palt と一致するかを見る。"""
    spec = next(item for item in weight_specs(recipe) if item["style"] == style)
    stem = kanji_stem(recipe, spec)
    donor = TTFont(_source_path(recipe, "kana", style))
    base = TTFont(_source(recipe, "kanji", stem))
    try:
        out = font.getBestCmap() or {}
        samples = []
        mismatches = []
        pairs = [(ch, donor) for ch in "あいうくー"] + [(ch, base) for ch in "、。「"]
        for ch, src in pairs:
            code = ord(ch)
            want = baked_advance(src, code)
            name = out.get(code)
            actual = None if name is None else font["hmtx"][name][0]
            samples.append(f"{ch}:{actual}")
            if actual != want:
                mismatches.append(f"{ch}:{actual}!={want}")
        return mismatches, samples
    finally:
        donor.close()
        base.close()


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


def _woff_check(ttf: Path, woff: Path, style: str) -> dict:
    if not woff.exists():
        return _check(f"{style}-woff2", "FAIL", "missing")
    original = TTFont(ttf)
    decoded = TTFont(woff)
    same = (
        original.getBestCmap() == decoded.getBestCmap()
        and original["maxp"].numGlyphs == decoded["maxp"].numGlyphs
        and original["hmtx"].metrics == decoded["hmtx"].metrics
    )
    return _check(f"{style}-woff2", "PASS" if same else "FAIL", woff.name)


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
