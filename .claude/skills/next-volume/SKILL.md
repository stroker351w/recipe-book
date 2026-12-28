---
name: next-volume
description: Build out and finish the next volume of Chris & Mary's Recipe Book (stroker351w/recipe-book) and get it print-ready for Lulu. Use when Chris asks to generate, finish, close, check or print the next volume, or "make volume N".
---

# Next volume of Chris & Mary's Recipe Book

The book lives in the GitHub repo `stroker351w/recipe-book` (site: https://stroker351w.github.io/recipe-book/).
A volume closes automatically when it reaches 100 recipes (`config.json` → `volume_size`). Closed volumes are
frozen once printed. This skill takes the next volume from "filling up" to "files ready for Lulu".

**Never upload to Lulu, place an order, or pay for anything.** Chris does that himself. Never commit
`exports/` (private chat history) or any secret.

## 0. Get a working copy

The iCloud folder's git hangs, so work in a fresh shallow clone in the scratchpad:

```bash
git clone --depth 1 https://github.com/stroker351w/recipe-book.git <scratch>/rb && cd <scratch>/rb
python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt pymupdf opencv-python-headless
```

Use `.venv/bin/python` for every script below. Push with `git push origin main` (pull --rebase and retry on conflict;
the GitHub Action also pushes).

## 1. Where things stand

```bash
.venv/bin/python -c "import sys; sys.path.insert(0,'scripts'); import volumes; c,o=volumes.state(); print([(v['number'],v['title'],len(v['recipe_ids'])) for v in c]); print('open', o['number'], len(o['recipe_ids']))"
```

- If the open volume has under 100 recipes, tell Chris how many more it needs. Closing it early needs his yes:
  temporarily lower `volume_size` in `config.json`, run `.venv/bin/python -c "import sys; sys.path.insert(0,'scripts'); import volumes; volumes.update()"`,
  then put `volume_size` back to 100.
- `data/import/queue.tsv` holds links still waiting; the Action works through them.

## 2. Quality pass on the volume's recipes (N = volume number)

Run the checker; it lists blockers and notes:

```bash
.venv/bin/python scripts/check_volume.py N --dupes
```

Then fix, using the Action (it has the Claude key and downloads videos). Start runs with
`gh workflow run recipes.yml --repo stroker351w/recipe-book -f maintenance="..."` and wait for each to finish
(`gh run watch`). Runs queue one at a time and a newer pending run replaces an older pending one, so start the next run only after
the previous one has finished (each run starts from the latest main).

| Problem | maintenance input |
|---|---|
| recipe with 0–1 steps or missing ingredients | `redo --ids 0412 0433` |
| covers never checked (new volume) | `covers --volumes N` |
| check every photo: people, burned-in captions, swearing | `audit --volumes N` (cheap, no downloads) |
| redo photos that failed the audit | `covers --volumes N --failed` (run after the audit has finished) |

**Photo rules (Chris):** food only. No faces, heads, torsos, arms or clothing (hands holding food are fine
unless they hide it). No burned-in captions, subtitles or watermarks, and never any swearing in them. If no frame
of the video gives a food-only crop, the recipe prints without a photo (`no_photo`). After the redo, re-run the audit
and then **look at every photo yourself** in the rendered PDF pages (contact sheet of each page's photo); the
audit can miss things. List any photo you're unsure of for Chris.

**Duplicates:** compare ingredients, steps and source video, not just titles. A true repeat (same video, or the same
recipe reposted) is removed: delete `data/recipes/<id>.json` and `docs/media/<id>*`, add an entry to
`data/merged.json` (`removed_id, removed_title, source_url, source_url_normalized, submitted_url, kept_id, kept_title`),
keep the more complete copy. The same dish from different creators with a different recipe is NOT removed: list it
for Chris. Only remove recipes from a volume that hasn't been printed; then refill the volume in order
(`recipe_ids` = next 100 ids by sequence) and refresh its foreword.

**Foreword/title:** after the contents change, `-f refresh_volumes="N"` rewrites the subtitle and foreword
(keeps the title). New volumes get an AI title and foreword automatically when they close.

## 3. Build the print files

The Action rebuilds a closed volume's PDFs whenever they are missing. Locally:

```bash
rm -f docs/pdf/volume-N.pdf docs/pdf/volume-N-cover.pdf
.venv/bin/python scripts/build_pdf.py
```

Layout rules Chris set (don't regress them): no full-page photos; each recipe starts on a new page with the photo in
the top-left beside title, times and QR code; ingredients and steps below; a second page only if a recipe truly
doesn't fit (near-misses are tightened automatically); no blank pages except one at the very end to make the count
even; category names are a heading on the first recipe, not their own page.

Cover = one casewrap spread: width `2 × 8.5 + spine + 2 × 0.875` in, height `12.75` in, spine from Lulu's hardcover
table in `scripts/build_cover.py`. If Lulu's template says otherwise, rebuild with
`.venv/bin/python scripts/build_cover.py N --width W --height H --spine S` and tell Chris.

## 4. Verify, then look

1. `.venv/bin/python scripts/check_volume.py N` must end with `READY TO PRINT`.
2. Render and actually look at pages (pymupdf `get_pixmap`): the first pages, a two-page recipe, the cover, and
   every recipe photo. Check titles don't overlap, photos are food only with no people or captions, nothing is cut off.
3. Commit (`data/ docs/ scripts/`), push, and confirm the PDFs are live:
   `https://stroker351w.github.io/recipe-book/pdf/volume-N.pdf` and `.../volume-N-cover.pdf`.

## 5. Report to Chris

Short and plain:
- the two file links (inside pages and cover)
- page count, cover size and spine
- Lulu settings: **US Letter 8.5 × 11 in, Hardcover Casewrap, Premium Color, 80# White Coated**, glossy or matte
  cover his choice; upload the inside PDF first, then check Lulu's cover size matches, then the cover PDF; order one
  proof copy first
- what was fixed, duplicates removed (and which copy was kept), same-dish pairs for him to decide
- covers the checker still flags as weak (video never shows the dish) so he can send a photo
- a few sample page images (send with SendUserFile)
