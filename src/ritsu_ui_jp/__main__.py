"""律ゴシック UI の生成コマンド。"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from ritsu_ui_jp.build import build_all, license_body, license_header
from ritsu_ui_jp.config import BUILD, DATA, ROOT, build_report_path, dist_dir, load_recipe
from ritsu_ui_jp.fetch import fetch
from ritsu_ui_jp.inspect import inspect_sources
from ritsu_ui_jp.audit import write_audit
from ritsu_ui_jp.validate import validate


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="ritsu-ui-jp")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("fetch")
    sub.add_parser("inspect")
    sub.add_parser("plan")
    build = sub.add_parser("build")
    build.add_argument("--weights", default="all")
    build.add_argument("--out", type=Path, default=None)
    check = sub.add_parser("validate")
    check.add_argument("--dist", type=Path, default=None)
    sub.add_parser("audit")
    package = sub.add_parser("package")
    package.add_argument("--dist", type=Path, default=None)
    package.add_argument("--out", type=Path, default=None)
    repeat = sub.add_parser("repro")
    repeat.add_argument("--weights", default="all")
    args = parser.parse_args(argv)
    if args.command == "fetch":
        fetch()
    elif args.command == "inspect":
        path = inspect_sources()
        print(path)
    elif args.command == "plan":
        from ritsu_ui_jp.build import make_plan, _public_plan, _write_json

        _write_json(BUILD / "plan.json", _public_plan(make_plan()))
        print(BUILD / "plan.json")
    elif args.command == "build":
        weights = None if args.weights == "all" else [int(item) for item in args.weights.split(",")]
        report = build_all(weights, args.out)
        print(json.dumps({item["style"]: item["sha256"] for item in report["faces"]}, indent=2))
    elif args.command == "validate":
        report = validate(args.dist)
        print(json.dumps(report["counts"], ensure_ascii=False))
        for item in report["failed"]:
            print(f"FAIL {item['name']}: {item['detail']}")
        if report["failed"]:
            raise SystemExit(1)
    elif args.command == "audit":
        print(write_audit())
    elif args.command == "package":
        _package(args.dist, args.out)
    elif args.command == "repro":
        weights = None if args.weights == "all" else [int(item) for item in args.weights.split(",")]
        BUILD.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=BUILD, prefix="repro-") as workspace:
            first, second = Path(workspace) / "a", Path(workspace) / "b"
            report = build_all(weights, first)
            build_all(weights, second)
            first_hashes = _font_hashes(first)
            second_hashes = _font_hashes(second)
        different = sorted(name for name in first_hashes.keys() | second_hashes.keys()
                           if first_hashes.get(name) != second_hashes.get(name))
        print(json.dumps({"match": not different, "files": len(first_hashes),
                          "hashes": [face["sha256"] for face in report["faces"]],
                          "differences": different}))
        if different:
            raise SystemExit("クリーンビルド2回の TTF と Web 切片の SHA-256 が一致しません")


def _font_hashes(dist: Path) -> dict[str, str]:
    web = dist / "web"
    paths = [*dist.glob("*.ttf"), *web.glob("*.woff2"), web / "RitsuSansUIJP.css", web / "index.json"]
    hashes = {}
    for path in sorted(paths):
        with path.open("rb") as stream:
            hashes[path.relative_to(dist).as_posix()] = hashlib.file_digest(stream, "sha256").hexdigest()
    return hashes


def _package(dist: Path | None = None, output: Path | None = None) -> None:
    dist = dist or dist_dir()
    manifest_path = build_report_path(dist)
    if not manifest_path.is_file():
        raise SystemExit("build.json がありません。先に全ウェイトをビルドしてください。")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    report = validate(dist, build_report=manifest)
    if report["failed"]:
        raise SystemExit("内部検査に失敗しました。試作 ZIP を作成できません。")
    recipe = load_recipe()
    output = output or BUILD / "RitsuSansUIJP-candidate.zip"
    output.parent.mkdir(parents=True, exist_ok=True)
    _write_package(dist, output, license_header(recipe) + license_body(recipe), manifest)
    print(output)


def _write_package(dist: Path, output: Path, ofl: str, manifest: dict) -> None:
    hashes = {
        "web/RitsuSansUIJP.css": manifest["web_css_sha256"],
        "web/index.json": manifest["web_index_sha256"],
    }
    for face in manifest["faces"]:
        stem = f"RitsuSansUIJP-{face['style']}"
        hashes[f"{stem}.ttf"] = face["sha256"]
        for item in face["web_slices"]:
            hashes[f"web/{stem}.{int(item['index'])}.woff2"] = item["sha256"]
    files = {name: dist / name for name in hashes}
    files["README.md"] = ROOT / "docs/distribution-readme.md"
    files["LICENSE"] = ROOT / "LICENSE"
    files["web/web-slices.LICENSE"] = DATA / "web-slices.LICENSE"

    with NamedTemporaryFile(dir=output.parent, delete_on_close=False) as temporary:
        with ZipFile(temporary, "w") as archive:
            sums = []
            for name in sorted(files.keys() | {"OFL.txt"}):
                data = ofl.encode("utf-8") if name == "OFL.txt" else files[name].read_bytes()
                digest = hashlib.sha256(data).hexdigest()
                if name in hashes and digest != hashes[name]:
                    raise SystemExit(f"検査時の SHA-256 と一致しません: {name}")
                archive.writestr(ZipInfo(name), data, compress_type=ZIP_DEFLATED)
                sums.append(f"{digest}  {name}\n")
            archive.writestr(ZipInfo("SHA256SUMS"), "".join(sums), compress_type=ZIP_DEFLATED)
        temporary.flush()
        Path(temporary.name).replace(output)


if __name__ == "__main__":
    main()
