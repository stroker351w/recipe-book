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

class NotARecipe(Exception):
    pass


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
    # Links whose recipe was removed as a duplicate of another one.
    by_id = {r["id"]: r for r in recipes}
    for m in load_json(ROOT / "data" / "merged.json", []):
        if norm in (m["source_url_normalized"], normalize_url(m.get("submitted_url") or m["source_url"])):
            if m["kept_id"] in by_id:
                return "duplicate", by_id[m["kept_id"]]

    work = WORK / slugify(norm, 40)
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)

    print(f"  downloading {url}")
    dl = media.download(url, work) if host_allowed(url) else media.fetch_webpage(url, work)
    meta = dl["meta"]
    resolved = normalize_url(meta["webpage_url"]) if meta.get("webpage_url") else norm
    for r in recipes:
        if resolved in (r["source_url_normalized"], normalize_url(r["source_url"])):
            shutil.rmtree(work, ignore_errors=True)
            return "duplicate", r
    if dl["video"]:
        frames = media.extract_frames(dl["video"], work)
        print(f"  {len(frames)} frames, transcribing")
        transcript = media.transcribe(dl["video"])
    else:  # photo post: use the picture as the only frame
        thumb = work / "thumb.jpg"
        from PIL import Image
        im = Image.open(dl["thumbnail"]).convert("RGB")
        im.thumbnail((1600, 1600))
        im.save(thumb, quality=90)
        frames, transcript = [(0.0, thumb)], ""

    print("  asking Claude for the recipe")
    rec = ai.extract_recipe(meta, transcript, dl["subtitles"], frames)
    if rec["is_recipe"] and (not rec["steps"] or not rec["ingredients"]):
        print("  recipe came back incomplete, asking again")
        rec = ai.extract_recipe(meta, transcript, dl["subtitles"], frames)
    if not rec["is_recipe"]:
        raise NotARecipe(rec["not_recipe_reason"])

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


IMPORT_QUEUE = ROOT / "data" / "import" / "queue.tsv"      # url<TAB>added_by, oldest first
IMPORT_LOG = ROOT / "data" / "import" / "attempted.tsv"    # url<TAB>result<TAB>detail


def import_pending():
    if not IMPORT_QUEUE.exists():
        return []
    done = set()
    if IMPORT_LOG.exists():
        done = {l.split("\t")[0] for l in IMPORT_LOG.read_text().splitlines() if l.strip()}
    out = []
    for line in IMPORT_QUEUE.read_text().splitlines():
        parts = line.split("\t")
        if parts and parts[0].startswith("http") and parts[0] not in done:
            out.append({"url": parts[0], "added_by": parts[1] if len(parts) > 1 else "",
                        "issue": None, "import": True})
    return out


def log_import(url, result, detail=""):
    IMPORT_LOG.parent.mkdir(parents=True, exist_ok=True)
    with IMPORT_LOG.open("a") as f:
        f.write(f"{url}\t{result}\t{detail.replace(chr(9), ' ').replace(chr(10), ' ')[:300]}\n")


def rebuild():
    import volumes
    import build_site
    import build_pdf
    volumes.update()
    build_pdf.build_all()   # PDFs first so the volumes page can link them
    build_site.build()


def commit_push(message):
    """Used by the GitHub Action so long imports save their work in chunks."""
    import subprocess
    def git(*a, check=True):
        return subprocess.run(["git", *a], cwd=ROOT, check=check, capture_output=True, text=True)
    git("add", "data/", "docs/")
    if git("diff", "--cached", "--quiet", check=False).returncode == 0:
        return
    git("commit", "-m", message)
    for _ in range(5):
        if git("push", check=False).returncode == 0:
            print(f"  pushed: {message}")
            return
        git("pull", "--rebase", "-X", "theirs", "origin", "main", check=False)
    raise RuntimeError("Couldn't push to GitHub")


def handle(item, recipes, site):
    url, who, issue = item["url"], item["added_by"], item["issue"]
    is_import = item.get("import")
    print(f"- {url or '(no link found)'}")
    if not url:
        flag_issue(issue, "I couldn't find a link in this.")
        return False
    try:
        status, recipe = process(url, who, recipes)
        if status == "duplicate":
            print(f"  already in the book as {recipe['id']}")
            close_issue(issue, f"Already in the book: [{recipe['title']}]({site}/recipe/{recipe['id']}.html)")
            if is_import:
                log_import(url, "duplicate", recipe["id"])
            return False
        recipes.append(recipe)
        clear_failure(url)
        print(f"  added {recipe['id']} ({recipe['category']})")
        close_issue(issue, f"Added: [{recipe['title']}]({site}/recipe/{recipe['id']}.html) in {recipe['category']}")
        if is_import:
            log_import(url, "added", recipe["id"])
        return True
    except NotARecipe as e:
        print(f"  skipped, not a recipe: {e}")
        if is_import:
            log_import(url, "not_recipe", str(e))
        else:
            record_failure(url, who, f"This doesn't look like a recipe: {e}")
            flag_issue(issue, f"This doesn't look like a recipe.\n\n> {e}")
    except Exception as e:
        traceback.print_exc()
        reason = str(e).splitlines()[0] if str(e) else e.__class__.__name__
        if is_import:
            log_import(url, "failed", reason)
        else:
            record_failure(url, who, reason)
            flag_issue(issue, f"I couldn't turn this into a recipe.\n\n> {reason}")
    return False


def main():
    import time
    ap = argparse.ArgumentParser()
    ap.add_argument("urls", nargs="*")
    ap.add_argument("--file")
    ap.add_argument("--added-by", default="")
    ap.add_argument("--no-build", action="store_true")
    ap.add_argument("--import-queue", action="store_true",
                    help="also work through data/import/queue.tsv")
    ap.add_argument("--time-budget", type=int, default=0, help="seconds; stop starting new links after this")
    ap.add_argument("--commit-every", type=int, default=0, help="rebuild, commit and push every N new recipes")
    args = ap.parse_args()
    started = time.time()

    queue = [{"url": u, "added_by": args.added_by, "issue": None} for u in args.urls]
    if args.file:
        queue += [{"url": l.strip(), "added_by": args.added_by, "issue": None}
                  for l in Path(args.file).read_text().splitlines() if l.strip().startswith("http")]
    if not args.urls and not args.file:
        queue = issue_queue()
    live = len(queue)
    if args.import_queue:
        queue += import_pending()
    print(f"{len(queue)} link(s) to process ({live} new, {len(queue) - live} from the import list)")

    site = CONFIG["site_url"].rstrip("/")
    recipes = load_recipes()
    since_commit = 0
    for n, item in enumerate(queue):
        if args.time_budget and time.time() - started > args.time_budget and item.get("import"):
            print("Time budget used up; the rest continues in the next run.")
            break
        if handle(item, recipes, site):
            since_commit += 1
        if item.get("import"):
            time.sleep(3)  # be gentle with Instagram/Facebook
        if args.commit_every and (since_commit >= args.commit_every or
                                  (item.get("import") and (n + 1) % (args.commit_every * 3) == 0)):
            rebuild()
            commit_push(f"Add recipes ({len(recipes)} total)")
            since_commit = 0

    if args.no_build:
        return
    rebuild()
    if args.commit_every:
        commit_push(f"Add recipes ({len(recipes)} total)")
    remaining = len(import_pending()) if args.import_queue else 0
    print(f"IMPORT_REMAINING={remaining}")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.write(f"import_remaining={remaining}\n")


if __name__ == "__main__":
    main()
