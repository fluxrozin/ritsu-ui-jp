import pytest
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont

from ritsu_ui_jp.build import _expect_policy, _tighten_advance, kanji_stem, palt_adjustments, range_codes
from ritsu_ui_jp.config import load_recipe
from ritsu_ui_jp.sets import differential_han, required_kanji
from ritsu_ui_jp.validate import ratio_from_bitmap


def _box(xmin: int, xmax: int):
    pen = TTGlyphPen(None)
    pen.moveTo((xmin, 0))
    pen.lineTo((xmax, 0))
    pen.lineTo((xmax, 100))
    pen.lineTo((xmin, 100))
    pen.closePath()
    return pen.glyph()


def test_tighten_advance_removes_equal_sidebearings():
    glyph = _box(101, 814)
    advance, left, right, reason = _tighten_advance(glyph, 900, 900, 850, 10)
    assert (advance, left, right, reason) == (850, 25, 25, "")
    assert glyph.xMin == 76
    assert glyph.xMax == 789


def test_tighten_advance_keeps_a_glyph_without_room():
    glyph = _box(10, 880)
    advance, left, right, reason = _tighten_advance(glyph, 900, 900, 850, 10)
    assert (advance, left, right, reason) == (900, 0, 0, "kept-sidebearing")
    assert min(point[0] for point in glyph.coordinates) == 10


def test_tighten_advance_spills_into_the_wide_side():
    glyph = _box(595, 854)
    advance, left, right, reason = _tighten_advance(glyph, 900, 900, 750, 10, spill=True)
    assert (advance, left, right, reason) == (750, 114, 36, "")
    assert glyph.xMin == 481
    assert glyph.xMax == 740


def test_required_and_differential_sets():
    han = {2, 3, 5}
    assert required_kanji({1, 2}, han, {4}) == {2, 4}
    assert differential_han({2, 3, 5, 9}, han, {2, 4}) == {3, 5}


def test_recipe_ranges_stems_and_policy():
    recipe = load_recipe()
    _expect_policy(recipe)
    assert "id" not in recipe
    assert recipe["status"] == "candidate"
    kana = range_codes(recipe["kana"]["ranges"])
    assert len(kana) == 199
    assert 0x3042 in kana and 0x30FC in kana and 0x31FF in kana
    assert 0x3099 not in kana and 0xFF66 not in kana
    exclude = range_codes(recipe["palt"]["exclude"]["ranges"])
    assert 0xFF10 in exclude and 0x0020 in exclude and 0xFF61 in exclude
    assert 0xFF21 in exclude
    assert 0x3001 not in exclude and 0x3042 not in exclude
    assert kanji_stem(recipe, {"class": 100, "file": "Thin"}) == "ExtraLight"
    assert kanji_stem(recipe, {"class": 350, "file": "DemiLight"}) == "Normal"
    assert kanji_stem(recipe, {"class": 900, "file": "Black"}) == "Heavy"
    assert kanji_stem({"sources": {}}, {"class": 400, "file": "Regular"}) == "Regular"
    assert recipe["policy"]["fullwidth_digits"] == "trim"
    assert recipe["policy"]["regional_locl"] == "full-japanese"
    assert recipe["policy"]["symbols"] == "missing-category"
    assert float(recipe["metrics"]["fullwidth_digit_advance_em"]) == 0.85
    assert float(recipe["metrics"]["ideographic_space_advance_em"]) == 0.85
    assert "tnum" not in recipe["policy"]["drop_features"]


def test_required_features_follow_the_candidate():
    recipe = load_recipe()
    assert recipe["features"]["required"] == ["kern", "ccmp", "mark", "locl", "mkmk"]
    assert recipe["features"]["omit"] == ["tnum", "pnum", "zero"]
    assert recipe["features"]["emoji"] is False
    assert recipe["features"]["hints"] is False
    assert recipe["names"]["vendor_id"] == "RITU"
    assert recipe["weights"]["style"]["400"] == "Regular"
    assert recipe["weights"]["ribbi"]["700"] is True


def test_palt_values_for_book_and_regular():
    shs = TTFont("sources/upstream/source-han/jp/SourceHanSansJP-Regular.otf")
    glow = TTFont("sources/upstream/glow/j-condensed/GlowSansJ-Condensed-Book.otf")
    try:
        shs_palt = palt_adjustments(shs)
        glow_palt = palt_adjustments(glow)
        comma = shs.getBestCmap()[0x3001]
        assert shs["hmtx"][comma][0] + shs_palt[comma][1] == 500
        digit = shs.getBestCmap()[0xFF10]
        assert shs["hmtx"][digit][0] + shs_palt[digit][1] == 760
        assert shs.getBestCmap()[0x3000] not in shs_palt
        kana = glow.getBestCmap()[0x3042]
        assert glow_palt[kana] == (-12, -26)
        assert glow["hmtx"][kana][0] + glow_palt[kana][1] == 874
    finally:
        shs.close()
        glow.close()


def test_shared_palt_glyph_is_baked_once():
    from ritsu_ui_jp.build import _bake_palt, _rebuild_kern_palt, range_codes
    from ritsu_ui_jp.convert import otf_to_ttf
    from ritsu_ui_jp.layout import drop_features, extract_kern_pairs

    recipe = load_recipe()
    base = TTFont("sources/upstream/source-han/jp/SourceHanSansJP-Regular.otf")
    donor = TTFont("sources/upstream/glow/j-condensed/GlowSansJ-Condensed-Book.otf")
    try:
        otf_to_ttf(base, 1.0)
        _bake_palt(base, donor, recipe)
        cmap = base.getBestCmap()
        assert base["hmtx"][cmap[0x3042]][0] == 874
        assert base["hmtx"][cmap[0x304F]][0] == 619
        assert base["hmtx"][cmap[0x3001]][0] == 500
        assert base["hmtx"][cmap[0x30FB]][0] == 500
        assert base["hmtx"][cmap[0x2027]][0] == 500
        assert base["hmtx"][cmap[0xFF10]][0] == 1000
        assert base["hmtx"][cmap[0x3000]][0] == 1000
        assert base["hmtx"][cmap[0x6F22]][0] == 1000
        kana = range_codes(recipe["kana"]["ranges"])
        _rebuild_kern_palt(base, donor, kana)
        for table_name in ("GSUB", "GPOS"):
            drop_features(base[table_name].table, set(recipe["policy"]["drop_features"]))
        tags = {
            record.FeatureTag
            for table_name in ("GSUB", "GPOS")
            for record in base[table_name].table.FeatureList.FeatureRecord
        }
        assert "kern" in tags
        assert not ({"palt", "halt", "vpal", "vhal", "hwid", "fwid", "pwid"} & tags)
        name = cmap[0x3042]
        assert any(name in pair for pair in extract_kern_pairs(base))
    finally:
        base.close()
        donor.close()


def test_diagonal_ratio_sees_a_stroke():
    width = rows = pitch = 20
    blank = bytearray(width * rows)
    slash = bytearray(blank)
    for y in range(rows):
        slash[y * pitch + y] = 255
    assert ratio_from_bitmap(blank, width, rows, pitch) == 0
    assert ratio_from_bitmap(slash, width, rows, pitch) > 0.5


def test_slash_class_zero_kerning_is_kept():
    from ritsu_ui_jp.layout import extract_kern_pairs

    font = TTFont("sources/upstream/source-han/jp/SourceHanSansJP-Regular.otf")
    try:
        cmap = font.getBestCmap()
        pairs = extract_kern_pairs(font)
        assert pairs[(cmap[ord("/")], cmap[ord("A")])] == -45
    finally:
        font.close()


def test_added_kanji_locl_follows_unicode():
    from ritsu_ui_jp.build import resolve_locl_endpoints

    jp = TTFont("sources/upstream/source-han/jp/SourceHanSansJP-Regular.otf", lazy=True)
    full = TTFont("sources/upstream/source-han/j/SourceHanSans-Regular.otf", lazy=True)
    try:
        base = dict(jp.getBestCmap())
        present = set(jp.getGlyphOrder())
        source_cmap = full.getBestCmap()
        codes: dict[str, set[int]] = {}
        for code, name in source_cmap.items():
            codes.setdefault(name, set()).add(code)
        assert 0x553E not in base
        base[0x553E] = "uni553E"
        present.add("uni553E")
        src_name = source_cmap[0x553E]
        matched = []
        for src, dst in _locl_pairs(full):
            if 0x553E not in codes.get(src, set()):
                continue
            resolved = resolve_locl_endpoints(src, dst, codes, base, present)
            assert resolved is not None
            assert resolved[0] == "uni553E"
            matched.append(resolved)
        assert any(item[2] for item in matched)
        assert any(not item[2] for item in matched)
        jp_names = set(jp.getGlyphOrder())
        assert all(item[1] not in jp_names for item in matched if item[2])
        assert all(item[1] in jp_names for item in matched if not item[2])
        direct = resolve_locl_endpoints(
            source_cmap[0x76F4],
            source_cmap[0x76F4],
            codes,
            jp.getBestCmap(),
            set(jp.getGlyphOrder()),
        )
        assert direct is not None
        assert direct[0] == jp.getBestCmap()[0x76F4]
        assert src_name not in set(jp.getGlyphOrder())
    finally:
        jp.close()
        full.close()


def _locl_pairs(font):
    table = font["GSUB"].table
    seen = set()
    for script in table.ScriptList.ScriptRecord:
        for lang in script.Script.LangSysRecord:
            if lang.LangSysTag.strip() == "JAN":
                continue
            for index in lang.LangSys.FeatureIndex:
                record = table.FeatureList.FeatureRecord[index]
                if record.FeatureTag != "locl":
                    continue
                for lookup_id in record.Feature.LookupListIndex:
                    lookup = table.LookupList.Lookup[lookup_id]
                    subtables = [item.ExtSubTable for item in lookup.SubTable] if lookup.LookupType == 7 else list(lookup.SubTable)
                    for subtable in subtables:
                        mapping = getattr(subtable, "mapping", None)
                        if not mapping:
                            continue
                        for pair in mapping.items():
                            if pair not in seen:
                                seen.add(pair)
                                yield pair


def test_layout_records_are_sorted_after_append():
    from fontTools.otlLib.builder import buildLookup, buildSingleSubstSubtable

    from ritsu_ui_jp.layout import install_localized_feature, normalize_layout

    font = TTFont("sources/upstream/source-han/jp/SourceHanSansJP-Regular.otf")
    try:
        lookup = buildLookup([buildSingleSubstSubtable({"a": "b"})], flags=0, table="GSUB")
        install_localized_feature(font, "hang", "ZHS ", "locl", [lookup])
        normalize_layout(font)
        gsub = font["GSUB"].table
        scripts = [record.ScriptTag for record in gsub.ScriptList.ScriptRecord]
        features = [record.FeatureTag for record in gsub.FeatureList.FeatureRecord]
        assert list(scripts) == sorted(scripts)
        assert list(features) == sorted(features)
        assert scripts.index("hang") < scripts.index("hani")
        hang = next(record.Script for record in gsub.ScriptList.ScriptRecord if record.ScriptTag == "hang")
        tags = [gsub.FeatureList.FeatureRecord[index].FeatureTag for index in hang.LangSysRecord[0].LangSys.FeatureIndex]
        assert "locl" in tags
        assert "ccmp" in tags
        assert "vert" in tags
        assert "ljmo" not in tags
    finally:
        font.close()


def test_style_bits_follow_regular_and_bold_only():
    from ritsu_ui_jp.layout import apply_style_bits

    font = TTFont("sources/upstream/source-han/jp/SourceHanSansJP-Regular.otf")
    try:
        info = {"fs_type": 0, "vendor_id": "RITU", "use_typo_metrics": False, "revision": 0.1}
        apply_style_bits(font, 100, "Thin", info)
        assert not font["OS/2"].fsSelection & (1 << 5)
        apply_style_bits(font, 400, "Regular", info)
        assert font["OS/2"].fsSelection & (1 << 6)
        assert not font["OS/2"].fsSelection & (1 << 5)
        apply_style_bits(font, 700, "Bold", info)
        assert font["OS/2"].fsSelection & (1 << 5)
        assert not font["OS/2"].fsSelection & (1 << 6)
    finally:
        font.close()


def test_replaced_glyph_keeps_vertical_origin():
    from copy import deepcopy

    from ritsu_ui_jp.build import _install
    from ritsu_ui_jp.convert import shift_glyph

    font = TTFont("sources/upstream/noto/sans/NotoSansSymbols2-Regular.ttf")
    try:
        name = next(item for item in font.getGlyphOrder() if font["glyf"][item].numberOfContours > 0)
        old = font["glyf"][name]
        old_ymax = int(old.yMax)
        old_tsb = int(font["vmtx"][name][1])
        moved = deepcopy(old)
        shift_glyph(moved, 0, 15)
        _install(font, name, moved, font["hmtx"][name][0], new=False)
        assert font["vmtx"][name][1] == old_tsb - (int(moved.yMax) - old_ymax)
        assert font["vmtx"][name][1] + int(moved.yMax) == old_tsb + old_ymax
    finally:
        font.close()


def test_weight_check_requires_every_public_face(tmp_path):
    from ritsu_ui_jp.validate import _weight_check

    recipe = load_recipe()
    regular = tmp_path / "RitsuSansUIJP-Regular.ttf"
    regular.write_bytes(b"")
    check = _weight_check([regular], recipe)
    assert check["status"] == "FAIL"
    assert "Thin" in check["detail"]


def test_validate_command_exits_nonzero_on_failure(monkeypatch):
    from ritsu_ui_jp.__main__ import main

    monkeypatch.setattr(
        "ritsu_ui_jp.__main__.validate",
        lambda *args, **kwargs: {"counts": {"FAIL": 1}, "failed": [{"name": "weights", "detail": "missing Thin"}]},
    )
    with pytest.raises(SystemExit) as caught:
        main(["validate"])
    assert caught.value.code == 1


def test_candidate_license_names_source_han_and_symbols():
    from ritsu_ui_jp.build import _copyright_for, license_body, license_header
    from ritsu_ui_jp.config import SOURCES, load_lock

    recipe = load_recipe()
    text = license_header(recipe) + license_body(recipe)
    assert "Name 'Source'" in license_body(recipe)
    assert "notofonts/symbols" in _copyright_for(recipe)
    for name in (
        "glow-sans-v0.93-OFL.txt",
        "mplusu-OFL.txt",
        "notosans-OFL.txt",
        "notosanscanadianaboriginal-OFL.txt",
        "notosansthai-OFL.txt",
        "notosanssymbols-OFL.txt",
        "notosanssymbols2-OFL.txt",
    ):
        notice = (SOURCES / "licenses" / name).read_text(encoding="utf-8").splitlines()[0]
        assert notice in text
    glow = TTFont("sources/upstream/glow/j-condensed/GlowSansJ-Condensed-Book.otf")
    try:
        copyright = next(rec.toUnicode() for rec in glow["name"].names if rec.nameID == 0 and rec.platformID == 3)
    finally:
        glow.close()
    assert "2021" in copyright and "Project Welai" in copyright
    assert "2021 Project Welai" in text
    for item in load_lock()["file"]:
        if "NotoSansSymbols" in item["path"]:
            assert "raw/main/" not in item["url"]


def test_new_latn_language_does_not_keep_old_locl():
    from fontTools.otlLib.builder import buildLookup, buildSingleSubstSubtable

    from ritsu_ui_jp.layout import install_localized_feature

    font = TTFont("sources/upstream/source-han/jp/SourceHanSansJP-Regular.otf")
    try:
        lookup = buildLookup([buildSingleSubstSubtable({"a": "b"})], flags=0, table="GSUB")
        install_localized_feature(font, "latn", "ZHS ", "locl", [lookup])
        table = font["GSUB"].table
        latn = next(record.Script for record in table.ScriptList.ScriptRecord if record.ScriptTag == "latn")

        def tags(langsys):
            return [table.FeatureList.FeatureRecord[index].FeatureTag for index in langsys.FeatureIndex]

        old_locl = [
            index
            for index, tag in zip(latn.DefaultLangSys.FeatureIndex, tags(latn.DefaultLangSys), strict=True)
            if tag == "locl"
        ]
        zhs = next(lang.LangSys for lang in latn.LangSysRecord if lang.LangSysTag == "ZHS ")
        assert old_locl
        assert not set(old_locl) & set(zhs.FeatureIndex)
        assert tags(zhs).count("locl") == 1
        assert "ccmp" in tags(zhs)
        assert "vert" in tags(zhs)
    finally:
        font.close()


def test_named_kern_keeps_unencoded_ellipsis_pair():
    from ritsu_ui_jp.build import range_codes
    from ritsu_ui_jp.layout import extract_kern_pairs, keep_named_pairs, map_pairs_by_unicode

    font = TTFont("sources/upstream/source-han/jp/SourceHanSansJP-Regular.otf")
    try:
        recipe = load_recipe()
        kana = range_codes(recipe["kana"]["ranges"])
        pairs = extract_kern_pairs(font)
        kept = keep_named_pairs(pairs, font, kana)
        encoded = set((font.getBestCmap() or {}).values())
        unencoded = [pair for pair in kept if pair[0] not in encoded or pair[1] not in encoded]
        assert unencoded
        assert {name for pair in unencoded for name in pair if name not in encoded} == {"cid63176"}
        mapped = map_pairs_by_unicode(pairs, font, font, set(font.getBestCmap() or {}) - kana)
        assert all("cid63176" not in pair for pair in mapped)
        assert all(pair in kept for pair in mapped)
    finally:
        font.close()


def test_second_class_zero_is_empty_for_adopted_sources():
    from pathlib import Path

    from ritsu_ui_jp.layout import second_class_zero_adjustments

    paths = sorted(Path("sources/upstream/source-han/jp").glob("*.otf"))
    paths += sorted(Path("sources/upstream/glow/j-condensed").glob("*.otf"))
    assert len(paths) == 14
    for path in paths:
        font = TTFont(path, lazy=True)
        try:
            assert second_class_zero_adjustments(font) == []
        finally:
            font.close()


def test_explicit_kern_pair_beats_later_class():
    from fontTools.otlLib.builder import (
        buildLookup,
        buildPairPosClassesSubtable,
        buildPairPosGlyphsSubtable,
        buildValue,
    )
    from fontTools.ttLib import newTable
    from fontTools.ttLib.tables import otTables

    from ritsu_ui_jp.layout import extract_kern_pairs

    def kern_font(subtables):
        font = TTFont()
        font.setGlyphOrder([".notdef", "A", "B"])
        lookup = buildLookup(subtables, flags=0, table="GPOS")
        feature = otTables.Feature()
        feature.LookupListIndex = [0]
        feature.LookupCount = 1
        feature.FeatureParams = None
        record = otTables.FeatureRecord()
        record.FeatureTag = "kern"
        record.Feature = feature
        gpos = otTables.GPOS()
        gpos.Version = 0x00010000
        gpos.ScriptList = otTables.ScriptList()
        gpos.ScriptList.ScriptRecord = []
        gpos.ScriptList.ScriptCount = 0
        gpos.FeatureList = otTables.FeatureList()
        gpos.FeatureList.FeatureRecord = [record]
        gpos.FeatureList.FeatureCount = 1
        gpos.LookupList = otTables.LookupList()
        gpos.LookupList.Lookup = [lookup]
        gpos.LookupList.LookupCount = 1
        table = newTable("GPOS")
        table.table = gpos
        font["GPOS"] = table
        return font

    glyph_map = {".notdef": 0, "A": 1, "B": 2}
    explicit = buildPairPosGlyphsSubtable({("A", "B"): (buildValue({"XAdvance": 16}), buildValue({}))}, glyph_map)
    blocked = buildPairPosGlyphsSubtable({("A", "B"): (buildValue({"XAdvance": 0}), buildValue({}))}, glyph_map)
    klass = buildPairPosClassesSubtable({(("A",), ("B",)): (buildValue({"XAdvance": 29}), buildValue({}))}, glyph_map)
    assert extract_kern_pairs(kern_font([explicit, klass])) == {("A", "B"): 16}
    assert extract_kern_pairs(kern_font([blocked, klass])) == {}


def test_locl_registration_order_decides_quote_width():
    import io

    import uharfbuzz as hb
    from fontTools.fontBuilder import FontBuilder
    from fontTools.otlLib.builder import buildLookup, buildSingleSubstSubtable
    from fontTools.ttLib import newTable
    from fontTools.ttLib.tables import otTables

    from ritsu_ui_jp.build import _import_regional_locl
    from ritsu_ui_jp.layout import install_localized_feature

    def face():
        order = [".notdef", "quote", "full", "prop"]
        builder = FontBuilder(1000, isTTF=True)
        builder.setupGlyphOrder(order)
        builder.setupCharacterMap({0x201C: "quote", 0xE000: "full", 0xE001: "prop"})
        builder.setupGlyf({name: _box(0, 100) for name in order})
        builder.setupHorizontalMetrics(
            {".notdef": (1000, 0), "quote": (474, 0), "full": (1000, 0), "prop": (475, 0)}
        )
        builder.setupHorizontalHeader(ascent=880, descent=-120)
        builder.setupOS2()
        builder.setupPost()
        builder.setupNameTable({"familyName": "LoclOrder", "styleName": "Regular"})
        return builder.font

    def empty_gsub(font):
        table = otTables.GSUB()
        table.Version = 1.0
        table.ScriptList = otTables.ScriptList()
        table.ScriptList.ScriptRecord = []
        table.ScriptList.ScriptCount = 0
        table.FeatureList = otTables.FeatureList()
        table.FeatureList.FeatureRecord = []
        table.FeatureList.FeatureCount = 0
        table.LookupList = otTables.LookupList()
        table.LookupList.Lookup = []
        table.LookupList.LookupCount = 0
        wrapped = newTable("GSUB")
        wrapped.table = table
        font["GSUB"] = wrapped

    def subst(mapping):
        return buildLookup([buildSingleSubstSubtable(mapping)], flags=0, table="GSUB")

    def advance(font):
        buffer = io.BytesIO()
        font.save(buffer)
        face_data = hb.Face(buffer.getvalue())
        shaped = hb.Font(face_data)
        shaped.scale = (face_data.upem, face_data.upem)
        text = hb.Buffer()
        text.add_str("“")
        text.guess_segment_properties()
        text.language = "zh-Hans"
        text.script = "hani"
        hb.shape(shaped, text, {"locl": True})
        return text.glyph_positions[0].x_advance

    source = face()
    full = subst({"quote": "full"})
    prop = subst({"quote": "prop"})
    gsub = otTables.GSUB()
    gsub.Version = 1.0
    gsub.LookupList = otTables.LookupList()
    gsub.LookupList.Lookup = [full, prop]
    gsub.LookupList.LookupCount = 2
    gsub.FeatureList = otTables.FeatureList()
    gsub.FeatureList.FeatureRecord = []
    script = otTables.Script()
    script.DefaultLangSys = None
    script.LangSysRecord = []
    for lang_tag, lookup_ids in (("ZHH ", [1]), ("ZHS ", [0, 1])):
        record = otTables.FeatureRecord()
        record.FeatureTag = "locl"
        record.Feature = otTables.Feature()
        record.Feature.LookupListIndex = list(lookup_ids)
        record.Feature.LookupCount = len(lookup_ids)
        record.Feature.FeatureParams = None
        gsub.FeatureList.FeatureRecord.append(record)
        lang = otTables.LangSysRecord()
        lang.LangSysTag = lang_tag
        lang.LangSys = otTables.LangSys()
        lang.LangSys.LookupOrder = None
        lang.LangSys.ReqFeatureIndex = 65535
        lang.LangSys.FeatureIndex = [len(gsub.FeatureList.FeatureRecord) - 1]
        lang.LangSys.FeatureCount = 1
        script.LangSysRecord.append(lang)
    script.LangSysCount = len(script.LangSysRecord)
    script_record = otTables.ScriptRecord()
    script_record.ScriptTag = "hani"
    script_record.Script = script
    gsub.ScriptList = otTables.ScriptList()
    gsub.ScriptList.ScriptRecord = [script_record]
    gsub.ScriptList.ScriptCount = 1
    gsub.FeatureList.FeatureCount = len(gsub.FeatureList.FeatureRecord)
    wrapped = newTable("GSUB")
    wrapped.table = gsub
    source["GSUB"] = wrapped

    reversed_font = face()
    empty_gsub(reversed_font)
    install_localized_feature(
        reversed_font,
        "hani",
        "ZHS ",
        "locl",
        [subst({"quote": "prop"}), subst({"quote": "full"})],
    )
    assert advance(reversed_font) == 475

    ordered = face()
    empty_gsub(ordered)
    _import_regional_locl(ordered, source, {"limits": {"hard": 64}, "curves": {"max_error": 1}})
    assert advance(ordered) == 1000


def test_glow_member_matches_locked_zip():
    from ritsu_ui_jp.build import _verify_zip_member
    from ritsu_ui_jp.config import SOURCES, load_lock

    path = SOURCES / "upstream/glow/j-condensed/GlowSansJ-Condensed-Book.otf"
    lock = {item["path"]: item["sha256"] for item in load_lock()["file"]}
    assert _verify_zip_member(path, lock)


def test_ccmp_probe_requires_opentype_substitution():
    from pathlib import Path

    from ritsu_ui_jp.validate import _ccmp_check

    source = Path("sources/upstream/source-han/jp/SourceHanSansJP-Regular.otf")
    assert _ccmp_check(source, "Regular")["status"] == "PASS"


def test_enclosing_marks_have_gdef_mark_class_and_keep_their_advances():
    from ritsu_ui_jp.build import _classify_enclosing_marks

    with TTFont("sources/upstream/source-han/jp/SourceHanSansJP-Regular.otf") as font:
        cmap = font.getBestCmap()
        marks = [cmap[code] for code in (0x20DD, 0x20DE)]
        metrics = {name: font["hmtx"][name] for name in marks}
        _classify_enclosing_marks(font)
        classes = font["GDEF"].table.GlyphClassDef.classDefs
        assert [classes[name] for name in marks] == [3, 3]
        assert {name: font["hmtx"][name] for name in marks} == metrics
        assert classes.get(cmap[ord("A")], 0) != 3


def test_copyright_preserves_mplus_license_and_binary_notices():
    from ritsu_ui_jp.build import _copyright_for

    recipe = load_recipe()
    with TTFont("sources/" + recipe["sources"]["marks"]) as font:
        assert font["name"].getDebugName(0) in _copyright_for(recipe)
    with open("sources/licenses/mplusu-OFL.txt", encoding="utf-8") as source:
        assert source.readline().strip() in _copyright_for(recipe)


def test_font_stamp_uses_a_fixed_valid_opentype_date():
    from fontTools.misc.timeTools import timestampSinceEpoch

    from ritsu_ui_jp.build import _stamp

    with TTFont("sources/upstream/source-han/jp/SourceHanSansJP-Regular.otf") as font:
        _stamp(font)
        assert font["head"].created == font["head"].modified == timestampSinceEpoch(0)
