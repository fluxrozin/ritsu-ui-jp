import hashlib
import io
import json

import pytest

from ritsu_ui_jp import __main__ as cli, build, fetch, validate


def test_build_writes_manifest_for_each_output(tmp_path, monkeypatch):
    monkeypatch.setattr(build, "_verify_sources", lambda *args: None)
    monkeypatch.setattr(build, "make_plan", lambda recipe: {
        "required": set(), "missing": [], "differential": set(), "han_count": 0,
        "mandatory_count": 0, "add_list": [], "non_han": set(), "corpus": set(),
    })

    def make_face(recipe, plan, spec, out):
        style = spec["style"]
        font = out / f"RitsuSansUIJP-{style}.ttf"
        font.write_text(style)
        return {"style": style, "sha256": hashlib.sha256(style.encode()).hexdigest(),
                "web_slices": [], "web_face": {"style": style, "weight": spec["class"], "slices": []}}

    monkeypatch.setattr(build, "build_face", make_face)
    first, second = tmp_path / "first", tmp_path / "second"
    for weight, out in ((400, first), (700, second)):
        (out / "web").mkdir(parents=True)
        build.build_all([weight], out)

    for out, style in ((first, "Regular"), (second, "Bold")):
        report = json.loads((out / "build.json").read_text())
        assert [face["style"] for face in report["faces"]] == [style]
        assert validate._artifact_check(list(out.glob("*.ttf")))["status"] == "PASS"


@pytest.mark.parametrize("change_slice", [False, True])
def test_repro_builds_into_fresh_directories_and_compares_web_bytes(tmp_path, monkeypatch, capsys, change_slice):
    monkeypatch.setattr(cli, "BUILD", tmp_path)
    for name in ("repro-a", "repro-b"):
        old = tmp_path / name
        old.mkdir()
        (old / "stale").touch()
    output_dirs = []

    def make_output(weights, out):
        assert not out.exists() or not list(out.iterdir())
        output_dirs.append(out)
        (out / "web").mkdir(parents=True)
        (out / "RitsuSansUIJP-Regular.ttf").write_bytes(b"regular")
        (out / "web/RitsuSansUIJP-Regular.0.woff2").write_bytes(bytes([len(output_dirs) if change_slice else 1]))
        for name in ("RitsuSansUIJP.css", "index.json"):
            (out / "web" / name).touch()
        return {"faces": [{"sha256": "same", "web_slices": []}],
                "web_css_sha256": "same", "web_index_sha256": "same"}

    monkeypatch.setattr(cli, "build_all", make_output)
    if change_slice:
        with pytest.raises(SystemExit, match="SHA-256"):
            cli.main(["repro", "--weights", "400"])
    else:
        cli.main(["repro", "--weights", "400"])
    assert output_dirs[0] != output_dirs[1]
    result = json.loads(capsys.readouterr().out)
    assert result["match"] is not change_slice
    assert result["files"] == 4
    assert result["differences"] == (["web/RitsuSansUIJP-Regular.0.woff2"] if change_slice else [])
    assert all((tmp_path / name / "stale").is_file() for name in ("repro-a", "repro-b"))


def test_fetch_does_not_keep_bytes_that_fail_the_lock_hash(tmp_path, monkeypatch):
    monkeypatch.setattr(fetch, "SOURCES", tmp_path)
    monkeypatch.setattr(fetch, "load_lock", lambda: {"file": [{
        "path": "material.otf", "url": "https://example.com/material.otf",
        "sha256": hashlib.sha256(b"expected").hexdigest(),
    }]})
    monkeypatch.setattr(fetch.urllib.request, "urlopen", lambda *args, **kwargs: io.BytesIO(b"truncated"))

    with pytest.raises(SystemExit, match="ハッシュ不一致"):
        fetch.fetch()

    assert list(tmp_path.iterdir()) == []
