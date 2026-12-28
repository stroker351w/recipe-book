#!/usr/bin/env python3
"""Print-readiness check for closed volumes. Exit code 1 if anything blocks printing.

    python scripts/check_volume.py 4          # one volume
    python scripts/check_volume.py 4 --dupes  # also list likely duplicate recipes across the book

Checks: recipes with missing steps/ingredients, missing or low-res covers, weak cover scores,
interior page size and even page count, blank pages, every QR code decodes to its recipe's link,
cover PDF size = 2 x 8.5 + spine + 2 x 0.875 by 11 + 2 x 0.875 using Lulu's hardcover spine table.
Needs: pymupdf, opencv-python-headless, pillow.
"""
import argparse
import json
import re
import sys
from difflib import SequenceMatcher
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import DOCS, VOLUMES_FILE, load_json, load_recipes  # noqa: E402
from build_cover import TRIM_H, TRIM_W, WRAP, spine_for  # noqa: E402


def decode_qr(page):
    import cv2
    import numpy as np
    det = cv2.QRCodeDetector()
    for dpi in (200, 300, 450):
        pix = page.get_pixmap(dpi=dpi)
        a = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.h, pix.w, pix.n)[:, :, :3]
        g = cv2.threshold(cv2.cvtColor(a, cv2.COLOR_RGB2GRAY), 128, 255, cv2.THRESH_BINARY)[1]
        got = det.detectAndDecode(a)[0] or det.detectAndDecode(g)[0]
        if got:
            return got
    return ""


def words(r):
    return set(re.findall(r"[a-z]+", " ".join(i for s in r["ingredients"] for i in s["items"]).lower()))


def check(number, dupes=False):
    import pymupdf
    from PIL import Image
    vol = next(v for v in load_json(VOLUMES_FILE, []) if v["number"] == number)
    by_id = {r["id"]: r for r in load_recipes()}
    recipes = [by_id[i] for i in vol["recipe_ids"] if i in by_id]
    blockers, notes = [], []

    if len(recipes) != len(vol["recipe_ids"]):
        blockers.append(f"{len(vol['recipe_ids']) - len(recipes)} recipe ids in volumes.json have no recipe file")
    for r in recipes:
        n_ing = sum(len(s["items"]) for s in r["ingredients"])
        if len(r["steps"]) < 2:
            blockers.append(f"{r['id']} has {len(r['steps'])} steps -> maintain.py redo --ids {r['id'][:4]}")
        if n_ing < 2:
            notes.append(f"{r['id']} has only {n_ing} ingredients (fine if it really is that simple)")
        cover = DOCS / r["cover"]
        if not cover.exists():
            blockers.append(f"{r['id']} cover image missing")
            continue
        w, h = Image.open(cover).size
        if w < 470:
            notes.append(f"{r['id']} cover only {w}px wide (under ~200 PPI at print size)")
        au = r.get("photo_audit")
        if r.get("no_photo"):
            notes.append(f"{r['id']} prints without a photo (no food-only frame)")
        elif au is None:
            blockers.append(f"{r['id']} photo never audited -> maintain.py audit --volumes {number}")
        elif au.get("profanity"):
            blockers.append(f"{r['id']} photo caption has swearing: {au.get('caption_text', '')[:60]!r}")
        elif r.get("photo_ok") is False:
            notes.append(f"{r['id']} photo still has {'a person' if au['person_visible'] else ''}"
                         f"{' and ' if au['person_visible'] and au['caption_text'] else ''}"
                         f"{'text: ' + au['caption_text'][:50] if au['caption_text'] else ''}")
        if (r.get("cover_score") or 10) <= 4:
            notes.append(f"{r['id']} weak cover (score {r['cover_score']}): {r.get('cover_note', '')[:90]}")

    if dupes:
        everyone = list(by_id.values())
        for r in recipes:
            for o in everyone:
                if o["id"] >= r["id"]:
                    continue
                t = SequenceMatcher(None, r["title"].lower(), o["title"].lower()).ratio()
                a, b = words(r), words(o)
                j = len(a & b) / max(1, len(a | b))
                if t > 0.8 or (t > 0.55 and j > 0.6) or j > 0.8:
                    notes.append(f"possible duplicate: {r['id']} ~ {o['id']} (title {t:.2f}, ingredients {j:.2f})")

    pdf = DOCS / vol["pdf"]
    cover_pdf = DOCS / "pdf" / f"volume-{number}-cover.pdf"
    if not pdf.exists() or not cover_pdf.exists():
        blockers.append("interior or cover PDF not built yet (python scripts/build_pdf.py)")
    else:
        d = pymupdf.open(str(pdf))
        sizes = {(round(p.rect.width / 72, 3), round(p.rect.height / 72, 3)) for p in d}
        if sizes != {(TRIM_W + 0.25, TRIM_H + 0.25)}:
            blockers.append(f"interior page sizes {sizes}, expected 8.75 x 11.25 in")
        if d.page_count % 2:
            blockers.append(f"odd page count {d.page_count}")
        texts = [p.get_text() for p in d]
        blank = [i + 1 for i, t in enumerate(texts) if not t.strip() or t.strip().isdigit()]
        if len(blank) > 1 or (blank and blank[0] != d.page_count):
            notes.append(f"blank pages: {blank}")
        urls = {(r.get("submitted_url") or r["source_url"]) for r in recipes} | {r["source_url"] for r in recipes}
        qr_pages = [i for i, t in enumerate(texts) if "Scan to watch" in t]
        bad = []
        for i in qr_pages:
            got = decode_qr(d[i])
            if not got or got not in urls:
                bad.append(i + 1)
        if len(qr_pages) != len(recipes):
            blockers.append(f"{len(qr_pages)} QR codes for {len(recipes)} recipes")
        if bad:
            blockers.append(f"QR codes that don't decode to a recipe link on pages {bad}")
        spine = spine_for(d.page_count)
        want = (round(2 * TRIM_W + spine + 2 * WRAP, 3), round(TRIM_H + 2 * WRAP, 3))
        c = pymupdf.open(str(cover_pdf))[0]
        got = (round(c.rect.width / 72, 3), round(c.rect.height / 72, 3))
        if abs(got[0] - want[0]) > 0.01 or abs(got[1] - want[1]) > 0.01:
            blockers.append(f"cover is {got[0]} x {got[1]} in, expected {want[0]} x {want[1]} (spine {spine})")
        print(f"Volume {number}: {vol['title']}")
        print(f"  interior {d.page_count} pages, {len(qr_pages)} QR codes, spine {spine} in, cover {got[0]} x {got[1]} in")

    for b in blockers:
        print("  BLOCKER:", b)
    for n in notes:
        print("  note:", n)
    print("  READY TO PRINT" if not blockers else "  NOT READY")
    return not blockers


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("volumes", nargs="+", type=int)
    ap.add_argument("--dupes", action="store_true")
    a = ap.parse_args()
    ok = all([check(n, a.dupes) for n in a.volumes])
    sys.exit(0 if ok else 1)
