"""OpenType の機能追加、カーニングの組み直し、名前。"""

from __future__ import annotations

from copy import deepcopy

from fontTools.otlLib.builder import buildLookup, buildPairPosGlyphs, buildSingleSubstSubtable, buildValue
from fontTools.ttLib.tables import otTables

IGNORE_MARKS = 0x0008
DROPPED_FEATURES = {"palt", "halt", "vpal", "vhal"}


def drop_features(table, tags: set[str]) -> list[str]:
    if table is None or not hasattr(table, "FeatureList"):
        return []
    records = list(table.FeatureList.FeatureRecord)
    remove = {index for index, record in enumerate(records) if record.FeatureTag in tags}
    if not remove:
        return []
    removed = sorted({records[index].FeatureTag for index in remove})
    mapping: dict[int, int] = {}
    kept = []
    for index, record in enumerate(records):
        if index in remove:
            continue
        mapping[index] = len(kept)
        kept.append(record)
    table.FeatureList.FeatureRecord = kept
    table.FeatureList.FeatureCount = len(kept)
    for script in table.ScriptList.ScriptRecord:
        _remap_langsys(script.Script.DefaultLangSys, mapping)
        for lang in script.Script.LangSysRecord:
            _remap_langsys(lang.LangSys, mapping)
    return removed


def add_single_subst(font, tag: str, mapping: dict[str, str]) -> None:
    gsub = font["GSUB"].table
    lookup = buildLookup([buildSingleSubstSubtable(mapping)], flags=0, table="GSUB")
    _append_feature(gsub, tag, lookup)


def add_kern_pairs(font, pairs: dict[tuple[str, str], int]) -> None:
    if not pairs:
        return
    values = {
        pair: (buildValue({"XAdvance": advance}), buildValue({}))
        for pair, advance in sorted(pairs.items())
    }
    subtables = buildPairPosGlyphs(values, font.getReverseGlyphMap())
    lookup = buildLookup(subtables, flags=IGNORE_MARKS, table="GPOS")
    _append_feature(font["GPOS"].table, "kern", lookup)


def palt_adjustments(font) -> dict[str, tuple[int, int]]:
    """palt の単一調整をグリフ名ごとに足す。値は (XPlacement, XAdvance)。"""
    found: dict[str, tuple[int, int]] = {}
    if "GPOS" not in font:
        return found
    table = font["GPOS"].table
    lookup_ids: list[int] = []
    for record in table.FeatureList.FeatureRecord:
        if record.FeatureTag == "palt":
            lookup_ids.extend(record.Feature.LookupListIndex)
    for lookup_id in dict.fromkeys(lookup_ids):
        lookup = table.LookupList.Lookup[lookup_id]
        for subtable in _real_subtables(lookup):
            if subtable.LookupType != 1:
                continue
            glyphs = list(subtable.Coverage.glyphs)
            if subtable.Format == 1:
                dx, dw = _placement_advance(subtable.Value)
                for name in glyphs:
                    old_x, old_w = found.get(name, (0, 0))
                    found[name] = (old_x + dx, old_w + dw)
            elif subtable.Format == 2:
                for name, value in zip(glyphs, subtable.Value):
                    dx, dw = _placement_advance(value)
                    old_x, old_w = found.get(name, (0, 0))
                    found[name] = (old_x + dx, old_w + dw)
    return found


def _placement_advance(value) -> tuple[int, int]:
    if value is None:
        return 0, 0
    return int(getattr(value, "XPlacement", 0) or 0), int(getattr(value, "XAdvance", 0) or 0)


def extract_kern_pairs(font) -> dict[tuple[str, str], int]:
    """kern を組へ展開する。同一 lookup では並び順の先勝ち、lookup 間の重なりは加算する。"""
    if "GPOS" not in font:
        return {}
    table = font["GPOS"].table
    lookup_ids: list[int] = []
    for record in table.FeatureList.FeatureRecord:
        if record.FeatureTag == "kern":
            lookup_ids.extend(record.Feature.LookupListIndex)
    found: list[dict[tuple[str, str], int]] = []
    for lookup_id in dict.fromkeys(lookup_ids):
        found.append(_lookup_kern_pairs(table.LookupList.Lookup[lookup_id]))
    seen: set[tuple[str, str]] = set()
    overlapped: set[tuple[str, str]] = set()
    for local in found:
        for pair in local:
            if pair in seen:
                overlapped.add(pair)
            seen.add(pair)
    pairs: dict[tuple[str, str], int] = {}
    if overlapped:
        for local in found:
            for pair, value in local.items():
                pairs[pair] = pairs.get(pair, 0) + value
        print(f"  kern lookup 間の重なり {len(overlapped)} 組を加算", flush=True)
    else:
        for local in found:
            pairs.update(local)
    return pairs


def _lookup_kern_pairs(lookup) -> dict[tuple[str, str], int]:
    """サブテーブルの並び順で先の値を採用する。0 もその組を確定させ、辞書には残さない。"""
    claimed: set[tuple[str, str]] = set()
    found: dict[tuple[str, str], int] = {}
    for subtable in _real_subtables(lookup):
        if getattr(subtable, "LookupType", None) != 2:
            continue
        for pair, advance in _pair_adjustments(subtable):
            if pair in claimed:
                continue
            claimed.add(pair)
            if advance:
                found[pair] = advance
    return found


def _pair_adjustments(subtable) -> list[tuple[tuple[str, str], int]]:
    if subtable.Format == 1:
        found = []
        for index, first in enumerate(subtable.Coverage.glyphs):
            for record in subtable.PairSet[index].PairValueRecord:
                advance = _x_advance(record.Value1) + _x_advance(getattr(record, "Value2", None))
                found.append(((first, record.SecondGlyph), advance))
        return found
    if subtable.Format == 2:
        return list(_class_pairs(subtable, keep_zero=True).items())
    return []


def glyph_unicode(font) -> dict[str, int]:
    mapping: dict[str, int] = {}
    for code, name in (font.getBestCmap() or {}).items():
        mapping.setdefault(name, code)
    return mapping


def glyph_unicodes(font) -> dict[str, set[int]]:
    mapping: dict[str, set[int]] = {}
    for code, name in (font.getBestCmap() or {}).items():
        mapping.setdefault(name, set()).add(code)
    return mapping


def keep_named_pairs(pairs, font, kana: set[int]) -> dict[tuple[str, str], int]:
    """仮名が絡まない組を、グリフ名のまま残す。cmap に無いグリフも含む。"""
    order = set(font.getGlyphOrder())
    codes = glyph_unicodes(font)
    kept: dict[tuple[str, str], int] = {}
    for (first, second), advance in pairs.items():
        if first not in order or second not in order:
            continue
        if codes.get(first, set()) & kana or codes.get(second, set()) & kana:
            continue
        kept[(first, second)] = advance
    return kept


def second_class_zero_adjustments(font) -> list[str]:
    """第2グリフ側 Class 0 の非ゼロ調整。展開しない前提が崩れたら知らせる。"""
    if "GPOS" not in font:
        return []
    table = font["GPOS"].table
    lookup_ids: list[int] = []
    for record in table.FeatureList.FeatureRecord:
        if record.FeatureTag == "kern":
            lookup_ids.extend(record.Feature.LookupListIndex)
    found: list[str] = []
    fields = ("XPlacement", "YPlacement", "XAdvance", "YAdvance")
    for lookup_id in dict.fromkeys(lookup_ids):
        lookup = table.LookupList.Lookup[lookup_id]
        for subtable in _real_subtables(lookup):
            if subtable.LookupType != 2 or subtable.Format != 2:
                continue
            for index1, record in enumerate(subtable.Class1Record):
                if not record.Class2Record:
                    continue
                value = record.Class2Record[0]
                sides = (("Value1", value.Value1), ("Value2", getattr(value, "Value2", None)))
                for side_name, side in sides:
                    if side is None:
                        continue
                    for field in fields:
                        number = int(getattr(side, field, 0) or 0)
                        if number:
                            found.append(f"lookup {lookup_id} class1 {index1} {side_name}.{field} {number}")
    return found


def map_pairs_by_unicode(pairs, src_font, dst_font, allowed: set[int]) -> dict[tuple[str, str], int]:
    src_of = glyph_unicode(src_font)
    dst_cmap = dst_font.getBestCmap() or {}
    mapped: dict[tuple[str, str], int] = {}
    for (first, second), advance in pairs.items():
        code1 = src_of.get(first)
        code2 = src_of.get(second)
        if code1 not in allowed or code2 not in allowed:
            continue
        name1 = dst_cmap.get(code1)
        name2 = dst_cmap.get(code2)
        if name1 and name2:
            mapped[(name1, name2)] = advance
    return mapped


def copy_mapped_feature(src, dst, tag: str, table_name: str) -> int:
    """符号位置で対応するグリフだけで構成された lookup を写す。"""
    src_table = src[table_name].table
    dst_table = dst[table_name].table
    src_cmap = src.getBestCmap() or {}
    dst_cmap = dst.getBestCmap() or {}
    name_map = {
        src_name: dst_cmap[code]
        for code, src_name in src_cmap.items()
        if code in dst_cmap
    }
    src_names = set(src.getGlyphOrder())
    copied = 0
    for record in src_table.FeatureList.FeatureRecord:
        if record.FeatureTag != tag:
            continue
        for lookup_id in record.Feature.LookupListIndex:
            lookup = src_table.LookupList.Lookup[lookup_id]
            used = _strings(lookup) & src_names
            if not used or not used <= set(name_map):
                continue
            if not _prepare_mark_filter(src, dst, lookup, name_map):
                continue
            cloned = deepcopy(lookup)
            _rename(cloned, name_map)
            _append_feature(dst_table, tag, cloned)
            copied += 1
    return copied


def _prepare_mark_filter(src, dst, lookup, name_map: dict[str, str]) -> bool:
    """MarkFilteringSet を宛先の GDEF に写し、印のグリフクラスを 3 にする。"""
    if not (lookup.LookupFlag & 0x0010):
        return True
    index = getattr(lookup, "MarkFilteringSet", None)
    src_gdef = src["GDEF"].table
    sets = getattr(src_gdef, "MarkGlyphSetsDef", None)
    if index is None or sets is None or index >= len(sets.Coverage):
        return False
    src_class = src_gdef.GlyphClassDef.classDefs
    mapped: list[tuple[str, int]] = []
    for name in sets.Coverage[index].glyphs:
        dest_name = name_map.get(name)
        if dest_name is None:
            return False
        mapped.append((dest_name, int(src_class.get(name, 3))))
    dst_gdef = dst["GDEF"].table
    if dst_gdef.Version < 0x00010002:
        dst_gdef.Version = 0x00010002
    mark = getattr(dst_gdef, "MarkGlyphSetsDef", None)
    if mark is None:
        mark = otTables.MarkGlyphSetsDef()
        mark.MarkSetTableFormat = 1
        mark.Coverage = []
        mark.MarkSetCount = 0
        dst_gdef.MarkGlyphSetsDef = mark
    while len(mark.Coverage) <= index:
        empty = otTables.Coverage()
        empty.glyphs = []
        mark.Coverage.append(empty)
    coverage = otTables.Coverage()
    coverage.glyphs = [name for name, _ in mapped]
    mark.Coverage[index] = coverage
    mark.MarkSetCount = len(mark.Coverage)
    class_def = dst_gdef.GlyphClassDef
    for name, glyph_class in mapped:
        class_def.classDefs[name] = glyph_class
    return True


def set_family_names(font, info: dict, style: str, ribbi: bool) -> None:
    family = info["family_en"]
    family_ja = info["family_ja"]
    version = info["version"]
    ps_prefix = info["ps_prefix"]
    legacy_family = family if ribbi else f"{family} {style}"
    legacy_family_ja = family_ja if ribbi else f"{family_ja} {style}"
    legacy_style = style if ribbi else info["legacy_style"]
    full = f"{family} {style}"
    full_ja = f"{family_ja} {style}"
    ps_name = f"{ps_prefix}-{style}"
    copyright = info["copyright"]
    unique = f"{version};{info['vendor_id']};{ps_name}"
    english = {
        0: copyright,
        1: legacy_family,
        2: legacy_style,
        3: unique,
        4: full,
        5: f"Version {version}",
        6: ps_name,
        7: info["reserved_name"],
        8: info["manufacturer_name"],
        9: info.get("manufacturer", ""),
        11: info["vendor_url"],
        13: info["license"],
        14: info["license_url"],
        16: family,
        17: style,
    }
    japanese = {1: legacy_family_ja, 4: full_ja, 16: family_ja, 17: style}
    name = font["name"]
    name.names = []
    for name_id, text in english.items():
        name.setName(text, name_id, 3, 1, 0x409)
    for name_id, text in japanese.items():
        name.setName(text, name_id, 3, 1, 0x411)


def apply_style_bits(font, weight_class: int, style: str, info: dict) -> None:
    os2 = font["OS/2"]
    os2.usWeightClass = weight_class
    os2.fsType = int(info["fs_type"])
    os2.achVendID = info["vendor_id"]
    italic = 1 << 0
    bold = 1 << 5
    regular = 1 << 6
    use_typo = 1 << 7
    selection = os2.fsSelection & ~italic & ~bold & ~regular & ~use_typo
    # Bold 以外へ bit 6 を立てるのは、源ノ角ゴシック JP と異なる暫定値。
    # Windows での承認までは出力を維持し、検査の合格条件にはしない。
    if style == "Bold":
        selection |= bold
    else:
        selection |= regular
    if info["use_typo_metrics"]:
        selection |= use_typo
    os2.fsSelection = selection
    head = font["head"]
    head.macStyle = 1 if style == "Bold" else 0
    head.fontRevision = float(info["revision"])
    font["post"].italicAngle = 0


def fit_vertical_metrics(font) -> dict[str, int]:
    """Noto の行箱を維持する。縦書き用の極端な bbox まで行高を広げない。"""
    count = len(font.getGlyphOrder())
    font["hhea"].numberOfHMetrics = count
    if "vhea" in font:
        font["vhea"].numberOfVMetrics = count
    os2 = font["OS/2"]
    if hasattr(os2, "recalcUnicodeRanges"):
        os2.recalcUnicodeRanges(font)
    ymax = int(os2.usWinAscent)
    ymin = -int(os2.usWinDescent)
    return {
        "yMax": ymax,
        "yMin": ymin,
        "winAscent": int(os2.usWinAscent),
        "winDescent": int(os2.usWinDescent),
        "typoAscender": int(os2.sTypoAscender),
        "typoDescender": int(os2.sTypoDescender),
        "useTypoMetrics": int(bool(os2.fsSelection & (1 << 7))),
    }


def classify_new_glyphs(font, names: list[str], glyph_class: int = 1) -> None:
    if "GDEF" not in font:
        return
    class_def = font["GDEF"].table.GlyphClassDef
    if class_def is None:
        return
    for name in names:
        class_def.classDefs[name] = glyph_class


def install_localized_feature(font, script_tag: str, lang_tag: str, tag: str, lookups) -> int:
    """lookup を1つの script/lang の機能だけに足す。同じ lookup オブジェクトは再利用する。"""
    table = font["GSUB"].table
    indexes = []
    for lookup in lookups:
        found = next((index for index, item in enumerate(table.LookupList.Lookup) if item is lookup), None)
        if found is None:
            table.LookupList.Lookup.append(lookup)
            table.LookupList.LookupCount = len(table.LookupList.Lookup)
            found = table.LookupList.LookupCount - 1
        indexes.append(found)
    if not indexes:
        return 0
    record = otTables.FeatureRecord()
    record.FeatureTag = tag
    record.Feature = otTables.Feature()
    record.Feature.LookupListIndex = indexes
    record.Feature.LookupCount = len(indexes)
    record.Feature.FeatureParams = None
    table.FeatureList.FeatureRecord.append(record)
    table.FeatureList.FeatureCount = len(table.FeatureList.FeatureRecord)
    langsys = _ensure_langsys(table, script_tag, lang_tag)
    langsys.FeatureIndex = list(langsys.FeatureIndex) + [table.FeatureList.FeatureCount - 1]
    langsys.FeatureCount = len(langsys.FeatureIndex)
    return len(indexes)


def _ensure_langsys(table, script_tag: str, lang_tag: str):
    script = None
    for record in table.ScriptList.ScriptRecord:
        if record.ScriptTag == script_tag:
            script = record.Script
            break
    if script is None:
        record = otTables.ScriptRecord()
        record.ScriptTag = script_tag
        record.Script = otTables.Script()
        record.Script.DefaultLangSys = None
        record.Script.LangSysRecord = []
        record.Script.LangSysCount = 0
        table.ScriptList.ScriptRecord.append(record)
        table.ScriptList.ScriptCount = len(table.ScriptList.ScriptRecord)
        script = record.Script
    if lang_tag in {"DFLT", "dflt"}:
        if script.DefaultLangSys is None:
            script.DefaultLangSys = _new_langsys()
            _seed_langsys_features(table, script, script.DefaultLangSys)
        return script.DefaultLangSys
    for lang in script.LangSysRecord:
        if lang.LangSysTag == lang_tag:
            return lang.LangSys
    lang = otTables.LangSysRecord()
    lang.LangSysTag = lang_tag
    lang.LangSys = _new_langsys()
    _seed_langsys_features(table, script, lang.LangSys)
    script.LangSysRecord.append(lang)
    script.LangSysCount = len(script.LangSysRecord)
    return lang.LangSys


def _seed_langsys_features(table, script, langsys) -> None:
    """新設言語へ、追加前に効いていた機能を引き継ぐ。既存の locl は重ねない。"""
    source = script.DefaultLangSys
    if source is None or source is langsys:
        source = _dflt_langsys(table)
    if source is None or source is langsys:
        return
    kept = [index for index in source.FeatureIndex if _feature_tag(table, index) != "locl"]
    langsys.FeatureIndex = list(kept)
    langsys.FeatureCount = len(kept)
    required = source.ReqFeatureIndex
    if required != 65535 and _feature_tag(table, required) != "locl":
        langsys.ReqFeatureIndex = required


def _dflt_langsys(table):
    for record in table.ScriptList.ScriptRecord:
        if str(record.ScriptTag).strip() == "DFLT" and record.Script.DefaultLangSys is not None:
            return record.Script.DefaultLangSys
    return None


def _feature_tag(table, index: int) -> str:
    return str(table.FeatureList.FeatureRecord[index].FeatureTag).strip()


def _new_langsys():
    lang = otTables.LangSys()
    lang.LookupOrder = None
    lang.ReqFeatureIndex = 65535
    lang.FeatureIndex = []
    lang.FeatureCount = 0
    return lang


def _append_feature(table, tag: str, lookup) -> None:
    table.LookupList.Lookup.append(lookup)
    table.LookupList.LookupCount = len(table.LookupList.Lookup)
    lookup_index = table.LookupList.LookupCount - 1
    records = table.FeatureList.FeatureRecord
    if records and records[-1].FeatureTag == tag:
        indexes = list(records[-1].Feature.LookupListIndex)
        indexes.append(lookup_index)
        records[-1].Feature.LookupListIndex = indexes
        records[-1].Feature.LookupCount = len(indexes)
        return
    record = otTables.FeatureRecord()
    record.FeatureTag = tag
    record.Feature = otTables.Feature()
    record.Feature.LookupListIndex = [lookup_index]
    record.Feature.LookupCount = 1
    record.Feature.FeatureParams = None
    table.FeatureList.FeatureRecord.append(record)
    table.FeatureList.FeatureCount = len(table.FeatureList.FeatureRecord)
    feature_index = table.FeatureList.FeatureCount - 1
    for script in table.ScriptList.ScriptRecord:
        _add_feature_index(script.Script.DefaultLangSys, feature_index)
        for lang in script.Script.LangSysRecord:
            _add_feature_index(lang.LangSys, feature_index)


def _add_feature_index(langsys, feature_index: int) -> None:
    if langsys is None:
        return
    langsys.FeatureIndex = list(langsys.FeatureIndex) + [feature_index]
    langsys.FeatureCount = len(langsys.FeatureIndex)


def _remap_langsys(langsys, mapping: dict[int, int]) -> None:
    if langsys is None:
        return
    kept = [mapping[index] for index in langsys.FeatureIndex if index in mapping]
    langsys.FeatureIndex = kept
    langsys.FeatureCount = len(kept)


def _real_subtables(lookup):
    if lookup.LookupType == 9:
        return [subtable.ExtSubTable for subtable in lookup.SubTable]
    return list(lookup.SubTable)


def _x_advance(value) -> int:
    if value is None:
        return 0
    return int(getattr(value, "XAdvance", 0) or 0)


def normalize_layout(font) -> None:
    """Script、LangSys、Feature をタグ順にし、機能インデックスを振り直す。"""
    for name in ("GSUB", "GPOS"):
        if name in font:
            _normalize_layout_table(font[name].table)


def _normalize_layout_table(table) -> None:
    if table is None or not getattr(table, "FeatureList", None):
        return
    records = list(table.FeatureList.FeatureRecord)
    order = sorted(range(len(records)), key=lambda index: (str(records[index].FeatureTag), index))
    mapping = {old: new for new, old in enumerate(order)}
    table.FeatureList.FeatureRecord = [records[index] for index in order]
    table.FeatureList.FeatureCount = len(records)
    scripts = sorted(table.ScriptList.ScriptRecord, key=lambda record: str(record.ScriptTag))
    table.ScriptList.ScriptRecord = scripts
    table.ScriptList.ScriptCount = len(scripts)
    for record in scripts:
        langs = sorted(record.Script.LangSysRecord, key=lambda item: str(item.LangSysTag))
        record.Script.LangSysRecord = langs
        record.Script.LangSysCount = len(langs)
        _remap_feature_indices(record.Script.DefaultLangSys, mapping)
        for lang in langs:
            _remap_feature_indices(lang.LangSys, mapping)


def _remap_feature_indices(langsys, mapping: dict[int, int]) -> None:
    if langsys is None:
        return
    if langsys.ReqFeatureIndex != 65535:
        langsys.ReqFeatureIndex = mapping.get(langsys.ReqFeatureIndex, 65535)
    kept = sorted({mapping[index] for index in langsys.FeatureIndex if index in mapping})
    langsys.FeatureIndex = kept
    langsys.FeatureCount = len(kept)


def _class_pairs(subtable, keep_zero: bool = False) -> dict[tuple[str, str], int]:
    pairs: dict[tuple[str, str], int] = {}
    class1 = _buckets(subtable.ClassDef1)
    class2 = _buckets(subtable.ClassDef2)
    # Class 0 は Coverage にあるが ClassDef に無いグリフ。後側の class 0 は未登録の全グリフを指すため展開しない。
    uncovered = [name for name in subtable.Coverage.glyphs if name not in subtable.ClassDef1.classDefs]
    if uncovered:
        class1[0] = uncovered
    for index1, record in enumerate(subtable.Class1Record):
        if index1 not in class1:
            continue
        for index2, value in enumerate(record.Class2Record):
            if index2 not in class2:
                continue
            advance = _x_advance(value.Value1) + _x_advance(getattr(value, "Value2", None))
            if not advance and not keep_zero:
                continue
            for first in class1[index1]:
                for second in class2[index2]:
                    pairs[(first, second)] = advance
    return pairs


def _strings(obj) -> set[str]:
    found: set[str] = set()

    def walk(value) -> None:
        if isinstance(value, str):
            found.add(value)
        elif isinstance(value, (list, tuple)):
            for item in value:
                walk(item)
        elif hasattr(value, "__dict__"):
            for item in vars(value).values():
                walk(item)

    walk(obj)
    return found


def _rename(obj, name_map: dict[str, str]) -> None:
    if isinstance(obj, list):
        for index, value in enumerate(obj):
            if isinstance(value, str) and value in name_map:
                obj[index] = name_map[value]
            else:
                _rename(value, name_map)
    elif hasattr(obj, "__dict__"):
        for key, value in vars(obj).items():
            if isinstance(value, str) and value in name_map:
                setattr(obj, key, name_map[value])
            else:
                _rename(value, name_map)


def _buckets(class_def) -> dict[int, list[str]]:
    buckets: dict[int, list[str]] = {}
    for name, class_id in class_def.classDefs.items():
        buckets.setdefault(int(class_id), []).append(name)
    return buckets
