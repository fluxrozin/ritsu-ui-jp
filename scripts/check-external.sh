#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")/.."

dist=${1:-dist}
tools=${RITSU_EXTERNAL_TOOLS:-build/external/fontbakery/bin}
report=${RITSU_EXTERNAL_REPORT:-build/external}
mkdir -p "$report"

ots_status=0
"$tools/python" - "$dist" "$report/ots.json" <<'PY' || ots_status=$?
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import ots

dist, report = map(Path, sys.argv[1:])
fonts = sorted(dist.glob("RitsuSansUIJP-*.ttf"))
web = sorted((dist / "web").glob("RitsuSansUIJP-*.woff2"))
if not fonts or not web:
    raise SystemExit("検査対象の TTF または WOFF2 がありません")
checks = []
for path in fonts + web:
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    result = ots.sanitize(str(path), "/dev/null", capture_output=True)
    checks.append({
        "file": path.relative_to(dist).as_posix(),
        "sha256": digest,
        "exit_code": result.returncode,
        "diagnostics": result.stderr.decode("utf-8", errors="replace").strip(),
    })
version = subprocess.check_output([ots.OTS_SANITIZE, "--version"], text=True, stderr=subprocess.STDOUT).strip()
failed = sum(check["exit_code"] != 0 for check in checks)
passed = len(checks) - failed
report.write_text(json.dumps(dict(version=version, passed=passed, failed=failed, checks=checks), indent=2) + "\n")
print(f"{version} PASS {passed} FAIL {failed}")
raise SystemExit(bool(failed))
PY

fontbakery_status=0
"$tools/fontbakery" check-universal \
  --jobs 4 \
  --configuration configs/fontbakery-ttf.toml \
  -x fontbakery_version -x fontdata_namecheck \
  --json "$report/fontbakery.json" "$dist"/RitsuSansUIJP-*.ttf || fontbakery_status=$?

# この2件は外部サービスを照会するため、ウェイト間で同時に送らない。
network_status=0
"$tools/fontbakery" check-universal \
  --jobs 1 \
  --configuration configs/fontbakery-ttf.toml \
  -c fontbakery_version -c fontdata_namecheck \
  --json "$report/fontbakery-network.json" "$dist"/RitsuSansUIJP-*.ttf || network_status=$?
(( ots_status == 0 && fontbakery_status == 0 && network_status == 0 ))
