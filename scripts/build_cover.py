#!/usr/bin/env python3
"""One-piece hardcover (casewrap) cover for a closed volume: back + spine + front, as one PDF.

    python scripts/build_cover.py 1 2                 # sizes from Lulu's spine table and page count
    python scripts/build_cover.py 1 --width 19.4 --height 12.75 --spine 0.813

Lulu makes an exact cover template once the interior PDF is uploaded. If its numbers differ
from the estimate here, pass them with --width/--height/--spine and rebuild.
"""
import argparse
import sys
from html import escape
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import CATEGORIES, CONFIG, DOCS, VOLUMES_FILE, load_json, load_recipes  # noqa: E402

TRIM_W, TRIM_H = 8.5, 11.0
WRAP = 0.875  # casewrap: 0.75 in wrap around the boards + 0.125 in bleed on each outer edge (Lulu)

# Lulu hardcover spine table (Lulu Book Creation Guide): (max pages, spine inches)
SPINE_TABLE = [(84, 0.25), (140, 0.5), (168, 0.625), (194, 0.688), (222, 0.75), (250, 0.813),
               (278, 0.875), (306, 0.938), (334, 1.0), (360, 1.063), (388, 1.125), (416, 1.188),
               (444, 1.25), (472, 1.313), (500, 1.375), (528, 1.438), (556, 1.5), (582, 1.563),
               (610, 1.625), (638, 1.688), (666, 1.75), (694, 1.813), (722, 1.875), (750, 1.938),
               (778, 2.0), (799, 2.063), (800, 2.125)]


def spine_for(pages):
    for max_pages, inches in SPINE_TABLE:
        if pages <= max_pages:
            return inches
    raise ValueError("Over Lulu's 800-page hardcover limit")


def page_count(pdf):
    from pypdf import PdfReader
    return len(PdfReader(str(pdf)).pages)


def pick_photos(recipes, n=9):
    """Best-scored covers first, spread across categories."""
    ranked = sorted(recipes, key=lambda r: -(r.get("cover_score") or 5))
    ranked = [r for r in ranked if (r.get("cover_score") or 5) >= 6] or ranked
    chosen, used = [], set()
    for r in ranked:  # one per category first
        if r["category"] not in used:
            chosen.append(r)
            used.add(r["category"])
        if len(chosen) == n:
            return chosen
    for r in ranked:
        if r not in chosen:
            chosen.append(r)
        if len(chosen) == n:
            break
    return chosen


def cover_html(vol, recipes, W, H, spine):
    root = DOCS.as_uri()
    back_x = WRAP
    spine_x = WRAP + TRIM_W
    front_x = spine_x + spine
    top = WRAP
    # Artwork positions below were laid out for a 0.75 in wrap; keep them centred on the boards.
    photos = pick_photos(recipes, 13)
    tile, gap = 2.13, 0.15
    grid_w = 3 * tile + 2 * gap
    gx = front_x + (TRIM_W - grid_w) / 2
    gy = top + 3.35
    tiles = "".join(
        f"<img src='{root}/{r['cover']}' style='left:{gx + (i % 3) * (tile + gap):.3f}in;"
        f"top:{gy + (i // 3) * (tile + gap):.3f}in;width:{tile}in;height:{tile}in'>"
        for i, r in enumerate(photos[:9]))
    back_photos = photos[9:13]
    bt = 1.75
    bx = back_x + (TRIM_W - (4 * bt + 3 * 0.12)) / 2
    back_tiles = "".join(
        f"<img src='{root}/{r['cover']}' style='left:{bx + i * (bt + 0.12):.3f}in;top:{top + 6.9:.3f}in;"
        f"width:{bt}in;height:{bt}in'>" for i, r in enumerate(back_photos))
    para = (vol.get("foreword") or "").split("\n\n")[0].strip()
    if len(para) > 520:
        para = para[:520].rsplit(" ", 1)[0] + "…"
    cats = sorted({r["category"] for r in recipes}, key=CATEGORIES.index)
    site = CONFIG["site_url"].rstrip("/") + "/volumes.html"
    import qrcode
    import qrcode.image.svg
    qr_path = Path(DOCS / "pdf" / f".qr-volume-{vol['number']}.svg")
    qrcode.make(site, image_factory=qrcode.image.svg.SvgPathImage, border=1).save(str(qr_path))
    spine_text = f"{escape(CONFIG['site_title'])}  ·  Volume {vol['number']}  ·  {escape(vol['title'])}"
    spine_font = min(15, spine * 72 * 0.42)
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><style>
@import url('https://fonts.googleapis.com/css2?family=Fraunces:opsz,wght@9..144,400;9..144,600;9..144,700&family=Inter:wght@400;500;600&display=swap');
@page {{ size: {W:.3f}in {H:.3f}in; margin: 0; }}
html, body {{ margin: 0; }}
body {{ width: {W:.3f}in; height: {H:.3f}in; position: relative; background: #f6efe4; color: #2b2420;
        font-family: Inter, Helvetica, sans-serif; }}
img {{ position: absolute; object-fit: cover; border-radius: 0.06in; }}
.abs {{ position: absolute; }}
.spine {{ left: {spine_x:.3f}in; top: 0; width: {spine:.3f}in; height: {H:.3f}in; background: #b5532c; }}
.spine-text {{ position: absolute; left: {spine_x + spine / 2:.3f}in; top: {H / 2:.3f}in; width: {TRIM_H - 1.6:.3f}in;
        transform: translate(-50%, -50%) rotate(90deg); text-align: center; white-space: nowrap;
        color: #fff8ef; font: 600 {spine_font:.1f}pt Fraunces, Georgia, serif; letter-spacing: .02em; }}
.f-book {{ left: {front_x:.3f}in; width: {TRIM_W}in; top: {top + 0.95:.3f}in; text-align: center;
        font: 600 11pt Inter; letter-spacing: .28em; text-transform: uppercase; color: #b5532c; }}
.f-vol {{ left: {front_x:.3f}in; width: {TRIM_W}in; top: {top + 1.4:.3f}in; text-align: center;
        font: 600 15pt Inter; letter-spacing: .2em; text-transform: uppercase; color: #7a6d63; }}
.f-title {{ left: {front_x + 0.9:.3f}in; width: {TRIM_W - 1.8:.3f}in; top: {top + 1.85:.3f}in; text-align: center;
        font: 700 34pt/1.05 Fraunces, Georgia, serif; }}
.b-sub {{ left: {back_x + 1.0:.3f}in; width: {TRIM_W - 2.0:.3f}in; top: {top + 1.1:.3f}in;
        font: 600 18pt/1.2 Fraunces, Georgia, serif; }}
.b-para {{ left: {back_x + 1.0:.3f}in; width: {TRIM_W - 2.0:.3f}in; top: {top + 1.95:.3f}in;
        font: 11.5pt/1.6 Fraunces, Georgia, serif; color: #4a3f38; }}
.b-cats {{ left: {back_x + 1.0:.3f}in; width: {TRIM_W - 2.0:.3f}in; top: {top + 5.6:.3f}in;
        font: 9pt/1.6 Inter; color: #7a6d63; }}
.b-qr {{ left: {back_x + 1.0:.3f}in; top: {top + 9.0:.3f}in; width: 0.9in; height: 0.9in; border-radius: 0; }}
.b-qrtext {{ left: {back_x + 2.05:.3f}in; top: {top + 9.2:.3f}in; font: 9pt/1.5 Inter; color: #7a6d63; }}
</style></head><body>
<div class="abs spine"></div>
<div class="spine-text">{spine_text}</div>
<div class="abs f-book">{escape(CONFIG['site_title'])}</div>
<div class="abs f-vol">Volume {vol['number']}</div>
<div class="abs f-title">{escape(vol['title'])}</div>
{tiles}
<div class="abs b-sub">{escape(vol.get('subtitle') or '')}</div>
<div class="abs b-para">{escape(para)}</div>
<div class="abs b-cats">Inside: {escape(' · '.join(cats))}</div>
{back_tiles}
<img class="b-qr" src="{qr_path.as_uri()}">
<div class="abs b-qrtext">Every recipe, with a link to the video it came from:<br>{escape(site.replace('https://', ''))}</div>
</body></html>"""


def build(number, width=None, height=None, spine=None):
    from weasyprint import HTML
    vol = next(v for v in load_json(VOLUMES_FILE, []) if v["number"] == number)
    by_id = {r["id"]: r for r in load_recipes()}
    recipes = [by_id[i] for i in vol["recipe_ids"] if i in by_id]
    interior = DOCS / vol["pdf"]
    pages = page_count(interior)
    spine = spine or spine_for(pages)
    W = width or (2 * TRIM_W + spine + 2 * WRAP)
    H = height or (TRIM_H + 2 * WRAP)
    out = DOCS / "pdf" / f"volume-{number}-cover.pdf"
    HTML(string=cover_html(vol, recipes, W, H, spine), base_url=str(DOCS)).write_pdf(str(out))
    print(f"Wrote {out.relative_to(DOCS.parent)}: {W:.3f} x {H:.3f} in, spine {spine} in, interior {pages} pages")
    return {"pages": pages, "spine": spine, "width": W, "height": H}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("volumes", nargs="+", type=int)
    ap.add_argument("--width", type=float)
    ap.add_argument("--height", type=float)
    ap.add_argument("--spine", type=float)
    a = ap.parse_args()
    for n in a.volumes:
        build(n, a.width, a.height, a.spine)
