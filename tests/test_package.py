import hashlib
from zipfile import ZipFile

import pytest

from ritsu_ui_jp.__main__ import _write_package


def test_package_uses_verified_members_and_rejects_changed_bytes(tmp_path):
    dist = tmp_path / "dist"
    web = dist / "web"
    web.mkdir(parents=True)
    files = {
        "RitsuSansUIJP-Regular.ttf": b"ttf",
        "web/RitsuSansUIJP-Regular.0.woff2": b"woff2",
        "web/RitsuSansUIJP.css": b"css",
        "web/index.json": b'{"Regular":{"slices":[{"file":"RitsuSansUIJP-Regular.0.woff2"}]}}',
        "web/obsolete.woff2": b"old",
        "old.ttf": b"old",
    }
    for name, content in files.items():
        (dist / name).write_bytes(content)
    hashes = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
    manifest = {
        "web_css_sha256": hashes["web/RitsuSansUIJP.css"],
        "web_index_sha256": hashes["web/index.json"],
        "faces": [{"style": "Regular", "sha256": hashes["RitsuSansUIJP-Regular.ttf"], "web_slices": [
            {"index": 0, "sha256": hashes["web/RitsuSansUIJP-Regular.0.woff2"]},
        ]}],
    }
    archive = tmp_path / "candidate.zip"
    _write_package(dist, archive, "copyright and license", manifest)
    with ZipFile(archive) as package:
        members = set(package.namelist())
        assert members == {
            "RitsuSansUIJP-Regular.ttf", "web/RitsuSansUIJP-Regular.0.woff2",
            "web/RitsuSansUIJP.css", "web/index.json", "OFL.txt", "README.md",
            "LICENSE", "web/web-slices.LICENSE", "SHA256SUMS",
        }
        for line in package.read("SHA256SUMS").decode().splitlines():
            digest, name = line.split("  ", 1)
            assert hashlib.sha256(package.read(name)).hexdigest() == digest
            members.remove(name)
        assert members == {"SHA256SUMS"}
    original = archive.read_bytes()
    (dist / "RitsuSansUIJP-Regular.ttf").write_bytes(b"changed after validation")
    with pytest.raises(SystemExit, match="SHA-256"):
        _write_package(dist, archive, "copyright and license", manifest)
    assert archive.read_bytes() == original
