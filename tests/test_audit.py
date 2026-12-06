from pathlib import Path

from ritsu_ui_jp.audit import SECTIONS, _group, audit_html, write_audit


def _section(page: str, section_id: str) -> str:
    start = page.index(f'<section id="{section_id}">')
    return page[start : page.index("</section>", start)]


def _report(checks: list[dict], faces: list[dict] | None = None) -> dict:
    counts = {"PASS": 0, "FAIL": 0, "NOT_RUN": 0, "NA": 0}
    for item in checks:
        counts[item["status"]] = counts.get(item["status"], 0) + 1
    return {"counts": counts, "checks": checks, "faces": faces or []}


def test_missing_validation_adds_no_check_rows(tmp_path: Path):
    page = audit_html(report=None, directory=tmp_path)
    assert "律ゴシック UI 監査" in page
    assert "build/validation.json が無い" in page
    assert "未実行の検査は未実施のまま" in page
    assert "<td>PASS</td>" not in page
    assert "<td>FAIL</td>" not in page
    assert "<td>NOT_RUN</td>" not in page
    assert "@@" not in page
    for absent in ("見本", "specimen", ".png", "HarfBuzz", "FreeType", "2026-12-02"):
        assert absent not in page
    assert "repro は validate もこのページも判定していない" in page
    assert page.count('id="weight"') == 1
    assert page.count('id="leading"') == 1
    assert 'id="kern"' in page
    assert "kern なし" in _section(page, "kern")
    assert "zh-Hans" in _section(page, "locl")
    assert "\u553e" in _section(page, "locl")
    assert "か\u3099" in _section(page, "marks")
    assert "葛\U000E0100" in _section(page, "coverage")
    assert "0.85 em" in _section(page, "advance")
    assert "tnum" in _section(page, "digits")
    assert "縦書き" in _section(page, "vert")
    assert "line-height:1" in _section(page, "leading")
    assert "合否を出さない" in _section(page, "leading")
    assert 'id="other"' not in page


def test_checks_stay_with_validation_record(tmp_path: Path):
    checks = []
    for section_id, _title, names in SECTIONS:
        for name in names:
            checks.append({"name": name, "status": "PASS", "detail": f"exact {name}"})
            checks.append({"name": f"Regular-{name}", "status": "PASS", "detail": f"face {name}"})
    checks.append({"name": "Regular-ccmp", "status": "FAIL", "detail": "2"})
    checks.append({"name": "windows", "status": "NOT_RUN", "detail": "実機が無い"})
    checks.append({"name": "mystery", "status": "NA", "detail": "残す"})
    report = _report(checks, [{"style": "Regular", "glyphs": 10, "cmap": 10}])
    page = audit_html(report=report, directory=tmp_path)
    assert f"PASS {report['counts']['PASS']}　FAIL 1　NOT_RUN 1　NA 1" in page
    assert 'class="verdict fail"' in page
    assert "<li>FAIL Regular-ccmp: 2</li>" in page
    marks = _section(page, "marks")
    assert "Regular-ccmp" in marks
    assert 'class="fail"' in marks
    assert ">2<" in marks
    features = _section(page, "features")
    assert "Regular-dropped-features" in features
    assert "face features" in features
    assert _group("Regular-dropped-features") == "features"
    assert _group("Regular-vertical-advance") == "vert"
    assert _group("Regular-kana-advance") == "advance"
    assert "Regular-vertical-advance" in _section(page, "vert")
    assert "Regular-kana-advance" in _section(page, "advance")
    assert "windows" in _section(page, "pending")
    assert "windows" not in _section(page, "other")
    assert "mystery" in _section(page, "other")
    assert "残す" in _section(page, "other")
    assert page.count("windows") == 1
    family = _section(page, "family")
    assert "Regular" in family
    assert ">10<" in family


def test_audit_loads_fonts_from_validated_directory(tmp_path: Path):
    font = tmp_path / "RitsuSansUIJP-Regular.woff2"
    font.touch()
    report = _report([])
    report["directory"] = str(tmp_path)
    page = audit_html(report=report)
    assert font.name in page
    assert "WOFF2 が無い" not in page


def test_write_audit_writes_html():
    path = write_audit()
    text = path.read_text(encoding="utf-8")
    assert path.name == "index.html"
    assert path.parent.name == "audit"
    assert "律ゴシック UI 監査" in text
    assert "specimen" not in text
