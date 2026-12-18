"""Volumes: every `volume_size` recipes (default 100, set in config.json) close into a frozen volume.

data/volumes.json holds only closed volumes. A closed volume keeps its exact recipe list,
title, foreword and PDF forever, so later additions never change a book that was printed.
Recipes after the last closed volume make up the open "in progress" volume.
"""
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import CONFIG, VOLUMES_FILE, load_json, load_recipes, save_json  # noqa: E402

SIZE = int(CONFIG.get("volume_size", 100))


def _date_range(recipes):
    def fmt(r):
        return datetime.fromisoformat(r["added_at"]).strftime("%B %Y")
    a, b = fmt(recipes[0]), fmt(recipes[-1])
    return a if a == b else f"between {a} and {b}"


def state():
    """Returns (closed_volumes, open_volume_dict)."""
    closed = load_json(VOLUMES_FILE, [])
    recipes = load_recipes()
    used = {rid for v in closed for rid in v["recipe_ids"]}
    remaining = [r for r in recipes if r["id"] not in used]
    open_vol = {
        "number": len(closed) + 1,
        "title": "",
        "subtitle": "",
        "foreword": "",
        "recipe_ids": [r["id"] for r in remaining],
        "frozen": False,
    }
    return closed, open_vol


def update():
    """Close as many full volumes as are ready. Safe to run every time."""
    import ai
    closed = load_json(VOLUMES_FILE, [])
    by_id = {r["id"]: r for r in load_recipes()}
    while True:
        used = {rid for v in closed for rid in v["recipe_ids"]}
        remaining = [r for r in sorted(by_id.values(), key=lambda r: r["seq"]) if r["id"] not in used]
        if len(remaining) < SIZE:
            break
        batch = remaining[:SIZE]
        number = len(closed) + 1
        print(f"Closing Volume {number} ({len(batch)} recipes)")
        intro = ai.write_volume_intro(number, batch, [v["title"] for v in closed], _date_range(batch))
        closed.append({
            "number": number,
            "title": intro["title"].strip(),
            "subtitle": intro["subtitle"].strip(),
            "foreword": intro["foreword"].strip(),
            "recipe_ids": [r["id"] for r in batch],
            "closed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "frozen": True,
            "pdf": f"pdf/volume-{number}.pdf",
        })
        save_json(VOLUMES_FILE, closed)


if __name__ == "__main__":
    update()
