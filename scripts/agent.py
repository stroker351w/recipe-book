#!/usr/bin/env python3
"""The recipe agent.

Picks up new links (open GitHub issues labelled "recipe-link", created by the submit form,
or URLs passed on the command line), watches each video, writes a recipe, then updates
volumes, rebuilds the site and refreshes the PDFs.

    python scripts/agent.py                 # process the GitHub queue
    python scripts/agent.py URL [URL ...]   # process specific links (local testing / imports)
    python scripts/agent.py --file links.txt
"""
import argparse
import os
import re
import shutil
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).parent))
from common import (CONFIG, FAILED_FILE, MEDIA, RECIPES_DIR, ROOT, host_allowed,  # noqa: E402
                    load_json, load_recipes, normalize_url, save_json, slugify)
import media  # noqa: E402

LABEL = "recipe-link"
NEEDS_HELP = "needs-help"
WORK = ROOT / ".work"
URL_RE = re.compile(r"https?://\S+")


# ---------- GitHub issue queue ----------

def gh(method, path, **kw):
    token = os.environ.get("GITHUB_TOKEN")
    repo = os.environ.get("GITHUB_REPOSITORY") or CONFIG["repo"]
    r = requests.request(method, f"https://api.github.com/repos/{repo}{path}",
                         headers={"Authorization": f"Bearer {token}",
                                  "Accept": "application/vnd.github+json"}, timeout=30, **kw)
    r.raise_for_status()
    return r.json() if r.content else None


def issue_queue():
    if not os.environ.get("GITHUB_TOKEN"):
        return []
    issues = gh("GET", f"/issues?state=open&labels={LABEL}&per_page=100&sort=created&direction=asc")
    out = []
    for it in issues:
        if any(l["name"] == NEEDS_HELP for l in it.get("labels", [])):
            continue
        m = URL_RE.search(it.get("body") or "") or URL_RE.search(it.get("title") or "")
        added_by = ""
        mb = re.search(r"Added by:\s*(.+)", it.get("body") or "")
        if mb:
            added_by = mb.group(1).strip()
        out.append({"url": m.group(0) if m else "", "added_by": added_by, "issue": it["number"]})
    return out


def close_issue(number, comment):
    if number:
        gh("POST", f"/issues/{number}/comments", json={"body": comment})
        gh("PATCH", f"/issues/{number}", json={"state": "closed"})


def flag_issue(number, comment):
    if number:
        gh("POST", f"/issues/{number}/comments", json={"body": comment})
        gh("POST", f"/issues/{number}/labels", json={"labels": [NEEDS_HELP]})


# ---------- one link -> one recipe ----------

def next_seq(recipes):
    return max((r["seq"] for r in recipes), default=0) + 1


def make_qr(url, out_path):
    import qrcode
    import qrcode.image.svg
    img = qrcode.make(url, image_factory=qrcode.image.svg.SvgPathImage, border=1)
    img.save(str(out_path))


def process(url, added_by, recipes):
    import ai  # imported here so the site can build without the anthropic package

    norm = normalize_url(url)
    for r in recipes:
        if r["source_url_normalized"] == norm:
            return "duplicate", r

    work = WORK / slugify(norm, 40)
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)

    print(f"  downloading {url}")
    dl = media.download(url, work)
    meta = dl["meta"]
    if dl["video"]:
        frames = media.extract_frames(dl["video"], work)
        print(f"  {len(frames)} frames, transcribing")
        transcript = media.transcribe(dl["video"])
    else:  # photo post: use the picture as the only frame
        thumb = work / "thumb.jpg"
        from PIL import Image
        Image.open(dl["thumbnail"]).convert("RGB").save(thumb, quality=90)
        frames, transcript = [(0.0, thumb)], ""

    print("  asking Claude for the recipe")
    rec = ai.extract_recipe(meta, transcript, dl["subtitles"], frames)
    if not rec["is_recipe"]:
        raise ValueError(f"This doesn't look like a recipe: {rec['not_recipe_reason']}")

    seq = next_seq(recipes)
    rid = f"{seq:04d}-{slugify(rec['title'], 50)}"
    MEDIA.mkdir(parents=True, exist_ok=True)

    idx = min(max(rec["cover_frame"], 0), len(frames) - 1)
    cover = MEDIA / f"{rid}.jpg"
    if dl["video"]:
        media.save_full_frame(dl["video"], frames[idx][0], cover)
    else:
        shutil.copy(frames[0][1], cover)
    make_qr(meta["webpage_url"] or url, MEDIA / f"{rid}-qr.svg")

    recipe = {
        "id": rid,
        "seq": seq,
        "title": rec["title"].strip(),
        "description": rec["description"].strip(),
        "category": rec["category"],
        "servings": rec["servings"],
        "prep_time": rec["prep_time"],
        "cook_time": rec["cook_time"],
        "ingredients": rec["ingredients"],
        "steps": rec["steps"],
        "tips": rec["tips"],
        "creator": rec["creator"] or meta["uploader"],
        "platform": meta["platform"],
        "source_url": meta["webpage_url"] or url,
        "source_url_normalized": norm,
        "submitted_url": url,
        "added_by": added_by,
        "added_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "cover": f"media/{rid}.jpg",
        "qr": f"media/{rid}-qr.svg",
    }
    save_json(RECIPES_DIR / f"{rid}.json", recipe)
    shutil.rmtree(work, ignore_errors=True)
    return "added", recipe


def record_failure(url, added_by, reason):
    failed = load_json(FAILED_FILE, [])
    failed = [f for f in failed if f["url"] != url]
    failed.append({"url": url, "added_by": added_by, "reason": reason[:300],
                   "at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    save_json(FAILED_FILE, failed[-50:])


def clear_failure(url):
    failed = load_json(FAILED_FILE, [])
    save_json(FAILED_FILE, [f for f in failed if f["url"] != url])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("urls", nargs="*")
    ap.add_argument("--file")
    ap.add_argument("--added-by", default="")
    ap.add_argument("--no-build", action="store_true")
    args = ap.parse_args()

    queue = [{"url": u, "added_by": args.added_by, "issue": None} for u in args.urls]
    if args.file:
        queue += [{"url": l.strip(), "added_by": args.added_by, "issue": None}
                  for l in Path(args.file).read_text().splitlines() if l.strip().startswith("http")]
    if not queue:
        queue = issue_queue()
    print(f"{len(queue)} link(s) to process")

    site = CONFIG["site_url"].rstrip("/")
    recipes = load_recipes()
    for item in queue:
        url, who, issue = item["url"], item["added_by"], item["issue"]
        print(f"- {url or '(no link found)'}")
        if not url or not host_allowed(url):
            flag_issue(issue, "I couldn't find a TikTok, Instagram, Facebook or YouTube link in this.")
            continue
        try:
            status, recipe = process(url, who, recipes)
            if status == "duplicate":
                print(f"  already in the book as {recipe['id']}")
                close_issue(issue, f"Already in the book: [{recipe['title']}]({site}/recipe/{recipe['id']}.html)")
            else:
                recipes.append(recipe)
                clear_failure(url)
                print(f"  added {recipe['id']} ({recipe['category']})")
                close_issue(issue, f"Added: [{recipe['title']}]({site}/recipe/{recipe['id']}.html) in {recipe['category']}")
        except Exception as e:
            traceback.print_exc()
            reason = str(e).splitlines()[0] if str(e) else e.__class__.__name__
            record_failure(url, who, reason)
            flag_issue(issue, f"I couldn't turn this into a recipe.\n\n> {reason}")

    if args.no_build:
        return
    import volumes
    import build_site
    import build_pdf
    volumes.update()
    build_pdf.build_all()   # PDFs first so the volumes page can link them
    build_site.build()


if __name__ == "__main__":
    main()
