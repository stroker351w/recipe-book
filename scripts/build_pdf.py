#!/usr/bin/env python3
"""Print-ready interior PDF for each volume.

Sized for an 8.5 x 11 in hardcover with 0.125 in bleed on every edge (8.75 x 11.25 in pages),
which is what Lulu and most print-on-demand services ask for. Each recipe is a spread:
the cover still full-bleed on the left page, the recipe on the right.

Closed volumes are rendered once and never overwritten. The open volume gets a draft
PDF that is refreshed on every run.
"""
import os
import sys
from html import escape
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import CATEGORIES, CONFIG, DOCS, PDF_DIR, category_slug, load_recipes  # noqa: E402
import volumes  # noqa: E402

CSS = """
@import url('https://fonts.googleapis.com/css2?family=Fraunces:opsz,wght@9..144,400;9..144,600;9..144,700&family=Inter:wght@400;500;600&display=swap');
/* Page = 8.5 x 11 trim + 0.125 in bleed all round. Margins below are measured from the page edge,
   so subtract 0.125 for the distance from the trim: outside 0.625, top 0.725, inside 1.0 (Lulu's
   recommended gutter for 151-400 pages), bottom 0.875. Page numbers sit 0.6 in inside the trim. */
@page { size: 8.75in 11.25in; margin: 0.85in 0.75in 1.0in 0.75in; bleed: 0; }
@page :left  { margin-left: 0.75in;  margin-right: 1.125in;
               @bottom-left { content: counter(page); font: 9pt Inter, sans-serif; color: #8a7d72;
                              vertical-align: top; padding-top: 0.12in; } }
@page :right { margin-left: 1.125in; margin-right: 0.75in;
               @bottom-right { content: counter(page); font: 9pt Inter, sans-serif; color: #8a7d72;
                               vertical-align: top; padding-top: 0.12in; } }
@page blank { @bottom-left { content: none } @bottom-right { content: none } }
.blank { page: blank; break-before: page; }
@page photo:left, @page photo:right { margin: 0; }
@page photo { margin: 0; @bottom-left { content: none } @bottom-right { content: none } }
@page plain { @bottom-left { content: none } @bottom-right { content: none } }
html, body { margin: 0; padding: 0; }
html { font: 10.5pt/1.5 Inter, Helvetica, sans-serif; color: #2b2420; }
h1, h2, h3 { font-family: Fraunces, Georgia, serif; font-weight: 600; }
.title-page { page: plain; text-align: center; padding-top: 2.6in; break-after: right; }
.title-page .book { font: 600 30pt Fraunces, Georgia, serif; margin: 0; }
.title-page .vol { margin-top: 0.4in; font: 500 11pt Inter; letter-spacing: .25em; text-transform: uppercase; color: #b5532c; }
.title-page .vtitle { font: 600 24pt Fraunces, Georgia, serif; margin: 0.15in 0 0; }
.title-page .sub { color: #7a6d63; margin-top: 0.1in; }
.foreword { break-before: right; break-after: right; }
.foreword h1, .toc h1 { font-size: 24pt; margin: 0 0 0.3in; }
.foreword p { font: 11.5pt/1.65 Fraunces, Georgia, serif; margin: 0 0 0.16in; }
.toc { break-before: right; }
.toc h2 { font-size: 13pt; color: #b5532c; margin: 0.22in 0 0.06in; }
.toc a { display: block; color: inherit; text-decoration: none; padding: 2pt 0; }
.toc a::after { content: leader('.') target-counter(attr(href), page); }
.divider { break-before: right; page: plain; padding-top: 3.4in; text-align: center; }
.divider h1 { font-size: 34pt; margin: 0; }
.divider p { color: #7a6d63; }
.photo { page: photo; break-before: left; position: relative; width: 8.75in; height: 11.25in; }
.photo img.bg { width: 8.75in; height: 11.25in; object-fit: cover; display: block; }
/* QR badge on the photo page, inside Lulu's 0.5 in safety margin (0.125 bleed + 0.6 in) */
.badge { position: absolute; left: 0.725in; bottom: 0.725in; background: #fffaf3; border-radius: 0.08in;
         padding: 0.1in 0.14in 0.1in 0.1in; display: flex; align-items: center; gap: 9pt;
         font: 8pt/1.4 Inter, sans-serif; color: #5a4e45; max-width: 3.6in; }
.badge img { width: 0.95in; height: 0.95in; display: block; }
.badge b { display: block; font: 600 8.5pt Inter, sans-serif; color: #2b2420; }
.recipe { break-before: right; }
.recipe .cat { font: 600 8pt Inter; letter-spacing: .12em; text-transform: uppercase; color: #b5532c; }
.recipe h1 { font-size: 25pt; line-height: 1.1; margin: 4pt 0 6pt; }
.recipe .lede { font: italic 11pt/1.5 Fraunces, Georgia, serif; color: #4a3f38; margin: 0 0 8pt; }
.facts { display: flex; gap: 0.35in; border-top: 0.5pt solid #d9cbbd; border-bottom: 0.5pt solid #d9cbbd; padding: 5pt 0; margin-bottom: 12pt; }
.facts span { font-size: 8pt; text-transform: uppercase; letter-spacing: .08em; color: #8a7d72; display: block; }
.facts b { font-size: 10.5pt; }
.cols { display: flex; gap: 0.3in; }
.ing { flex: 0 0 2.25in; }
.ing h2, .steps h2 { font-size: 13pt; margin: 0 0 4pt; }
.ing h3 { font: 600 9pt Inter; text-transform: uppercase; letter-spacing: .06em; color: #b5532c; margin: 8pt 0 2pt; }
.ing ul { list-style: none; padding: 0; margin: 0; }
.ing li { padding: 2.5pt 0; border-bottom: 0.4pt dotted #d9cbbd; font-size: 9.8pt; }
.steps { flex: 1; }
.steps ol { margin: 0; padding-left: 14pt; }
.steps li { margin-bottom: 6pt; }
.tips { margin-top: 8pt; font-size: 9.5pt; color: #4a3f38; }
.tips ul { margin: 2pt 0 0; padding-left: 12pt; }
.src { display: flex; align-items: center; gap: 10pt; margin-top: 14pt; padding-top: 8pt; border-top: 0.5pt solid #d9cbbd; font-size: 8.5pt; color: #7a6d63; break-inside: avoid; }
.src img { width: 0.85in; height: 0.85in; }
.draft { position: running(draft); }
"""


def recipe_html(r, root):
    ing = ""
    for s in r["ingredients"]:
        if s["section"]:
            ing += f"<h3>{escape(s['section'])}</h3>"
        ing += "<ul>" + "".join(f"<li>{escape(i)}</li>" for i in s["items"]) + "</ul>"
    steps = "".join(f"<li>{escape(s)}</li>" for s in r["steps"])
    tips = ""
    if r.get("tips"):
        tips = "<div class='tips'><b>Tips</b><ul>" + "".join(f"<li>{escape(t)}</li>" for t in r["tips"]) + "</ul></div>"
    facts = "".join(f"<div><span>{k}</span><b>{escape(v)}</b></div>"
                    for k, v in (("Serves", r.get("servings")), ("Prep", r.get("prep_time")), ("Cook", r.get("cook_time"))) if v)
    who = f"by {escape(r['creator'])}" if r.get("creator") else ""
    if r.get("added_by"):
        who += f" · shared by {escape(r['added_by'])}"
    return f"""
<section class="photo"><img class="bg" src="{root}/{r['cover']}">
  <div class="badge"><img src="{root}/{r['qr']}"><div><b>Scan to watch the original video</b>{who}</div></div></section>
<section class="recipe" id="r-{r['id']}">
  <div class="cat">{escape(r['category'])}</div>
  <h1>{escape(r['title'])}</h1>
  <p class="lede">{escape(r.get('description', ''))}</p>
  <div class="facts">{facts}</div>
  <div class="cols">
    <div class="ing"><h2>Ingredients</h2>{ing}</div>
    <div class="steps"><h2>Instructions</h2><ol>{steps}</ol>{tips}</div>
  </div>
</section>"""


def volume_html(vol, recipes, draft=False):
    root = DOCS.as_uri()
    title = vol.get("title") or ""
    sub = vol.get("subtitle") or ""
    foreword = vol.get("foreword") or ""
    if draft:
        title = title or "Draft"
        sub = f"In progress: {len(recipes)} of {volumes.SIZE} recipes. Title and foreword are written when it fills."

    by_cat = [(c, sorted([r for r in recipes if r["category"] == c], key=lambda r: r["title"].lower()))
              for c in CATEGORIES]
    by_cat = [(c, rs) for c, rs in by_cat if rs]

    toc = "".join(
        f"<h2>{escape(c)}</h2>" + "".join(f"<a href='#r-{r['id']}'>{escape(r['title'])}</a>" for r in rs)
        for c, rs in by_cat)
    body = ""
    for c, rs in by_cat:
        body += f"<section class='divider' id='c-{category_slug(c)}'><h1>{escape(c)}</h1><p>{len(rs)} recipe{'s' if len(rs) != 1 else ''}</p></section>"
        body += "".join(recipe_html(r, root) for r in rs)

    fw = ""
    if foreword:
        fw = "<section class='foreword'><h1>Foreword</h1>" + "".join(
            f"<p>{escape(p.strip())}</p>" for p in foreword.split("\n\n") if p.strip()) + "</section>"

    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><style>{CSS}</style></head><body>
<section class="title-page">
  <p class="book">{escape(CONFIG['site_title'])}</p>
  <div class="vol">Volume {vol['number']}</div>
  <p class="vtitle">{escape(title)}</p>
  <p class="sub">{escape(sub)}</p>
</section>
{fw}
<section class="toc"><h1>Contents</h1>{toc}</section>
{body}
</body></html>"""


def render(vol, recipes, out, draft=False):
    from weasyprint import HTML
    out.parent.mkdir(parents=True, exist_ok=True)
    html = volume_html(vol, recipes, draft)
    doc = HTML(string=html, base_url=str(DOCS)).render()
    if len(doc.pages) % 2:  # printers bind in leaves, so end on an even page
        html = html.replace("</body>", "<section class='blank'>&nbsp;</section></body>")
        doc = HTML(string=html, base_url=str(DOCS)).render()
    pages = len(doc.pages)
    doc.write_pdf(str(out))
    print(f"Wrote {out.relative_to(DOCS.parent)} ({pages} pages)")
    return pages


def build_all():
    closed, open_vol = volumes.state()
    by_id = {r["id"]: r for r in load_recipes()}
    for v in closed:
        out = DOCS / v["pdf"]
        cover = PDF_DIR / f"volume-{v['number']}-cover.pdf"
        if not out.exists():  # frozen: never re-render a finished volume
            render(v, [by_id[i] for i in v["recipe_ids"] if i in by_id], out)
            cover.unlink(missing_ok=True)
        if not cover.exists():
            import build_cover
            build_cover.build(v["number"])
    # Remove stale drafts from volumes that have since closed.
    for old in PDF_DIR.glob("volume-*-draft.pdf"):
        if old.name != f"volume-{open_vol['number']}-draft.pdf":
            old.unlink()
    if open_vol["recipe_ids"] and os.environ.get("BUILD_DRAFT"):
        render(open_vol, [by_id[i] for i in open_vol["recipe_ids"]],
               PDF_DIR / f"volume-{open_vol['number']}-draft.pdf", draft=True)


if __name__ == "__main__":
    build_all()
