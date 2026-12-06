"""validate の記録を、ブラウザの組版の横に置く。測定はしない。"""

from __future__ import annotations

import html
import json
import os
import unicodedata
from pathlib import Path
from urllib.parse import quote

from ritsu_ui_jp.config import AUDIT, BUILD, dist_dir, load_recipe, weight_specs
from ritsu_ui_jp.web import render_css

# 節の id、見出し、検査名の末尾。末尾は長いものから照合する。
SECTIONS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("family", "ファミリー", ("weights", "cmap-equal", "web-css", "artifacts", "fonts", "font-date")),
    (
        "coverage",
        "収録",
        ("required-kanji", "required-non-han", "corpus", "ink", "glyph-limit", "uvs", "name", "copyright"),
    ),
    (
        "features",
        "機能",
        ("dropped-features", "features", "GSUB-order", "GPOS-order", "langsys"),
    ),
    (
        "advance",
        "送り",
        ("kana-advance", "palt-advance", "palt-placement", "kanji-advance", "ideographic-space"),
    ),
    ("digits", "数字", ("digits",)),
    ("marks", "結合", ("ccmp", "mkmk", "enclosing-marks")),
    ("locl", "地域", ("locl",)),
    ("kern", "カーニング", ("kern-source",)),
    ("vert", "縦書き", ("vertical-advance", "vertical-origin", "vertical-shape")),
    ("web", "Web", ("woff2",)),
    ("weight", "ウェイト", ("weight-class",)),
    ("leading", "行間", ()),
    ("other", "その他", ()),
    ("pending", "未実施", ()),
)
_GROUP = {name: section_id for section_id, _title, names in SECTIONS for name in names}
_SUFFIXES = sorted(_GROUP, key=len, reverse=True)
_FACE_COLUMNS = (
    ("style", "面"),
    ("glyphs", "グリフ"),
    ("cmap", "cmap"),
    ("missing_required_kanji", "必須漢字の欠"),
    ("missing_required_non_han", "必須非漢字の欠"),
    ("differential_adopted", "任意差分"),
    ("differential_total", "任意差分の母数"),
    ("differential_excluded", "任意差分の残"),
)
_LOCL_LANGS = (
    ("", "指定なし"),
    ("ja", "ja"),
    ("zh-Hans", "zh-Hans"),
    ("zh-Hant", "zh-Hant"),
    ("zh-HK", "zh-HK"),
    ("ko", "ko"),
)
_LOCL_TEXT = "直骨海令\u553e"
_WIDTH = "\n".join(
    (
        "永" * 10,
        "あ" * 10,
        "く" * 10,
        "ぽ" * 10,
        "プ" * 10,
        "ー" * 10,
        "\u3000" * 10,
        "、" * 10,
        "！" * 10,
        "？" * 10,
        "〜" * 10,
        "０" * 10,
        "0" * 10,
        "H" * 10,
    )
)
_FW_WIDTH = "０１２３４５６７８９０１２３４５６７８９\n" + "\u3000" * 10
_LEADING = (
    "あいうえお漢字がぎぐ。括弧（）と長音ー、英語の g j p q y。\n"
    "次の行が濁点・半濁点・「」に重ならないかを見る。\n"
    "The quick brown fox jumps over the lazy dog.\n"
    "ファイル名 report_final-v2.txt と ¥1,234 を同じ行箱に置く。"
)
_WEIGHT_LINE = "あア永　シツソン　0O 1lI"


def write_audit() -> Path:
    AUDIT.mkdir(parents=True, exist_ok=True)
    page = AUDIT / "index.html"
    page.write_text(audit_html(report=load_validation()), encoding="utf-8")
    return page


def load_validation() -> dict | None:
    path = BUILD / "validation.json"
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def audit_html(
    recipe: dict | None = None,
    report: dict | None = None,
    directory: Path | None = None,
) -> str:
    recipe = recipe or load_recipe()
    reported_dir = report.get("directory") if isinstance(report, dict) else None
    directory = directory or (Path(reported_dir) if reported_dir else dist_dir())
    family = str(recipe["names"]["family_en"])
    faces = _faces(directory, recipe)
    usable = [face for face in faces if face.get("woff")]
    preferred = 400 if any(int(face["class"]) == 400 for face in usable) else (
        int(usable[0]["class"]) if usable else 400
    )
    head = (
        _HEAD.replace("@@WEIGHT@@", str(preferred))
        .replace("@@FACE@@", _face_css(family, usable))
        .replace("@@FAMILY@@", _family_stack(family))
        .replace("@@OPTIONS@@", _weight_options(usable, preferred))
    )
    body = _body(recipe, report, usable)
    return head + body + _TAIL


def _body(recipe: dict, report: dict | None, faces: list[dict]) -> str:
    checks = None if report is None else _records(report)
    grouped = _grouped(checks)
    shown = [section for section in SECTIONS if section[0] != "other" or grouped["other"]]
    nav = "".join(f'<a href="#{section_id}">{_e(title)}</a>' for section_id, title, _names in shown)
    summaries = report.get("faces") if isinstance(report, dict) else None
    parts = [_intro(recipe, report, checks, faces), f"<nav>{nav}</nav>", _verdict(report, checks)]
    for section_id, title, _names in shown:
        parts.append(_section(section_id, title, checks, grouped[section_id], summaries, faces, recipe))
    return "".join(parts)


def _intro(recipe: dict, report: dict | None, checks: list[dict] | None, faces: list[dict]) -> str:
    state = f"状態 {_e(recipe.get('status', ''))}。"
    method = (
        "検査行は build/validation.json の記録。"
        "ブラウザは下の組版に、このページが読む WOFF2 を使う。"
        "file:// でフォントが読めないときは、リポジトリ直下で静的サーバを起動して開く。"
        "OTS、FontBakery、repro は validate もこのページも判定していない。"
    )
    missing_font = "" if faces else "WOFF2 が無い。組版はブラウザのフォールバックになる。"
    missing_report = ""
    if report is None:
        missing_report = (
            "build/validation.json が無い。"
            "validate のあと audit を再実行すると検査行が入る。"
            "未実行の検査は未実施のまま。"
        )
    elif checks is None:
        missing_report = "build/validation.json に検査行が無い。"
    notes = "".join(f'<p class="note">{text}</p>' for text in (state, method, missing_font, missing_report) if text)
    return notes


def _verdict(report: dict | None, checks: list[dict] | None) -> str:
    if report is None or checks is None:
        return '<p class="verdict">検査の記録が無い。</p>'
    counts = report.get("counts") if isinstance(report.get("counts"), dict) else None
    if counts is None:
        line = '<p class="verdict">件数が無い。</p>'
    else:
        parts = [f"{key} {_e(counts.get(key, '—'))}" for key in ("PASS", "FAIL", "NOT_RUN", "NA")]
        klass = "verdict fail" if counts.get("FAIL") else "verdict"
        line = f'<p class="{klass}">{"　".join(parts)}</p>'
    failed = [item for item in checks if item["status"] == "FAIL"]
    if not failed:
        return line
    items = "".join(f"<li>FAIL {_e(item['name'])}: {_e(item['detail'])}</li>" for item in failed)
    return line + f"<ul>{items}</ul>"


def _section(
    section_id: str,
    title: str,
    checks: list[dict] | None,
    rows: list[dict],
    summaries: object,
    faces: list[dict],
    recipe: dict,
) -> str:
    note = _NOTES.get(section_id, "")
    if section_id == "leading":
        table = ""
    elif checks is None:
        table = '<p class="note">記録が無い。</p>'
    elif section_id == "pending" and not rows:
        table = '<p class="note">NOT_RUN は無い。</p>'
    elif not rows:
        table = '<p class="note">この節の検査行は無い。</p>'
    else:
        table = _table(rows)
    extra = _faces_table(summaries) if section_id == "family" and checks is not None else ""
    visual = _VISUAL.get(section_id, lambda _faces, _recipe: "")(faces, recipe)
    return (
        f'<section id="{section_id}">\n'
        f"<h2>{_e(title)}</h2>\n"
        f"{note}{table}{extra}{visual}"
        "</section>\n"
    )


def _table(rows: list[dict]) -> str:
    body = []
    for item in rows:
        status = item["status"]
        klass = {"PASS": "pass", "FAIL": "fail", "NOT_RUN": "not-run", "NA": "na"}.get(status, "na")
        body.append(
            f'<tr class="{klass}"><td>{_e(status)}</td><td>{_e(item["name"])}</td><td>{_e(item["detail"])}</td></tr>'
        )
    return (
        '<div class="scroll"><table class="audit"><thead><tr>'
        "<th>状態</th><th>検査</th><th>内容</th>"
        f"</tr></thead><tbody>{''.join(body)}</tbody></table></div>"
    )


def _faces_table(faces: object) -> str:
    if not isinstance(faces, list) or not faces:
        return ""
    head = "".join(f"<th>{_e(label)}</th>" for _key, label in _FACE_COLUMNS)
    body = []
    for face in faces:
        if not isinstance(face, dict):
            continue
        cells = "".join(f"<td>{_e(face.get(key, ''))}</td>" for key, _label in _FACE_COLUMNS)
        body.append(f"<tr>{cells}</tr>")
    if not body:
        return ""
    return f'<div class="scroll"><table class="audit"><thead><tr>{head}</tr></thead><tbody>{"".join(body)}</tbody></table></div>'


def _grouped(checks: list[dict] | None) -> dict[str, list[dict]]:
    found = {section_id: [] for section_id, _title, _names in SECTIONS}
    if checks is None:
        return found
    for item in checks:
        if item["status"] == "NOT_RUN":
            found["pending"].append(item)
            continue
        found[_group(item["name"])].append(item)
    return found


def _group(name: str) -> str:
    if name in _GROUP:
        return _GROUP[name]
    for suffix in _SUFFIXES:
        if name.endswith("-" + suffix):
            return _GROUP[suffix]
    return "other"


def _records(report: dict) -> list[dict] | None:
    checks = report.get("checks") if isinstance(report, dict) else None
    if not isinstance(checks, list):
        return None
    records = []
    for item in checks:
        if isinstance(item, dict):
            records.append(
                {
                    "name": str(item.get("name", "")),
                    "status": str(item.get("status", "")),
                    "detail": str(item.get("detail", "")),
                }
            )
        else:
            records.append({"name": "記録", "status": "", "detail": str(item)})
    return records


def _advance_visual(_faces: list[dict], _recipe: dict) -> str:
    return (
        '<div class="card"><p class="label">32px　1 em</p><div class="emgrid">'
        f"{_e(_WIDTH)}</div></div>"
        '<div class="card"><p class="label">16px　1 em</p><div class="emgrid ui">'
        f"{_e(_WIDTH)}</div></div>"
        '<div class="card"><p class="label">32px　0.85 em</p><div class="em85">'
        f"{_e(_FW_WIDTH)}</div></div>"
    )


def _digit_visual(_faces: list[dict], _recipe: dict) -> str:
    return (
        "<div class=\"card\">"
        '<p class="label">既定の半角数字</p>'
        '<pre class="sample">1111111111\n0000000000\n8888888888\n0123456789</pre>'
        '<p class="label">CSS tabular-nums。機能 tnum は無い</p>'
        '<pre class="sample" style="font-variant-numeric:tabular-nums">1111111111\n'
        "0000000000\n8888888888\n0123456789</pre>"
        '<p class="label">CSS proportional-nums。機能 pnum は無い</p>'
        '<p class="sample" style="font-variant-numeric:proportional-nums">0123456789</p>'
        '<p class="label">CSS slashed-zero。機能 zero は無い</p>'
        '<p class="sample" style="font-variant-numeric:slashed-zero">0123456789</p>'
        '<p class="label">全角数字。0.85 em</p>'
        '<p class="em85 ui">０１２３４５６７８９</p>'
        "</div>"
    )


def _mark_visual(_faces: list[dict], _recipe: dict) -> str:
    voiced = "がぎぐげごぱぴぷぺぽ"
    text = f"NFC　{voiced}\nNFD　{unicodedata.normalize('NFD', voiced)}\nccmp　か\u309a\nmkmk　e\u031b\u031b\n重ね　e\u0301\u0323"
    return f'<div class="card"><div class="sample large">{_e(text)}</div></div>'


def _coverage_visual(_faces: list[dict], _recipe: dict) -> str:
    text = "既定　葛\nU+E0100　葛\U000E0100\nU+E0101　葛\U000E0101"
    return f'<div class="card"><div class="sample large">{_e(text)}</div></div>'


def _locl_visual(_faces: list[dict], _recipe: dict) -> str:
    blocks = []
    for language, label in _LOCL_LANGS:
        attr = ' lang="und"' if not language else f' lang="{_e(language)}"'
        blocks.append(f'<p class="label">{_e(label)}</p><p class="sample large"{attr}>{_e(_LOCL_TEXT)}</p>')
    return f'<div class="card">{"".join(blocks)}</div>'


def _kern_visual(_faces: list[dict], _recipe: dict) -> str:
    text = 'すヘ　アノ　クム　えへ　こっ　って\nア、す、ク。\nTo Ya AV\n/A\n切片をまたぐ組　"À　"Д'
    return (
        '<div class="pair">'
        f'<div class="card"><p class="label">kern あり</p><p class="sample large">{_e(text)}</p></div>'
        f'<div class="card"><p class="label">kern なし</p><p class="sample large" style="font-kerning:none">{_e(text)}</p></div>'
        "</div>"
    )


def _vert_visual(_faces: list[dict], _recipe: dict) -> str:
    text = "「縦書き」。かなーと約物、（括弧）を見る。\nシツソンがぎ。"
    return f'<div class="card"><div class="sample vert">{_e(text)}</div></div>'


def _weight_visual(faces: list[dict], recipe: dict) -> str:
    present = {int(item) for item in recipe["weights"]["present"]}
    source = faces or [
        {"style": spec["style"], "class": spec["class"]}
        for spec in weight_specs(recipe)
        if int(spec["class"]) in present
    ]
    blocks = []
    for face in source:
        weight = int(face["class"])
        blocks.append(
            f'<p class="label">{_e(face["style"])} {weight}</p>'
            f'<p class="sample" style="font-weight:{weight}">{_e(_WEIGHT_LINE)}</p>'
        )
    if not blocks:
        return '<p class="note">公開面が無い。</p>'
    return f'<div class="card">{"".join(blocks)}</div>'


def _leading_visual(_faces: list[dict], _recipe: dict) -> str:
    cards = []
    for value, detail in (("1", "font-size と同じ"), ("1.15", "詰めた UI"), ("1.5", ""), ("1.7", "")):
        label = value if not detail else f"{value}　{detail}"
        cards.append(
            f'<div class="card"><p class="label">{_e(label)}</p>'
            f'<div class="sample stripes" style="line-height:{value}">{_e(_LEADING)}</div></div>'
        )
    cards.append(
        '<div class="card"><p class="label">スライダーの行間</p>'
        f'<div class="sample stripes">{_e(_LEADING)}</div></div>'
    )
    cards.append(
        '<div class="pair">'
        '<div class="card"><p class="label">line-height:1 で切る</p>'
        '<div class="sample clipbox">がぎぐげご（）【】gjpqy　か&#x3099;　e&#x0301;&#x0323;</div></div>'
        '<div class="card"><p class="label">同じ行高ではみ出しを残す</p>'
        '<div class="sample" style="line-height:1;white-space:nowrap">がぎぐげご（）【】gjpqy　か&#x3099;　e&#x0301;&#x0323;</div></div>'
        "</div>"
    )
    return "".join(cards)


_VISUAL = {
    "coverage": _coverage_visual,
    "advance": _advance_visual,
    "digits": _digit_visual,
    "marks": _mark_visual,
    "locl": _locl_visual,
    "kern": _kern_visual,
    "vert": _vert_visual,
    "weight": _weight_visual,
    "leading": _leading_visual,
}
_NOTES = {
    "advance": '<p class="note">赤線は 1 em。下は 0.85 em。半角英数字は比例なので線に乗らない。数値は上の検査行。</p>',
    "digits": '<p class="note">tnum、pnum、zero は入れていない。CSS で指定しても、その機能はフォントに無い。</p>',
    "marks": '<p class="note">TTF では、か＋結合用半濁点は ccmp の有効時に 1 グリフ、無効時に 2 グリフになる。'
    'e に同じ角を二つ重ねると mkmk で位置が変わる。Web では e と角が別の切片に入るため、この欄で重なりを確認する。</p>',
    "locl": '<p class="note">同じ符号を、言語だけ変えて組む。文書は lang=ja なので、指定なしは lang=und。</p>',
    "kern": '<p class="note">左が kern あり、右がなし。数値は上の検査行。</p>',
    "vert": '<p class="note">縦書きでは約物と長音が代替グリフになる。vpal は焼いていない。数値は上の検査行。</p>',
    "weight": '<p class="note">各行の font-weight は固定で、上のスライダーには従わない。350 と 400 の仮名、900 の仮名と漢字の黒みを見る。合否は usWeightClass の行。</p>',
    "leading": '<p class="note">この節は合否を出さない。行箱の数値は validation.json に無く、このページは TTF を読まない。各行の下端の線と、次の行の字形が触れるかを見る。</p>',
    "web": '<p class="note">検査は切片。このページの font-face は、その WOFF2 を読む。</p>',
    "features": '<p class="note">表の順は字形に出ない。</p>',
    "coverage": '<p class="note">収録の全体は検査行が記録している。</p>',
}


def _faces(directory: Path, recipe: dict) -> list[dict]:
    present = {int(item) for item in recipe["weights"]["present"]}
    index = _web_index(directory)
    faces = []
    for spec in weight_specs(recipe):
        if int(spec["class"]) not in present:
            continue
        face = _face_paths(directory, spec, index)
        if face.get("woff") is not None or face.get("ttf") is not None:
            faces.append(face)
    return faces


def _web_index(directory: Path) -> dict:
    path = directory / "web" / "index.json"
    if not path.is_file():
        return {}
    loaded = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise SystemExit(f"Web の index.json がオブジェクトではありません: {path}")
    return loaded


def _face_paths(directory: Path, spec: dict, index: dict) -> dict:
    style = str(spec["style"])
    ttf = directory / f"RitsuSansUIJP-{style}.ttf"
    entry = index.get(style) or {}
    slices = []
    for item in entry.get("slices") or []:
        file_path = directory / "web" / item["file"]
        if not file_path.is_file():
            continue
        slices.append(
            {
                "index": int(item["index"]),
                "name": item["file"],
                "url": _url(file_path),
                "unicodes": [int(code) for code in item["unicodes"]],
            }
        )
    single = directory / f"RitsuSansUIJP-{style}.woff2"
    woff = directory / "web" / slices[0]["name"] if slices else None
    if woff is None and single.is_file():
        woff = single
    if woff is not None and not woff.is_file():
        woff = None
    return {**spec, "slices": slices, "woff": woff, "ttf": ttf if ttf.is_file() else None}


def _face_css(family: str, faces: list[dict]) -> str:
    chunks = []
    sliced = []
    for face in faces:
        if face.get("slices"):
            sliced.append({"weight": int(face["class"]), "slices": face["slices"]})
            continue
        chunks.append(
            "@font-face {\n"
            f'  font-family: "{family}";\n'
            f'  src: url("{_url(face["woff"])}") format("woff2");\n'
            f"  font-weight: {int(face['class'])};\n"
            "  font-style: normal;\n"
            "  font-display: block;\n"
            "}\n"
        )
    if sliced:
        chunks.append(render_css(family, sliced, display="block"))
    return "\n".join(chunks)


def _weight_options(faces: list[dict], preferred: int) -> str:
    if not faces:
        return '<option value="400">未ビルド</option>'
    options = []
    for face in faces:
        weight = int(face["class"])
        selected = " selected" if weight == preferred else ""
        options.append(f'<option value="{weight}"{selected}>{_e(face["style"])} {weight}</option>')
    return "".join(options)


def _family_stack(name: str) -> str:
    safe = name.replace("\\", "\\\\").replace("'", "\\'")
    return f"'{safe}', sans-serif"


def _url(path: Path) -> str:
    relative = Path(os.path.relpath(path, AUDIT)).as_posix()
    return quote(relative, safe="/")


def _e(value: object) -> str:
    return html.escape(str(value), quote=True)


_HEAD = """<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>律ゴシック UI 監査</title>
<style>
:root {
  --bg: #f4f1ea;
  --card: #fff;
  --ink: #1c1b19;
  --label: #5e594f;
  --line: #d5d0c8;
  --mark: #b42318;
  --size: 16px;
  --lh: 1.7;
  --wght: @@WEIGHT@@;
}
body.dark {
  --bg: #1c1b19;
  --card: #2a2826;
  --ink: #f3f1ec;
  --label: #b7b2a9;
  --line: #5c5852;
  --mark: #ffb4a8;
}
@@FACE@@
body { margin: 0; background: var(--bg); color: var(--ink); font-family: sans-serif; }
.wrap { max-width: 1100px; margin: 0 auto; padding: 0 24px 64px; }
.controls { position: sticky; top: 0; z-index: 2; background: var(--bg); border-bottom: 1px solid var(--line); }
.controls .wrap { display: flex; flex-wrap: wrap; gap: 12px 20px; align-items: center; padding-top: 12px; padding-bottom: 12px; }
label { font-size: 13px; }
nav { margin: 8px 0 20px; font-size: 13px; line-height: 1.9; }
nav a { color: inherit; margin-right: 12px; }
section { scroll-margin-top: 72px; }
h2 { font-size: 16px; margin: 32px 0 8px; }
.note { font-size: 13px; line-height: 1.65; }
.verdict { font-size: 15px; padding: 10px 12px; background: var(--card); border: 1px solid var(--line); }
.verdict.fail { border-color: var(--mark); }
.card { background: var(--card); border: 1px solid var(--line); padding: 12px 16px; margin: 8px 0; }
.label { margin: 8px 0 4px; font-size: 12px; color: var(--label); }
.sample, .emgrid, .em85, .vert {
  font-family: var(--family);
  font-weight: var(--wght);
  font-synthesis: none;
}
.sample, .vert { font-size: var(--size); line-height: var(--lh); white-space: pre-wrap; margin: 0; }
.sample.large { font-size: 32px; line-height: 1.45; }
.stripes {
  background-image: repeating-linear-gradient(to bottom, transparent 0, transparent calc(1lh - 1px), var(--line) calc(1lh - 1px), var(--line) 1lh);
}
.clipbox { overflow: hidden; line-height: 1; height: 1lh; white-space: nowrap; }
.emgrid, .em85 {
  line-height: 1.45;
  white-space: pre;
  font-size: 32px;
  margin: 0;
}
.emgrid.ui, .em85.ui { font-size: 16px; }
.emgrid {
  background-image: repeating-linear-gradient(to right, transparent 0, transparent calc(1em - 1px), var(--mark) calc(1em - 1px), var(--mark) 1em);
}
.em85 {
  background-image: repeating-linear-gradient(to right, transparent 0, transparent calc(0.85em - 1px), var(--mark) calc(0.85em - 1px), var(--mark) 0.85em);
}
.vert { writing-mode: vertical-rl; height: 18em; overflow: auto; }
.pair { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.scroll { overflow-x: auto; margin: 8px 0 16px; }
table.audit { border-collapse: collapse; font-size: 12px; width: max-content; min-width: 100%; }
table.audit td, table.audit th {
  border-bottom: 1px solid var(--line);
  text-align: left;
  padding: 4px 12px 4px 0;
  vertical-align: top;
  font-variant-numeric: tabular-nums;
}
tr.fail { box-shadow: inset 3px 0 0 var(--mark); }
tr.not-run, tr.na { box-shadow: inset 3px 0 0 var(--line); }
@media (max-width: 800px) { .pair { grid-template-columns: 1fr; } }
</style>
</head>
<body style="--family: @@FAMILY@@">
<div class="controls"><div class="wrap">
  <label>サイズ <input id="size" type="range" min="10" max="48" value="16" step="1"> <span id="size-out">16px</span></label>
  <label>行間 <input id="leading-control" type="range" min="1" max="2.2" value="1.7" step="0.05"> <span id="leading-out">1.70</span></label>
  <label>ウェイト <select id="weight-control">@@OPTIONS@@</select></label>
  <label>地 <select id="theme"><option value="light">明</option><option value="dark">暗</option></select></label>
</div></div>
<div class="wrap">
"""

_TAIL = """
</div>
<script>
const size = document.querySelector("#size");
const leading = document.querySelector("#leading-control");
const weight = document.querySelector("#weight-control");
const theme = document.querySelector("#theme");
const sizeOut = document.querySelector("#size-out");
const leadingOut = document.querySelector("#leading-out");
function apply() {
  const root = document.documentElement;
  root.style.setProperty("--size", size.value + "px");
  root.style.setProperty("--lh", leading.value);
  root.style.setProperty("--wght", weight.value);
  sizeOut.textContent = size.value + "px";
  leadingOut.textContent = Number(leading.value).toFixed(2);
  document.body.classList.toggle("dark", theme.value === "dark");
}
for (const node of [size, leading, weight, theme]) node.addEventListener("input", apply);
apply();
</script>
</body>
</html>
"""
