# Chris & Mary's Recipe Book

A shared recipe book built from the cooking videos we send each other. Paste a TikTok,
Instagram Reel or Facebook video link into the site, and a few minutes later it's a full
recipe page with a cover photo of the finished dish, ingredients, steps and a QR code back
to the original video. Every 100 recipes become a frozen, print-ready hardcover volume.

**Site:** https://stroker351w.github.io/recipe-book/ (once Pages is turned on)

## How it works

```
Site form (passcode)  ->  Cloudflare Worker checks passcode  ->  GitHub issue "recipe-link"
                                                                     |
GitHub Action "Recipe agent" starts  <-------------------------------+
  scripts/media.py    yt-dlp downloads the video + caption, ffmpeg pulls ~8-20 stills,
                      a small Whisper model transcribes the speech (free, runs on the runner)
  scripts/ai.py       Claude reads the stills + caption + transcript, writes the recipe,
                      picks the category and the frame that best shows the finished dish
  scripts/agent.py    saves data/recipes/NNNN-title.json, cover photo, QR code, closes the issue
  scripts/volumes.py  every 100 recipes: Claude titles the volume and writes its foreword; frozen
  scripts/build_pdf.py print PDF per volume (frozen ones are never re-rendered) + a draft of the open one
  scripts/build_site.py docs/ static site: categories, all-recipes search, recipe pages, volumes
commit + push -> GitHub Pages serves docs/
```

Links that fail (private posts, not a recipe, download blocked) are listed on the home page
and the issue stays open with a `needs-help` label. Remove the label (or reopen) to retry.

Duplicates are detected by link, so sharing the same video twice doesn't add it twice.

## Volumes and printing

- Volume N holds recipes (N-1)*100+1 to N*100, in the order they were added.
- When a volume fills, its title, foreword, recipe list and PDF are locked in `data/volumes.json`
  and `docs/pdf/volume-N.pdf`. Later additions go into the next volume.
- The PDF is 8.75 x 11.25 in pages: an 8.5 x 11 in book with 0.125 in bleed, the format Lulu's
  hardcover casewrap takes. Inside, recipes are grouped by category, each as a two-page spread.
- Shutterfly photo books are designed in Shutterfly's own editor and don't take a finished PDF,
  so the default is a PDF upload to a print-on-demand service such as Lulu.

## One-time setup

1. Create the GitHub repo `recipe-book`, push this folder, turn on Pages (main branch, `/docs`).
2. Repo secret `ANTHROPIC_API_KEY` (Settings > Secrets and variables > Actions).
3. Optional repo secret `YTDLP_COOKIES`: a Netscape-format cookies.txt from a logged-in browser,
   if Instagram or Facebook block anonymous downloads.
4. Cloudflare Worker (free plan) in `worker/`:
   ```
   cd worker
   npx wrangler deploy
   npx wrangler secret put PASSCODE        # 2.0
   npx wrangler secret put GITHUB_TOKEN    # fine-grained token: this repo only, Issues read/write
   ```
   Put the Worker URL in `config.json` as `submit_url`.

## Running locally

```
python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt
export ANTHROPIC_API_KEY=...
python scripts/agent.py "https://www.tiktok.com/@someone/video/123"
python scripts/agent.py --file links.txt --added-by Mary    # bulk import
python scripts/build_site.py && open docs/index.html
```
