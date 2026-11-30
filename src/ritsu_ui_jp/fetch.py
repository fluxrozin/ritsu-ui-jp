"""ロックした公式素材の取得とハッシュ確認。"""

from __future__ import annotations

import hashlib
import urllib.request
import zipfile

from ritsu_ui_jp.config import SOURCES, load_lock


def fetch() -> None:
    lock = load_lock()
    for item in lock["file"]:
        path = SOURCES / item["path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            print(f"download {item['path']}", flush=True)
            request = urllib.request.Request(item["url"], headers={"User-Agent": "ritsu-ui-jp"})
            with urllib.request.urlopen(request, timeout=180) as response:
                path.write_bytes(response.read())
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != item["sha256"]:
            raise SystemExit(f"ハッシュ不一致: {item['path']} {digest}")
        print(f"ok {item['path']}")
    jp_zip = SOURCES / "upstream/noto/16_NotoSansJP.zip"
    cjk_zip = SOURCES / "upstream/noto/06_NotoSansCJKjp.zip"
    if not (SOURCES / "upstream/noto/jp/NotoSansJP-Regular.otf").exists():
        zipfile.ZipFile(jp_zip).extractall(SOURCES / "upstream/noto/jp")
    if not (SOURCES / "upstream/noto/cjkjp/NotoSansCJKjp-Regular.otf").exists():
        zipfile.ZipFile(cjk_zip).extractall(SOURCES / "upstream/noto/cjkjp")
