#!/usr/bin/env python3
"""Rewrite the foreword of closed volumes whose contents changed (keeps the title), and
delete their PDFs so the next build re-renders them.

    python scripts/refresh_volume.py 2 3
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import DOCS, VOLUMES_FILE, load_json, load_recipes, save_json  # noqa: E402
import ai  # noqa: E402
from volumes import _date_range  # noqa: E402


def main(numbers):
    vols = load_json(VOLUMES_FILE, [])
    by_id = {r["id"]: r for r in load_recipes()}
    for v in vols:
        if v["number"] not in numbers:
            continue
        recipes = [by_id[i] for i in v["recipe_ids"] if i in by_id]
        earlier = [x["title"] for x in vols if x["number"] < v["number"]]
        intro = ai.write_volume_intro(v["number"], recipes, earlier, _date_range(recipes), keep_title=v["title"])
        v["subtitle"] = intro["subtitle"].strip()
        v["foreword"] = intro["foreword"].strip()
        pdf = DOCS / v["pdf"]
        if pdf.exists():
            pdf.unlink()
        print(f"Refreshed foreword for Volume {v['number']}: {v['title']}")
    save_json(VOLUMES_FILE, vols)


if __name__ == "__main__":
    main({int(a) for a in sys.argv[1:] if a.strip().isdigit()})
