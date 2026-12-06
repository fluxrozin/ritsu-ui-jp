"""ロックした公式素材の取得とハッシュ確認。"""

from __future__ import annotations

import hashlib
import shutil
import urllib.request
import zipfile
from pathlib import Path
from tempfile import NamedTemporaryFile

from ritsu_ui_jp.config import SOURCES, load_lock


def fetch() -> None:
    lock = load_lock()
    for item in lock["file"]:
        path = SOURCES / item["path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            print(f"download {item['path']}", flush=True)
            request = urllib.request.Request(item["url"], headers={"User-Agent": "ritsu-ui-jp"})
            with NamedTemporaryFile(dir=path.parent, delete_on_close=False) as temporary:
                with urllib.request.urlopen(request, timeout=180) as response:
                    shutil.copyfileobj(response, temporary)
                temporary.seek(0)
                _check_hash(temporary, item)
                Path(temporary.name).replace(path)
        else:
            with path.open("rb") as stream:
                _check_hash(stream, item)
        print(f"ok {item['path']}")
    jp_zip = SOURCES / "upstream/noto/16_NotoSansJP.zip"
    cjk_zip = SOURCES / "upstream/noto/06_NotoSansCJKjp.zip"
    if not (SOURCES / "upstream/noto/jp/NotoSansJP-Regular.otf").exists():
        zipfile.ZipFile(jp_zip).extractall(SOURCES / "upstream/noto/jp")
    if not (SOURCES / "upstream/noto/cjkjp/NotoSansCJKjp-Regular.otf").exists():
        zipfile.ZipFile(cjk_zip).extractall(SOURCES / "upstream/noto/cjkjp")
    glow_zip = SOURCES / "upstream/glow/GlowSansJ-Condensed-v0.93.zip"
    glow_dir = SOURCES / "upstream/glow/j-condensed"
    glow_names = (
        "GlowSansJ-Condensed-ExtraLight.otf",
        "GlowSansJ-Condensed-Light.otf",
        "GlowSansJ-Condensed-Regular.otf",
        "GlowSansJ-Condensed-Book.otf",
        "GlowSansJ-Condensed-Medium.otf",
        "GlowSansJ-Condensed-Bold.otf",
        "GlowSansJ-Condensed-ExtraBold.otf",
    )
    if glow_zip.exists() and any(not (glow_dir / name).exists() for name in glow_names):
        glow_dir.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(glow_zip) as archive:
            for name in glow_names:
                target = glow_dir / name
                if not target.exists():
                    target.write_bytes(archive.read(name))


def _check_hash(stream, item: dict) -> None:
    digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if digest != item["sha256"]:
        raise SystemExit(f"ハッシュ不一致: {item['path']} {digest}")
