from ritsu_ui_jp.sets import differential_han, required_kanji
from ritsu_ui_jp.validate import ratio_from_bitmap


def test_required_and_differential_sets():
    han = {2, 3, 5}
    assert required_kanji({1, 2}, han, {4}) == {2, 4}
    assert differential_han({2, 3, 5, 9}, han, {2, 4}) == {3, 5}


def test_diagonal_ratio_sees_a_stroke():
    width = rows = pitch = 20
    blank = bytearray(width * rows)
    slash = bytearray(blank)
    for y in range(rows):
        slash[y * pitch + y] = 255
    assert ratio_from_bitmap(blank, width, rows, pitch) == 0
    assert ratio_from_bitmap(slash, width, rows, pitch) > 0.5
