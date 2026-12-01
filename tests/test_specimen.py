import unicodedata

from ritsu_ui_jp.specimen import LOCL_LANGS, VOICED, _locl_table, hhea_line_em, source_mix_role, specimen_html, win_line_em


def test_line_box_ratios():
    assert hhea_line_em(800, -200, 0, 1000) == 1
    assert win_line_em(800, 200, 1000) == 1


def test_source_mix_roles():
    assert source_mix_role(ord("永")) == "han"
    assert source_mix_role(ord("岁")) == "han"
    assert source_mix_role(0x20021) == "han"
    assert source_mix_role(ord("々")) == "han"
    assert source_mix_role(ord("あ")) == "kana"
    assert source_mix_role(ord("ア")) == "kana"
    assert source_mix_role(ord("が")) == "kana"
    assert source_mix_role(0xFF9F) == "kana"
    assert source_mix_role(ord("、")) == "punct"
    assert source_mix_role(ord("ー")) == "punct"
    assert source_mix_role(ord("・")) == "punct"
    assert source_mix_role(0xFF08) == "punct"
    assert source_mix_role(0x3000) == "punct"
    assert source_mix_role(ord("A")) == "latin"
    assert source_mix_role(ord("0")) == "latin"
    assert source_mix_role(ord("０")) == "latin"
    assert source_mix_role(ord("¥")) == "latin"
    assert source_mix_role(ord(" ")) == "latin"
    from ritsu_ui_jp.sets import source_mix_donor

    assert source_mix_donor(ord("あ"))
    assert source_mix_donor(ord("、"))
    assert not source_mix_donor(ord("A"))
    assert not source_mix_donor(ord("永"))
    assert not source_mix_donor(ord("０"))


def test_specimen_html_covers_visual_checks():
    page = specimen_html()
    for text in (
        "見本と監査",
        "監査",
        "HarfBuzz",
        "FreeType",
        "未実施",
        "OTS",
        "FontBakery",
        "行間",
        "hhea",
        "OS/2 Typo",
        "OS/2 Win",
        "line-height: normal",
        "line-height:normal",
        "識別",
        "字幅",
        "約物",
        "0.85",
        "おじさん",
        "😍",
        "くくくくくくくくくく",
        "閉じる前に保存しますか",
        "混植",
        "数字",
        "tnum",
        "縦書き",
        "顔文字",
        "candidate",
        "1 em",
        "kern",
        "locl",
        "ccmp",
        "mkmk",
        "fsSelection",
        "シツソン",
        "zh-Hans",
        "\u553e",
        "&#xFE0E;",
        "&#xFE0F;",
        unicodedata.normalize("NFD", VOICED),
    ):
        assert text in page, text


def test_locl_table_survives_short_shaping():
    names = {label: [] for _lang, label in LOCL_LANGS}
    names["指定なし"] = ["a"]
    page = _locl_table({"locl_names": names})
    assert "—" in page
    assert "IndexError" not in page
