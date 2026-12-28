#!/usr/bin/env python3
"""Maintenance jobs for recipes already in the book (run by the GitHub Action).

    python scripts/maintain.py covers --volumes 1 2     # re-pick cover photos with a stricter eye
    python scripts/maintain.py covers --ids 0075 0119
    python scripts/maintain.py redo --ids 0075 0119      # re-read the video and rewrite the recipe

Progress is saved in each recipe (cover_checked), so a run that times out picks up where it
stopped. The PDFs of closed volumes that changed are deleted so the next build re-renders them.
"""
import argparse
import glob
import shutil
import sys
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import DOCS, RECIPES_DIR, ROOT, VOLUMES_FILE, host_allowed, load_json, save_json  # noqa: E402
import media  # noqa: E402

WORK = ROOT / ".work"


def select(args):
    paths = []
    for i in args.ids:
        paths += glob.glob(str(RECIPES_DIR / f"{i}*.json"))
    if args.volumes:
        vols = {v["number"]: v for v in load_json(VOLUMES_FILE, [])}
        for n in args.volumes:
            paths += [str(RECIPES_DIR / f"{rid}.json") for rid in vols.get(n, {}).get("recipe_ids", [])]
    return [Path(p) for p in dict.fromkeys(paths) if Path(p).exists()]


def fetch(r, work):
    shutil.rmtree(work, ignore_errors=True)
    url = r.get("submitted_url") or r["source_url"]
    return media.download(url, work) if host_allowed(url) else media.fetch_webpage(url, work)


def fix_cover(r):
    import ai
    if r.get("platform") == "Web":
        r["cover_checked"] = "web"
        return False
    work = WORK / r["id"]
    try:
        dl = fetch(r, work)
    except Exception as e:
        r["cover_checked"] = "video unavailable"
        print(f"  can't re-download: {str(e).splitlines()[0][:120]}")
        return False
    if not dl["video"]:
        r["cover_checked"] = "no video"
        return False
    crop = media.detect_crop(dl["video"])
    frames = media.extract_frames(dl["video"], work, count=24, crop=crop)
    pick = ai.pick_cover(r["title"], frames)
    idx = min(max(pick["best_frame"], 0), len(frames) - 1)
    media.save_full_frame(dl["video"], frames[idx][0], DOCS / r["cover"], crop=crop)
    r["cover_checked"] = "ok"
    r["cover_score"] = pick["score"]
    r["cover_note"] = pick["reason"][:200]
    print(f"  cover frame {idx} at {frames[idx][0]:.1f}s, score {pick['score']}")
    shutil.rmtree(work, ignore_errors=True)
    return True


def redo(r):
    import ai
    work = WORK / r["id"]
    dl = fetch(r, work)
    if dl["video"]:
        crop = media.detect_crop(dl["video"])
        frames = media.extract_frames(dl["video"], work, crop=crop)
        transcript = media.transcribe(dl["video"])
    else:
        from PIL import Image
        thumb = work / "thumb.jpg"
        im = Image.open(dl["thumbnail"]).convert("RGB")
        im.thumbnail((1600, 1600))
        im.save(thumb, quality=90)
        frames, transcript, crop = [(0.0, thumb)], "", ""
    for _ in range(2):
        rec = ai.extract_recipe(dl["meta"], transcript, dl["subtitles"], frames)
        if rec["is_recipe"] and rec["steps"] and rec["ingredients"]:
            break
    if not rec["steps"]:
        raise RuntimeError("Still no steps after two tries")
    for k in ("title", "description", "category", "servings", "prep_time", "cook_time",
              "ingredients", "steps", "tips"):
        r[k] = rec[k]
    if dl["video"]:
        idx = min(max(rec["cover_frame"], 0), len(frames) - 1)
        media.save_full_frame(dl["video"], frames[idx][0], DOCS / r["cover"], crop=crop)
    print(f"  rewrote: {r['title']} ({len(r['steps'])} steps)")
    shutil.rmtree(work, ignore_errors=True)
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("job", choices=["covers", "redo"])
    ap.add_argument("--ids", nargs="*", default=[])
    ap.add_argument("--volumes", nargs="*", type=int, default=[])
    ap.add_argument("--force", action="store_true", help="covers: redo ones already checked")
    ap.add_argument("--time-budget", type=int, default=0)
    ap.add_argument("--commit-every", type=int, default=0)
    args = ap.parse_args()
    started = time.time()
    import agent

    changed, since = set(), 0
    for path in select(args):
        if args.time_budget and time.time() - started > args.time_budget:
            print("Time budget used up; run again to continue.")
            break
        r = load_json(path, None)
        if args.job == "covers" and r.get("cover_checked") and not args.force:
            continue
        print(f"- {r['id']}")
        try:
            ok = fix_cover(r) if args.job == "covers" else redo(r)
        except Exception as e:
            traceback.print_exc()
            print(f"  failed: {e}")
            ok = False
        save_json(path, r)
        if ok:
            changed.add(r["id"])
            since += 1
        time.sleep(2)
        if args.commit_every and since >= args.commit_every:
            agent.commit_push(f"Maintenance ({args.job}): {len(changed)} recipes updated")
            since = 0

    # Closed volumes that contain changed recipes get their PDF re-rendered.
    for v in load_json(VOLUMES_FILE, []):
        if changed & set(v["recipe_ids"]):
            pdf = DOCS / v["pdf"]
            if pdf.exists():
                pdf.unlink()
                print(f"Volume {v['number']} PDF will be re-rendered")
    print(f"{len(changed)} recipes updated")


if __name__ == "__main__":
    main()
