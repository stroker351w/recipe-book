#!/usr/bin/env python3
"""Render data/ into the static site in docs/ (what GitHub Pages serves)."""
import shutil
import sys
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

sys.path.insert(0, str(Path(__file__).parent))
from common import (CATEGORIES, CONFIG, DOCS, FAILED_FILE, category_slug,  # noqa: E402
                    load_json, load_recipes)
import volumes  # noqa: E402

TEMPLATES = Path(__file__).parent / "templates"
PER_PAGE = 24


def total_time(r):
    def mins(s):
        import re
        s = (s or "").lower()
        h = re.search(r"(\d+(?:\.\d+)?)\s*h", s)
        m = re.search(r"(\d+)\s*m", s)
        return int(float(h.group(1)) * 60 if h else 0) + int(m.group(1) if m else 0)
    t = mins(r.get("prep_time")) + mins(r.get("cook_time"))
    if not t:
        return ""
    return f"{t // 60} hr {t % 60} min".replace(" 0 min", "") if t >= 60 else f"{t} min"


def enrich(recipes, closed, open_vol):
    vol_of = {rid: v["number"] for v in closed + [open_vol] for rid in v["recipe_ids"]}
    for r in recipes:
        r["category_slug"] = category_slug(r["category"])
        r["total_time"] = total_time(r)
        r["volume"] = vol_of.get(r["id"], "")
        r["ingredient_text"] = " ".join(i for s in r["ingredients"] for i in s["items"])
    return recipes


def build():
    env = Environment(loader=FileSystemLoader(TEMPLATES), autoescape=select_autoescape(["j2"]))
    closed, open_vol = volumes.state()
    recipes = enrich(load_recipes(), closed, open_vol)
    newest = list(reversed(recipes))
    common = dict(site_title=CONFIG["site_title"], recipe_count=len(recipes))

    def write(path, template, root, **ctx):
        out = DOCS / path
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(env.get_template(template).render(root=root, **common, **ctx))

    cats = []
    for name in CATEGORIES:
        items = sorted([r for r in recipes if r["category"] == name], key=lambda r: r["title"].lower())
        cats.append({"name": name, "slug": category_slug(name), "count": len(items), "recipes": items})

    # Clean out pages for recipes/categories that no longer exist.
    for d in ("recipe", "category"):
        shutil.rmtree(DOCS / d, ignore_errors=True)

    write("index.html", "index.html.j2", "", categories=cats, latest=newest[:12],
          failed=list(reversed(load_json(FAILED_FILE, [])))[:10],
          submit_url=CONFIG.get("submit_url", ""), people=CONFIG["people"])
    write("all.html", "all.html.j2", "", page_title="All recipes", categories=cats)

    for c in cats:
        if not c["count"]:
            continue
        pages = (c["count"] + PER_PAGE - 1) // PER_PAGE
        for p in range(1, pages + 1):
            write(f"category/{c['slug']}{'' if p == 1 else '-' + str(p)}.html", "category.html.j2", "../",
                  page_title=c["name"], category=c["name"], slug=c["slug"], total=c["count"],
                  recipes=c["recipes"][(p - 1) * PER_PAGE:p * PER_PAGE], page=p, pages=pages)

    for r in recipes:
        write(f"recipe/{r['id']}.html", "recipe.html.j2", "../", page_title=r["title"], r=r)

    vols = [dict(v) for v in closed]
    if open_vol["recipe_ids"]:
        vols.append(dict(open_vol, pdf=f"pdf/volume-{open_vol['number']}-draft.pdf"))
    for v in vols:
        v["pdf_exists"] = v.get("frozen", False) and (DOCS / v["pdf"]).exists()
    write("volumes.html", "volumes.html.j2", "", page_title="Volumes", volumes=list(reversed(vols)),
          size=volumes.SIZE)

    shutil.copy(TEMPLATES / "style.css", DOCS / "style.css")
    print(f"Built site: {len(recipes)} recipes, {len(closed)} closed volume(s)")


if __name__ == "__main__":
    build()
