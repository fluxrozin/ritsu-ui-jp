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


def active_preset_id() -> str:
    with RECIPE_PATH.open("rb") as handle:
        return str(tomllib.load(handle)["active"])


def load_preset(preset_id: str) -> dict:
    path = CONFIG / "presets" / f"{preset_id}.toml"
    if not path.is_file():
        raise SystemExit(f"プリセットがありません: {preset_id}")
    with path.open("rb") as handle:
        recipe = tomllib.load(handle)
    recipe["id"] = str(preset_id)
    return recipe


def load_recipe() -> dict:
    return load_preset(active_preset_id())


def dist_dir(preset_id: str | None = None) -> Path:
    return ROOT / "dist" / "presets" / (preset_id or active_preset_id())


def load_lock() -> dict:
    with LOCK_PATH.open("rb") as handle:
        return tomllib.load(handle)


def weight_specs(recipe: dict) -> list[dict[str, object]]:
    """プリセットのスタイル名と、name ID 1 をファミリー名のままにする面。"""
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
        raise SystemExit(f"プリセット {recipe['id']} のウェイト {listed} にスタイル名がありません")
    return found
