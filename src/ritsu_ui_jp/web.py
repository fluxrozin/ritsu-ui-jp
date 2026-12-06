"""TTF を文字を削らずに、unicode-range の WOFF2 へ割る。"""

from __future__ import annotations

import hashlib
import json
import logging
import multiprocessing
import os
import re
import shutil
from concurrent.futures import ProcessPoolExecutor
from io import BytesIO
from pathlib import Path

from fontTools.subset import Options, Subsetter
from fontTools.ttLib import TTFont

from ritsu_ui_jp.config import BUILD, DATA, FONT_TIMESTAMP

# data/web-slices.txt の行数。Google Fonts の japanese_default と同じ 120 枚。
PRIORITY_SLICES = 120
# 上の表に無い符号位置を、符号順でまとめる幅。稀な束の 223 字に合わせている。
EXTRA_BIN = 223

_SLICES: list[tuple[int, ...]] | None = None
_WORKER_BYTES: bytes | None = None
_RANGE = re.compile(r"U\+([0-9A-F]+)(?:-([0-9A-F]+))?")
_FACE = re.compile(
    r'font-weight:\s*(\d+);.*?src:\s*url\("([^"]+)"\).*?unicode-range:\s*([^;]+);',
    re.DOTALL,
)


def load_priority_slices() -> list[tuple[int, ...]]:
    """行順が index 0 から。末尾の行が仮名と約物。"""
    global _SLICES
    if _SLICES is not None:
        return _SLICES
    path = DATA / "web-slices.txt"
    if not path.is_file():
        raise SystemExit(f"Web の分割表がありません: {path}")
    groups: list[tuple[int, ...]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        text = line.strip()
        if not text or text.startswith("#"):
            continue
        groups.append(tuple(int(item) for item in text.split()))
    if len(groups) != PRIORITY_SLICES:
        raise SystemExit(f"Web の分割表は {PRIORITY_SLICES} 行である必要があります: {len(groups)}")
    _SLICES = groups
    return groups


def assign_slices(codes: set[int]) -> list[tuple[int, list[int]]]:
    """符号位置を、重ならない束へ割り当てる。空の束は返さない。"""
    groups = load_priority_slices()
    assigned: list[tuple[int, list[int]]] = []
    used: set[int] = set()
    for index, group in enumerate(groups):
        present = sorted(code for code in group if code in codes)
        if not present:
            continue
        assigned.append((index, present))
        used.update(present)
    extra = sorted(codes - used)
    for offset in range(0, len(extra), EXTRA_BIN):
        chunk = extra[offset : offset + EXTRA_BIN]
        assigned.append((PRIORITY_SLICES + offset // EXTRA_BIN, chunk))
    return assigned


def unicode_range(codes: list[int]) -> str:
    ordered = sorted(codes)
    if not ordered:
        return ""
    spans: list[tuple[int, int]] = []
    start = previous = ordered[0]
    for code in ordered[1:]:
        if code == previous + 1:
            previous = code
            continue
        spans.append((start, previous))
        start = previous = code
    spans.append((start, previous))
    parts = []
    for start, end in spans:
        if start == end:
            parts.append(f"U+{start:X}")
        else:
            parts.append(f"U+{start:X}-{end:X}")
    return ", ".join(parts)


def render_css(family: str, faces: list[dict], display: str = "swap") -> str:
    """faces は weight と slices（index、url または name、unicodes）を持つ。"""
    quoted = family.replace("\\", "\\\\").replace('"', r"\"")
    blocks = [
        "/* 律ゴシック UI の Web 用。文字は削っていない。ブラウザはページに出た束だけを読む。 */",
    ]
    for face in sorted(faces, key=lambda item: int(item["weight"])):
        for slice_info in sorted(face["slices"], key=lambda item: int(item["index"])):
            url = slice_info.get("url") or slice_info["name"]
            blocks.append(
                "@font-face {\n"
                f'  font-family: "{quoted}";\n'
                "  font-style: normal;\n"
                f"  font-weight: {int(face['weight'])};\n"
                f"  font-display: {display};\n"
                f'  src: url("{url}") format("woff2");\n'
                f"  unicode-range: {unicode_range(slice_info['unicodes'])};\n"
                "}"
            )
    return "\n".join(blocks) + "\n"


def parse_css(text: str) -> list[dict]:
    rules = []
    for weight, url, raw_range in _FACE.findall(text):
        rules.append(
            {
                "weight": int(weight),
                "file": url,
                "unicodes": _parse_range(raw_range),
            }
        )
    return rules


def parse_slice_name(name: str) -> tuple[str, int]:
    stem = name.removesuffix(".woff2")
    face, index = stem.split(".", 1)
    return face.split("-", 1)[1], int(index)


def publish_style_web(ttf_path: Path, out_dir: Path, workers: int | None = None) -> dict:
    """一つの TTF を web/ の WOFF2 へ割る。成功するまで古い切片は残す。"""
    style = ttf_path.stem.split("-", 1)[1]
    logging.getLogger("fontTools").setLevel(logging.ERROR)
    font = TTFont(ttf_path, lazy=True)
    try:
        weight = int(font["OS/2"].usWeightClass)
        codes = set(font.getBestCmap() or {})
    finally:
        font.close()
    assigned = assign_slices(codes)
    print(f"  web {style} {len(assigned)} 枚", flush=True)
    jobs = [tuple(unicodes) for _, unicodes in assigned]
    worker_count = max(1, min(workers if workers is not None else 4, os.cpu_count() or 1, len(jobs)))
    if worker_count == 1:
        data = ttf_path.read_bytes()
        blob_iter = (_subset_woff2(data, job) for job in jobs)
    else:
        context = multiprocessing.get_context("fork")
        pool = ProcessPoolExecutor(
            max_workers=worker_count,
            mp_context=context,
            initializer=_init_worker,
            initargs=(str(ttf_path),),
        )
        blob_iter = pool.map(_subset_job, jobs, chunksize=4)
    blobs = []
    total = len(jobs)
    try:
        for done, blob in enumerate(blob_iter, start=1):
            blobs.append(blob)
            if done % 40 == 0 or done == total:
                print(f"    {style} {done}/{total}", flush=True)
    finally:
        if worker_count != 1:
            pool.shutdown(wait=True, cancel_futures=True)
    tmp = BUILD / "tmp" / f"web-{style}"
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    records = []
    try:
        for (index, unicodes), blob in zip(assigned, blobs, strict=True):
            _expect_cmap(blob, unicodes, style, index)
            name = f"RitsuSansUIJP-{style}.{index}.woff2"
            (tmp / name).write_bytes(blob)
            records.append(
                {
                    "index": index,
                    "name": name,
                    "unicodes": unicodes,
                    "sha256": hashlib.sha256(blob).hexdigest(),
                    "cmap": len(unicodes),
                    "bytes": len(blob),
                }
            )
        web = out_dir / "web"
        web.mkdir(parents=True, exist_ok=True)
        for stale in web.glob(f"RitsuSansUIJP-{style}.*.woff2"):
            stale.unlink()
        for record in records:
            source = tmp / record["name"]
            dest = web / record["name"]
            source.replace(dest)
            record["file"] = str(dest)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    legacy = out_dir / f"RitsuSansUIJP-{style}.woff2"
    if legacy.is_file():
        legacy.unlink()
    return {"style": style, "weight": weight, "slices": records}


def finalize_web(out_dir: Path, family: str, built: list[dict]) -> dict:
    """できた面と、ディレクトリに残っている他の面から CSS と index.json を書く。"""
    web = out_dir / "web"
    by_style = {item["style"]: item for item in built}
    for style in sorted(_styles_on_disk(web) - set(by_style)):
        by_style[style] = _load_style(out_dir, style)
    faces = sorted(by_style.values(), key=lambda item: (int(item["weight"]), item["style"]))
    css_path = web / "RitsuSansUIJP.css"
    css_path.write_text(render_css(family, faces), encoding="utf-8")
    index = {
        item["style"]: {
            "weight": item["weight"],
            "slices": [
                {"index": slice_info["index"], "file": slice_info["name"], "unicodes": slice_info["unicodes"]}
                for slice_info in sorted(item["slices"], key=lambda slice_info: int(slice_info["index"]))
            ],
        }
        for item in faces
    }
    index_path = web / "index.json"
    index_path.write_text(json.dumps(index, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    return {
        "css": str(css_path),
        "css_sha256": _sha256(css_path),
        "index": str(index_path),
        "index_sha256": _sha256(index_path),
    }


def public_slices(face: dict) -> list[dict]:
    return [
        {key: slice_info[key] for key in ("index", "file", "sha256", "cmap", "bytes")}
        for slice_info in face["slices"]
    ]


def _styles_on_disk(web: Path) -> set[str]:
    found = set()
    if not web.is_dir():
        return found
    for path in web.glob("RitsuSansUIJP-*.*.woff2"):
        style, _index = parse_slice_name(path.name)
        found.add(style)
    return found


def _load_style(out_dir: Path, style: str) -> dict:
    web = out_dir / "web"
    slices = []
    weight = None
    for path in sorted(web.glob(f"RitsuSansUIJP-{style}.*.woff2"), key=lambda item: parse_slice_name(item.name)[1]):
        _style, index = parse_slice_name(path.name)
        font = TTFont(path, lazy=True)
        try:
            cmap = font.getBestCmap() or {}
            if weight is None:
                weight = int(font["OS/2"].usWeightClass)
        finally:
            font.close()
        slices.append(
            {
                "index": index,
                "name": path.name,
                "file": str(path),
                "unicodes": sorted(cmap),
                "sha256": _sha256(path),
                "cmap": len(cmap),
                "bytes": path.stat().st_size,
            }
        )
    if weight is None:
        raise SystemExit(f"Web の切片が読めません: {style}")
    return {"style": style, "weight": weight, "slices": slices}


def _expect_cmap(blob: bytes, unicodes: list[int], style: str, index: int) -> None:
    font = TTFont(BytesIO(blob), lazy=True)
    try:
        got = set(font.getBestCmap() or {})
    finally:
        font.close()
    if got != set(unicodes):
        raise SystemExit(f"切片の cmap が割当と違います: {style} {index}")


def _subset_woff2(ttf_bytes: bytes, unicodes: tuple[int, ...]) -> bytes:
    logging.getLogger("fontTools").setLevel(logging.ERROR)
    font = TTFont(BytesIO(ttf_bytes))
    font.recalcTimestamp = False
    subsetter = Subsetter(options=_subset_options())
    subsetter.populate(unicodes=unicodes)
    subsetter.subset(font)
    font["head"].created = FONT_TIMESTAMP
    font["head"].modified = FONT_TIMESTAMP
    font["head"].checkSumAdjustment = 0
    font.flavor = "woff2"
    font.recalcTimestamp = False
    buffer = BytesIO()
    font.save(buffer)
    font.close()
    return buffer.getvalue()


def _subset_options() -> Options:
    options = Options()
    options.layout_features = ["*"]
    options.name_languages = ["*"]
    options.bidi_closure = False
    options.hinting = False
    options.recalc_timestamp = False
    options.retain_all_variation_sequences = True
    return options


def _init_worker(path: str) -> None:
    global _WORKER_BYTES
    logging.getLogger("fontTools").setLevel(logging.ERROR)
    _WORKER_BYTES = Path(path).read_bytes()


def _subset_job(unicodes: tuple[int, ...]) -> bytes:
    if _WORKER_BYTES is None:
        raise RuntimeError("分割プロセスに TTF が渡っていません")
    return _subset_woff2(_WORKER_BYTES, unicodes)


def _parse_range(text: str) -> set[int]:
    found: set[int] = set()
    for start, end in _RANGE.findall(text):
        first = int(start, 16)
        last = first if not end else int(end, 16)
        found.update(range(first, last + 1))
    return found


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    digest.update(path.read_bytes())
    return digest.hexdigest()
