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

# ソースに静的マスターがあるウェイト。200 と 800 は外挿しない。
WEIGHTS: tuple[dict[str, object], ...] = (
    {"class": 100, "style": "Thin", "file": "Thin", "ribbi": False},
    {"class": 300, "style": "Light", "file": "Light", "ribbi": False},
    {"class": 350, "style": "DemiLight", "file": "DemiLight", "ribbi": False},
    {"class": 400, "style": "Regular", "file": "Regular", "ribbi": True},
    {"class": 500, "style": "Medium", "file": "Medium", "ribbi": False},
    {"class": 700, "style": "Bold", "file": "Bold", "ribbi": True},
    {"class": 900, "style": "Black", "file": "Black", "ribbi": False},
)


def active_preset_id() -> str:
    with RECIPE_PATH.open("rb") as handle:
        return str(tomllib.load(handle)["active"])


def load_recipe() -> dict:
    preset = active_preset_id()
    path = CONFIG / "presets" / f"{preset}.toml"
    with path.open("rb") as handle:
        recipe = tomllib.load(handle)
    recipe["id"] = preset
    return recipe


def dist_dir() -> Path:
    return ROOT / "dist" / "presets" / active_preset_id()


def load_lock() -> dict:
    with LOCK_PATH.open("rb") as handle:
        return tomllib.load(handle)


def weight_by_class(weight_class: int) -> dict[str, object]:
    for item in WEIGHTS:
        if item["class"] == weight_class:
            return item
    raise KeyError(weight_class)
