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
