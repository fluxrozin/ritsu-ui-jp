"""律ゴシック UI の生成コマンド。"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from ritsu_ui_jp.build import build_all
from ritsu_ui_jp.config import BUILD, LOCK_PATH, SOURCES, dist_dir, load_lock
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
    check = sub.add_parser("validate")
    check.add_argument("--dist", type=Path, default=None)
    sub.add_parser("specimen")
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
        report = build_all(weights, args.out)
        print(json.dumps({item["style"]: item["sha256"] for item in report["faces"]}, indent=2))
    elif args.command == "validate":
        report = validate(args.dist)
        print(json.dumps(report["counts"], ensure_ascii=False))
        for item in report["failed"]:
            print(f"FAIL {item['name']}: {item['detail']}")
    elif args.command == "specimen":
        print(write_specimens())
    elif args.command == "package":
        _package()
    elif args.command == "repro":
        weights = None if args.weights == "all" else [int(item) for item in args.weights.split(",")]
        first = build_all(weights, BUILD / "repro-a")
        second = build_all(weights, BUILD / "repro-b")
        same = [a["sha256"] == b["sha256"] for a, b in zip(first["faces"], second["faces"], strict=True)]
        print(json.dumps({"match": all(same), "hashes": [a["sha256"] for a in first["faces"]]}))
        if not all(same):
            raise SystemExit("クリーンビルド2回の SHA-256 が一致しません")


def _package() -> None:
    dist = dist_dir()
    dist.mkdir(parents=True, exist_ok=True)
    body = (SOURCES / "licenses/noto-cjk-LICENSE").read_text(encoding="utf-8")
    header = "\n".join(
        [
            "Copyright 2014-2021 Adobe (http://www.adobe.com/).",
            "Copyright 2025 The M+ FONTS Project Authors (https://github.com/coz-m/MPLUS_FONTS).",
            "Copyright 2022 The BIZ UDGothic Project Authors (https://github.com/googlefonts/morisawa-biz-ud-gothic).",
            "Copyright 2022 The Noto Project Authors (https://github.com/notofonts/latin-greek-cyrillic).",
            "Copyright 2022 The Noto Project Authors (https://github.com/notofonts/canadian-aboriginal).",
            "Copyright 2022 The Noto Project Authors (https://github.com/notofonts/thai).",
            "",
            "This modified font mixes Noto Sans JP, Noto Sans CJK JP, M PLUS U,",
            "a slashed zero from BIZ UDGothic, supplementary symbols from Noto Sans,",
            "U+141B from Noto Sans Canadian Aboriginal, and U+0E07 from Noto Sans Thai.",
            "",
        ]
    )
    (dist / "OFL.txt").write_text(header + body, encoding="utf-8")
    lines = []
    for path in sorted(dist.iterdir()):
        if path.is_file() and path.name != "SHA256SUMS":
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            lines.append(f"{digest}  {path.name}")
    (dist / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(dist / "OFL.txt")


if __name__ == "__main__":
    main()
