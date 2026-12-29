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


def _small(path, out):
    from PIL import Image
    im = Image.open(path).convert("RGB")
    im.thumbnail((768, 1366))
    im.save(out, quality=85)
    return out


def _audit_cover(r):
    import ai
    work = WORK / r["id"]
    work.mkdir(parents=True, exist_ok=True)
    res = ai.audit_photo(r["title"], _small(DOCS / r["cover"], work / "audit.jpg"))
    r["photo_audit"] = res
    r["photo_ok"] = ai.photo_passes(res)
    return res


def fix_cover(r):
    """Pick a food-only photo: try frames until a cropped result passes the audit."""
    import ai
    from PIL import Image
    if r.get("platform") == "Web":
        res = _audit_cover(r)
        if not r["photo_ok"]:
            crop_to_dish(DOCS / r["cover"], res["dish_box"], min_frac=0.38)
            res = _audit_cover(r)
            r["no_photo"] = not r["photo_ok"]
        return True
    work = WORK / r["id"]
    try:
        dl = fetch(r, work)
    except Exception as e:
        print(f"  can't re-download: {str(e).splitlines()[0][:120]}")
        res = _audit_cover(r)  # fall back to cropping what we have
        if not r["photo_ok"]:
            crop_to_dish(DOCS / r["cover"], res["dish_box"], min_frac=0.38)
            _audit_cover(r)
        r["no_photo"] = not r["photo_audit"]["food_visible"] or r["photo_audit"]["profanity"]
        return True
    if not dl["video"]:
        return False
    crop = media.detect_crop(dl["video"])
    frames = media.extract_frames(dl["video"], work, count=32, crop=crop)
    thumb = None
    if dl.get("thumbnail") and Path(dl["thumbnail"]).exists():
        im = Image.open(dl["thumbnail"]).convert("RGB")
        if min(im.size) >= 400:
            thumb = work / "thumb_full.jpg"
            im.save(thumb, quality=95)
            frames.append((-1.0, _small(thumb, work / "thumb_small.jpg")))
    tried, best = set(), None
    for attempt in range(3):
        options = [f for i, f in enumerate(frames) if i not in tried]
        index_map = [i for i in range(len(frames)) if i not in tried]
        if not options:
            break
        pick = ai.pick_cover(r["title"], options)
        k = min(max(pick["best_frame"], 0), len(options) - 1)
        idx = index_map[k]
        tried.add(idx)
        if not pick["usable"] and attempt == 0:
            print(f"  no usable frame: {pick['reason'][:100]}")
        out = DOCS / r["cover"]
        if frames[idx][0] < 0:
            shutil.copy(thumb, out)
        else:
            media.save_full_frame(dl["video"], frames[idx][0], out, crop=crop)
        crop_to_dish(out, pick["dish_box"], min_frac=0.38)
        res = _audit_cover(r)
        r["cover_score"], r["cover_note"] = pick["score"], pick["reason"][:200]
        print(f"  try {attempt + 1}: frame {idx}, score {pick['score']}, person {res['person_visible']}, "
              f"text {res['caption_text'][:40]!r}")
        if r["photo_ok"]:
            break
        bad = (not res["food_visible"]) * 4 + res["person_visible"] * 2 + bool(res["caption_text"].strip()) \
            + res["profanity"] * 9
        if best is None or bad < best[0]:
            best = (bad, out.read_bytes(), dict(res), pick["score"], pick["reason"][:200])
    if not r["photo_ok"] and best:
        out.write_bytes(best[1])
        r["photo_audit"], r["cover_score"], r["cover_note"] = best[2], best[3], best[4]
    a = r["photo_audit"]
    r["no_photo"] = (not a["food_visible"]) or a["profanity"]
    r["cover_checked"] = "ok"
    r["cover_cropped"] = True
    shutil.rmtree(work, ignore_errors=True)
    return True


def tighten(r):
    """Last resort for photos that still show people or text: crop tighter around the food from the
    current image (accepting a softer print), re-check, and drop the photo if a person or swearing remains."""
    a = r.get("photo_audit") or _audit_cover(r)
    if r.get("photo_ok") or r.get("no_photo"):
        return False
    crop_to_dish(DOCS / r["cover"], a["dish_box"], min_frac=0.28)
    a = _audit_cover(r)
    r["no_photo"] = (not a["food_visible"]) or a["person_visible"] or a["profanity"]
    print(f"  ok {r['photo_ok']}, person {a['person_visible']}, text {a['caption_text'][:40]!r}, "
          f"no_photo {r['no_photo']}")
    return True


def audit(r):
    """Cheap check of the current photo; no download."""
    res = _audit_cover(r)
    print(f"  ok {r['photo_ok']}: person {res['person_visible']}, text {res['caption_text'][:50]!r}, "
          f"profanity {res['profanity']}")
    return False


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
    ap.add_argument("job", choices=["covers", "redo", "audit", "tighten"])
    ap.add_argument("--ids", nargs="*", default=[])
    ap.add_argument("--volumes", nargs="*", type=int, default=[])
    ap.add_argument("--force", action="store_true", help="covers: redo ones already checked")
    ap.add_argument("--max-score", type=int, default=0, help="covers: only redo ones scored at or below this")
    ap.add_argument("--failed", action="store_true", help="covers: only photos that failed the audit")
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
        if args.job == "covers" and args.failed:
            if r.get("photo_ok") is not False:
                continue
        elif args.job == "covers" and args.max_score:
            if r.get("cover_checked") == "ok" and (r.get("cover_score") or 0) > args.max_score:
                continue
        elif args.job == "covers" and r.get("cover_checked") and not args.force:
            continue
        print(f"- {r['id']}")
        try:
            ok = {"covers": fix_cover, "redo": redo, "audit": audit, "tighten": tighten}[args.job](r)
        except Exception as e:
            traceback.print_exc()
            print(f"  failed: {e}")
            ok = False
        save_json(path, r)
        if ok or args.job == "audit":
            changed.add(r["id"]) if ok else None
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
