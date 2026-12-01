"""律ゴシック UI の生成コマンド。"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from ritsu_ui_jp.build import build_all, license_body, license_header
from ritsu_ui_jp.config import BUILD, dist_dir, load_preset, load_recipe
from ritsu_ui_jp.fetch import fetch
from ritsu_ui_jp.inspect import inspect_sources
from ritsu_ui_jp.specimen import write_specimens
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
    build.add_argument("--preset", default=None)
    check = sub.add_parser("validate")
    check.add_argument("--dist", type=Path, default=None)
    check.add_argument("--preset", default=None)
    specimen = sub.add_parser("specimen")
    specimen.add_argument("--preset", default=None)
    sub.add_parser("package")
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
        recipe = load_preset(args.preset) if args.preset else None
        out = args.out or (dist_dir(args.preset) if args.preset else None)
        report = build_all(weights, out, recipe)
        print(json.dumps({item["style"]: item["sha256"] for item in report["faces"]}, indent=2))
    elif args.command == "validate":
        recipe = load_preset(args.preset) if args.preset else None
        report = validate(args.dist, recipe)
        print(json.dumps(report["counts"], ensure_ascii=False))
        for item in report["failed"]:
            print(f"FAIL {item['name']}: {item['detail']}")
        if report["failed"]:
            raise SystemExit(1)
    elif args.command == "specimen":
        print(write_specimens(args.preset))
    elif args.command == "package":
        _package()
    elif args.command == "repro":
        weights = None if args.weights == "all" else [int(item) for item in args.weights.split(",")]
        first = build_all(weights, BUILD / "repro-a")
        second = build_all(weights, BUILD / "repro-b")
        same = [
            a["sha256"] == b["sha256"]
            and [item["sha256"] for item in a["web_slices"]] == [item["sha256"] for item in b["web_slices"]]
            for a, b in zip(first["faces"], second["faces"], strict=True)
        ]
        same.append(first["web_css_sha256"] == second["web_css_sha256"])
        same.append(first["web_index_sha256"] == second["web_index_sha256"])
        print(json.dumps({"match": all(same), "hashes": [a["sha256"] for a in first["faces"]]}))
        if not all(same):
            raise SystemExit("クリーンビルド2回の TTF と Web 切片の SHA-256 が一致しません")


def _package() -> None:
    dist = dist_dir()
    dist.mkdir(parents=True, exist_ok=True)
    recipe = load_recipe()
    (dist / "OFL.txt").write_text(license_header(recipe) + license_body(recipe), encoding="utf-8")
    lines = []
    for path in sorted(item for item in dist.rglob("*") if item.is_file()):
        if path.name == "SHA256SUMS":
            continue
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        lines.append(f"{digest}  {path.relative_to(dist).as_posix()}")
    (dist / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(dist / "OFL.txt")


if __name__ == "__main__":
    main()
