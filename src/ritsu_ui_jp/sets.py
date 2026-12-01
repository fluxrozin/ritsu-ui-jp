"""UCD と素材 cmap から、出力とは独立に文字集合を作る。"""

from __future__ import annotations

import zipfile
from collections.abc import Iterable
from pathlib import Path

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


def han_set(prop_list: Path, coverage: dict) -> set[int]:
    unified = parse_property_ranges(prop_list, coverage["han_property"])
    compatibility: set[int] = set()
    for start, end in coverage["compatibility"]:
        compatibility.update(range(int(start), int(end) + 1))
    extras = {int(code) for code in coverage["han_extras"]}
    return unified | compatibility | extras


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


def official_kanji(unihan_zip: Path, coverage: dict) -> set[int]:
    """K = 常用・人名用・JIS 第1〜4水準。版はロックした Unihan。"""
    source_name = coverage["jis_source"]
    rows = _unihan_rows(unihan_zip, set(coverage["k_properties"]) | {source_name})
    k: set[int] = set()
    for name in coverage["k_properties"]:
        k |= set(rows[name])
    prefixes = tuple(coverage["jis_prefixes"])
    for code, source in rows[source_name].items():
        if source.startswith(prefixes):
            k.add(code)
    return k


def japanese_source_codes(unihan_zip: Path) -> set[int]:
    rows = _unihan_rows(unihan_zip, {"kIRG_JSource"})
    return set(rows["kIRG_JSource"])


def prioritized(codes: Iterable[int], japanese: set[int]) -> list[int]:
    """日本語ソースを先にし、符号位置順で安定化する。"""
    return sorted(codes, key=lambda code: (0 if code in japanese else 1, code))


_MIX_HAN_RANGES = (
    (0x3400, 0x4DBF),
    (0x4E00, 0x9FFF),
    (0xF900, 0xFAFF),
    (0x20000, 0x2A6DF),
    (0x2A700, 0x2B73F),
    (0x2B740, 0x2B81F),
    (0x2B820, 0x2CEAF),
    (0x2CEB0, 0x2EBEF),
    (0x2EBF0, 0x2EE5F),
    (0x30000, 0x3134F),
    (0x31350, 0x323AF),
)


def source_mix_role(code: int) -> str:
    """漢字・仮名・和文約物・英数字の振り分け。"""
    from ritsu_ui_jp.config import load_recipe

    extras = {int(item) for item in load_recipe()["coverage"]["han_extras"]}
    if code in extras or any(start <= code <= end for start, end in _MIX_HAN_RANGES):
        return "han"
    if (
        0x3041 <= code <= 0x3096
        or code in {0x3099, 0x309A}
        or 0x309D <= code <= 0x309F
        or 0x30A1 <= code <= 0x30FA
        or 0x30FD <= code <= 0x30FF
        or 0x31F0 <= code <= 0x31FF
        or 0xFF66 <= code <= 0xFF9F
    ):
        return "kana"
    if (
        0x20 <= code <= 0x7E
        or code == 0xA5
        or 0xFF10 <= code <= 0xFF19
        or 0xFF21 <= code <= 0xFF3A
        or 0xFF41 <= code <= 0xFF5A
    ):
        return "latin"
    if (
        0x3000 <= code <= 0x303F
        or code in {0x30A0, 0x30FB, 0x30FC}
        or 0xFF01 <= code <= 0xFF60
        or 0xFF61 <= code <= 0xFF65
    ):
        return "punct"
    return "other"


def source_mix_donor(code: int) -> bool:
    """仮名と和文約物だけを、幅を縮めた仮名素材から取る。"""
    return source_mix_role(code) in {"kana", "punct"}
