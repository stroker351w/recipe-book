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


def crop_to_dish(path, box, aspect=2.35 / 2.75, min_frac=0.45):
    """Crop the saved cover around the dish, at the printed photo's shape. Never crops tighter
    than min_frac of the frame width, so the photo stays sharp (about 200 PPI or better)."""
    if not box:
        return
    from PIL import Image
    im = Image.open(path).convert("RGB")
    W, H = im.size
    l, t, rr, b = (max(0.0, min(1.0, box[k])) for k in ("left", "top", "right", "bottom"))
    if rr - l < 0.05 or b - t < 0.05:
        return
    cx, cy = (l + rr) / 2 * W, (t + b) / 2 * H
    w, h = (rr - l) * W, (b - t) * H
    # grow to the print aspect, then to the minimum size, then fit inside the frame
    if w / h < aspect:
        w = h * aspect
    else:
        h = w / aspect
    if w < min_frac * W:
        w, h = min_frac * W, min_frac * W / aspect
    if w > W:
        w, h = W, W / aspect
    if h > H:
        h, w = H, H * aspect
    x0 = min(max(cx - w / 2, 0), W - w)
    y0 = min(max(cy - h / 2, 0), H - h)
    if w > 0.97 * W and h > 0.97 * H:
        return
    im.crop((int(x0), int(y0), int(x0 + w), int(y0 + h))).save(path, quality=93)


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
    frames = media.extract_frames(dl["video"], work, count=32, crop=crop)
    # The creator's own thumbnail is often the best shot of the finished dish.
    thumb = None
    if dl.get("thumbnail") and Path(dl["thumbnail"]).exists():
        from PIL import Image
        im = Image.open(dl["thumbnail"]).convert("RGB")
        if min(im.size) >= 400:
            thumb = work / "thumb_full.jpg"
            im.save(thumb, quality=95)
            small = work / "thumb_small.jpg"
            im.thumbnail((768, 1366))
            im.save(small, quality=85)
            frames.append((-1.0, small))
    pick = ai.pick_cover(r["title"], frames)
    idx = min(max(pick["best_frame"], 0), len(frames) - 1)
    if frames[idx][0] < 0:
        shutil.copy(thumb, DOCS / r["cover"])
        print("  using the video's thumbnail")
    else:
        media.save_full_frame(dl["video"], frames[idx][0], DOCS / r["cover"], crop=crop)
    crop_to_dish(DOCS / r["cover"], pick.get("dish_box"))
    r["cover_checked"] = "ok"
    r["cover_cropped"] = True
    r["cover_score"] = pick["score"]
    r["cover_note"] = pick["reason"][:200]
    print(f"  cover frame {idx} at {frames[idx][0]:.1f}s, score {pick['score']}")
    shutil.rmtree(work, ignore_errors=True)
    return True


def crop_existing(r):
    """No re-download: look at the current cover and crop people out around the food."""
    import ai
    path = DOCS / r["cover"]
    from PIL import Image
    im = Image.open(path).convert("RGB")
    small = WORK / f"{r['id']}-small.jpg"
    small.parent.mkdir(parents=True, exist_ok=True)
    im.copy().resize((min(768, im.width), int(im.height * min(768, im.width) / im.width))).save(small, quality=85)
    pick = ai.pick_cover(r["title"], [(0.0, small)])
    before = im.size
    crop_to_dish(path, pick.get("dish_box"))
    r["cover_cropped"] = True
    r["cover_score"] = pick["score"]
    r["cover_note"] = pick["reason"][:200]
    after = Image.open(path).size
    print(f"  {before} -> {after}, score {pick['score']}")
    return after != before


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
    ap.add_argument("job", choices=["covers", "redo", "crop"])
    ap.add_argument("--ids", nargs="*", default=[])
    ap.add_argument("--volumes", nargs="*", type=int, default=[])
    ap.add_argument("--force", action="store_true", help="covers: redo ones already checked")
    ap.add_argument("--max-score", type=int, default=0, help="covers: only redo ones scored at or below this")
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
        if args.job == "crop":
            if r.get("cover_cropped") or r.get("platform") == "Web":
                continue
            from PIL import Image
            w, h = Image.open(DOCS / r["cover"]).size
            if abs(w / h - 2.35 / 2.75) < 0.02:  # already cropped to the print shape
                r["cover_cropped"] = True
                save_json(path, r)
                continue
        if args.job == "covers" and args.max_score:
            if r.get("cover_checked") == "ok" and (r.get("cover_score") or 0) > args.max_score:
                continue
        elif args.job == "covers" and r.get("cover_checked") and not args.force:
            continue
        print(f"- {r['id']}")
        try:
            ok = {"covers": fix_cover, "redo": redo, "crop": crop_existing}[args.job](r)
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
