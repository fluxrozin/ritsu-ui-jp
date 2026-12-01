import tomllib

from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont

from ritsu_ui_jp.build import _expect_policy, _tighten_advance, kanji_stem, palt_adjustments, range_codes
from ritsu_ui_jp.config import CONFIG, load_preset, load_recipe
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


def test_preset4_policy_ranges_and_stems():
    with (CONFIG / "presets" / "4.toml").open("rb") as handle:
        recipe = tomllib.load(handle)
    recipe["id"] = "4"
    _expect_policy(recipe)
    kana = range_codes(recipe["kana"]["ranges"])
    assert len(kana) == 199
    assert 0x3042 in kana and 0x30FC in kana and 0x31FF in kana
    assert 0x3099 not in kana and 0xFF66 not in kana
    exclude = range_codes(recipe["palt"]["exclude"]["ranges"])
    assert 0xFF10 in exclude and 0x0020 in exclude and 0xFF61 in exclude
    assert 0x3001 not in exclude and 0x3042 not in exclude
    assert kanji_stem(recipe, {"class": 100, "file": "Thin"}) == "ExtraLight"
    assert kanji_stem(recipe, {"class": 350, "file": "DemiLight"}) == "Normal"
    assert kanji_stem(recipe, {"class": 900, "file": "Black"}) == "Heavy"
    assert kanji_stem({"sources": {}}, {"class": 400, "file": "Regular"}) == "Regular"


def test_preset5_trims_fullwidth_digits_only():
    with (CONFIG / "presets" / "5.toml").open("rb") as handle:
        recipe = tomllib.load(handle)
    recipe["id"] = "5"
    _expect_policy(recipe)
    assert recipe["policy"]["fullwidth_digits"] == "trim"
    assert float(recipe["metrics"]["fullwidth_digit_advance_em"]) == 0.85
    assert float(recipe["metrics"]["ideographic_space_advance_em"]) == 0.85
    exclude = range_codes(recipe["palt"]["exclude"]["ranges"])
    assert 0xFF10 in exclude and 0xFF21 in exclude


def test_required_features_follow_the_candidate():
    recipe = load_preset("6")
    assert recipe["features"]["required"] == ["kern", "ccmp", "mark", "locl", "mkmk"]
    assert recipe["features"]["omit"] == ["tnum", "pnum", "zero"]
    assert recipe["features"]["emoji"] is False
    assert recipe["features"]["hints"] is False
    assert recipe["names"]["vendor_id"] == "RITU"
    assert recipe["weights"]["style"]["400"] == "Regular"
    assert recipe["weights"]["ribbi"]["700"] is True


def test_preset6_keeps_preset5_metrics_and_adds_locl():
    with (CONFIG / "presets" / "6.toml").open("rb") as handle:
        recipe = tomllib.load(handle)
    recipe["id"] = "6"
    _expect_policy(recipe)
    assert recipe["policy"]["regional_locl"] == "full-japanese"
    assert recipe["policy"]["symbols"] == "missing-category"
    assert float(recipe["metrics"]["fullwidth_digit_advance_em"]) == 0.85
    assert float(recipe["metrics"]["ideographic_space_advance_em"]) == 0.85
    assert "tnum" not in recipe["policy"]["drop_features"]


def test_active_policy_still_matches():
    _expect_policy(load_recipe())
    for preset in ("1", "2", "3"):
        with (CONFIG / "presets" / f"{preset}.toml").open("rb") as handle:
            recipe = tomllib.load(handle)
        recipe["id"] = preset
        _expect_policy(recipe)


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

    with (CONFIG / "presets" / "4.toml").open("rb") as handle:
        recipe = tomllib.load(handle)
    recipe["id"] = "4"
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
