"""UCD と素材 cmap から、出力とは独立に文字集合を作る。"""

from __future__ import annotations

import zipfile
from collections.abc import Iterable
from pathlib import Path

# 漢字集合 H に含める、Unified_Ideograph 以外の符号位置。
HAN_EXTRAS = {0x3005, 0x3006, 0x3007, 0x303B, 0x303C}

# kIRG_JSource のうち JIS 第1〜4水準に対応する接頭辞。
# J0 = JIS X 0208（第1・第2水準）、J3/J3A/J4/J13/J13A/J14 = JIS X 0213。
# J1（JIS X 0212）と JMJ は水準の定義に入れない。
JIS_LEVEL_PREFIXES = ("J0-", "J3-", "J3A-", "J4-", "J13-", "J13A-", "J14-")


def required_kanji(j: Iterable[int], han: Iterable[int], k: Iterable[int]) -> set[int]:
    """必須漢字 B = (J ∩ H) ∪ K。"""
    j_set = set(j)
    h_set = set(han)
    return (j_set & h_set) | set(k)


def differential_han(c: Iterable[int], han: Iterable[int], required: Iterable[int]) -> set[int]:
    """任意差分 D = (C ∩ H) − B。"""
    return (set(c) & set(han)) - set(required)


def parse_property_ranges(path: Path, property_name: str) -> set[int]:
    found: set[int] = set()
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            body = line.split("#", 1)[0].strip()
            if not body or ";" not in body:
                continue
            range_text, prop = (part.strip() for part in body.split(";", 1))
            if prop != property_name:
                continue
            if ".." in range_text:
                start, end = range_text.split("..")
                found.update(range(int(start, 16), int(end, 16) + 1))
            else:
                found.add(int(range_text, 16))
    return found


def han_set(prop_list: Path) -> set[int]:
    # Unicode 18 では Unified_Ideograph は PropList.txt にある。
    unified = parse_property_ranges(prop_list, "Unified_Ideograph")
    compatibility = set(range(0xF900, 0xFB00)) | set(range(0x2F800, 0x2FA1E))
    return unified | compatibility | set(HAN_EXTRAS)


def _unihan_rows(unihan_zip: Path, properties: set[str]) -> dict[str, dict[int, str]]:
    found = {name: {} for name in properties}
    with zipfile.ZipFile(unihan_zip) as archive:
        for info in archive.infolist():
            if not info.filename.startswith("Unihan_") or not info.filename.endswith(".txt"):
                continue
            with archive.open(info) as handle:
                for raw in handle:
                    line = raw.decode("utf-8")
                    if not line or line.startswith("#"):
                        continue
                    parts = line.rstrip("\n").split("\t")
                    if len(parts) < 3 or parts[1] not in found:
                        continue
                    found[parts[1]][int(parts[0][2:], 16)] = parts[2]
    return found


def official_kanji(unihan_zip: Path) -> set[int]:
    """K = 常用・人名用・JIS 第1〜4水準。版はロックした Unihan。"""
    rows = _unihan_rows(
        unihan_zip,
        {"kJoyoKanji", "kJinmeiyoKanji", "kJis0", "kJIS0213", "kIRG_JSource"},
    )
    k = set(rows["kJoyoKanji"]) | set(rows["kJinmeiyoKanji"])
    k |= set(rows["kJis0"]) | set(rows["kJIS0213"])
    for code, source in rows["kIRG_JSource"].items():
        if source.startswith(JIS_LEVEL_PREFIXES):
            k.add(code)
    return k


def japanese_source_codes(unihan_zip: Path) -> set[int]:
    rows = _unihan_rows(unihan_zip, {"kIRG_JSource"})
    return set(rows["kIRG_JSource"])


def prioritized(codes: Iterable[int], japanese: set[int]) -> list[int]:
    """日本語ソースを先にし、符号位置順で安定化する。"""
    return sorted(codes, key=lambda code: (0 if code in japanese else 1, code))
