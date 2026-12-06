from ritsu_ui_jp.web import PRIORITY_SLICES, assign_slices, load_priority_slices, parse_css, render_css, unicode_range


def test_priority_slices_keep_kana_and_ascii_at_the_end():
    groups = load_priority_slices()
    assert len(groups) == PRIORITY_SLICES
    assert ord("あ") in groups[119]
    assert ord("A") in groups[118]
    assert ord("あ") not in groups[118]


def test_extra_codepoints_are_packed_after_the_priority_table():
    groups = load_priority_slices()
    known = {code for group in groups for code in group}
    base = max(known) + 1
    extras = set(range(base, base + 224))
    assigned = dict(assign_slices(extras | {ord("あ"), ord("A")}))
    assert assigned[119] == [ord("あ")]
    assert assigned[118] == [ord("A")]
    assert len(assigned[120]) == 223
    assert assigned[121] == [base + 223]
    assert set(assigned) == {118, 119, 120, 121}


def test_unicode_range_collapses_runs():
    assert unicode_range([0x41, 0x42, 0x44]) == "U+41-42, U+44"


def test_css_roundtrip_keeps_the_range_and_swap():
    css = render_css(
        "Ritsu Sans UI JP",
        [
            {
                "weight": 400,
                "slices": [{"index": 119, "name": "RitsuSansUIJP-Regular.119.woff2", "unicodes": [0x41, 0x42, 0x3042]}],
            }
        ],
    )
    assert "font-display: swap;" in css
    rules = parse_css(css)
    assert rules == [
        {
            "weight": 400,
            "file": "RitsuSansUIJP-Regular.119.woff2",
            "unicodes": {0x41, 0x42, 0x3042},
        }
    ]


def test_web_validation_detects_lost_uvs_and_ccmp(tmp_path):
    from fontTools.feaLib.builder import addOpenTypeFeaturesFromString
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen
    from fontTools.ttLib.tables._c_m_a_p import CmapSubtable

    from ritsu_ui_jp.config import FONT_TIMESTAMP
    from ritsu_ui_jp.validate import _woff_check

    base, mark, selector = 0x304B, 0x309A, 0xE0100
    builder = FontBuilder(1000, isTTF=True)
    builder.font.recalcTimestamp = False
    builder.font["head"].created = builder.font["head"].modified = FONT_TIMESTAMP
    names = [".notdef", "kana", "mark", "ligature"]
    builder.setupGlyphOrder(names)
    builder.setupCharacterMap({base: "kana", mark: "mark"})
    builder.setupGlyf({name: TTGlyphPen(None).glyph() for name in names})
    builder.setupHorizontalMetrics({".notdef": (1000, 0), "kana": (1000, 0), "mark": (0, 0), "ligature": (900, 0)})
    builder.setupHorizontalHeader(ascent=900, descent=-100)
    addOpenTypeFeaturesFromString(
        builder.font, "languagesystem DFLT dflt; feature ccmp { sub kana mark by ligature; } ccmp;"
    )
    uvs = CmapSubtable.newSubtable(14)
    uvs.platformID, uvs.platEncID, uvs.language = 0, 5, 0
    uvs.cmap = {}
    uvs.uvsDict = {selector: [(base, "ligature")]}
    builder.font["cmap"].tables.append(uvs)

    ttf = tmp_path / "RitsuSansUIJP-Regular.ttf"
    web = tmp_path / "web"
    web.mkdir()
    [(index, _)] = assign_slices({base, mark})
    path = web / f"RitsuSansUIJP-Regular.{index}.woff2"

    def write_slice():
        builder.font.flavor = "woff2"
        builder.font.save(path)
        builder.font.flavor = None

    write_slice()
    assert _woff_check(ttf, builder.font, "Regular")["status"] == "PASS"
    uvs.uvsDict[selector] = [(base, "mark")]
    write_slice()
    uvs.uvsDict[selector] = [(base, "ligature")]
    result = _woff_check(ttf, builder.font, "Regular")
    assert result["status"] == "FAIL"
    assert "UVS target" in result["detail"]

    builder.font["cmap"].tables.remove(uvs)
    gsub = builder.font["GSUB"]
    del builder.font["GSUB"]
    write_slice()
    builder.font["cmap"].tables.append(uvs)
    builder.font["GSUB"] = gsub
    result = _woff_check(ttf, builder.font, "Regular")
    assert result["status"] == "FAIL"
    assert "UVS missing 1" in result["detail"]
    assert "ccmp" in result["detail"]
