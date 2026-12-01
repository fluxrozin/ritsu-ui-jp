"""パス、レシピ、素材ロック。"""

from __future__ import annotations

import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "configs"
SOURCES = ROOT / "sources"
BUILD = ROOT / "build"
DATA = ROOT / "data"
SPECIMENS = ROOT / "specimens"

RECIPE_PATH = CONFIG / "recipe.toml"
LOCK_PATH = CONFIG / "sources.lock.toml"


def load_recipe() -> dict:
    with RECIPE_PATH.open("rb") as handle:
        return tomllib.load(handle)


def dist_dir() -> Path:
    return ROOT / "dist"


def load_lock() -> dict:
    with LOCK_PATH.open("rb") as handle:
        return tomllib.load(handle)


def weight_specs(recipe: dict) -> list[dict[str, object]]:
    """スタイル名と、name ID 1 をファミリー名のままにする面。"""
    styles = recipe["weights"]["style"]
    ribbi = recipe["weights"]["ribbi"]
    found = []
    for key, style in styles.items():
        klass = int(key)
        found.append(
            {
                "class": klass,
                "style": str(style),
                "file": str(style),
                "ribbi": bool(ribbi.get(key, ribbi.get(klass, False))),
            }
        )
    found.sort(key=lambda item: int(item["class"]))
    present = {int(item) for item in recipe["weights"]["present"]}
    missing = present - {int(item["class"]) for item in found}
    if missing:
        listed = ", ".join(str(item) for item in sorted(missing))
        raise SystemExit(f"ウェイト {listed} にスタイル名がありません")
    return found
