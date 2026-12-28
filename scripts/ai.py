"""Claude calls: turn video evidence into a recipe, and write volume titles/forewords."""
import base64
import json

import anthropic

from common import CATEGORIES, CONFIG

MODEL = CONFIG.get("model", "claude-opus-5-5")
_client = None


def client():
    global _client
    if _client is None:
        _client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY
    return _client


def _call_json(content, schema, system, max_tokens=16000, effort="medium"):
    """One structured-output request. Uses server-side refusal fallbacks when available."""
    kwargs = dict(
        model=MODEL,
        max_tokens=max_tokens,
        system=system,
        messages=[{"role": "user", "content": content}],
        output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
    )
    try:
        resp = client().beta.messages.create(
            betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs)
    except anthropic.BadRequestError:
        resp = client().messages.create(**kwargs)
    if resp.stop_reason == "refusal":
        raise RuntimeError("Claude declined to process this post.")
    text = "".join(b.text for b in resp.content if b.type == "text")
    return json.loads(text)


RECIPE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["is_recipe", "not_recipe_reason", "title", "description", "category",
                 "servings", "prep_time", "cook_time", "ingredients", "steps", "tips",
                 "cover_frame", "creator"],
    "properties": {
        "is_recipe": {"type": "boolean"},
        "not_recipe_reason": {"type": "string"},
        "title": {"type": "string"},
        "description": {"type": "string"},
        "category": {"type": "string", "enum": CATEGORIES},
        "servings": {"type": "string"},
        "prep_time": {"type": "string"},
        "cook_time": {"type": "string"},
        "ingredients": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["section", "items"],
                "properties": {
                    "section": {"type": "string"},
                    "items": {"type": "array", "items": {"type": "string"}},
                },
            },
        },
        "steps": {"type": "array", "items": {"type": "string"}},
        "tips": {"type": "array", "items": {"type": "string"}},
        "cover_frame": {"type": "integer"},
        "creator": {"type": "string"},
    },
}

RECIPE_SYSTEM = """You turn short cooking videos from TikTok, Instagram and Facebook into clean, \
cookbook-quality recipes for a family recipe book.

You get the post's caption, the creator's name, a speech transcript, any on-screen captions, \
and numbered still frames from across the video.

Rules:
- Be faithful to the video. Use amounts and times that are said, shown on screen or written in the caption.
- When the video skips an amount, give a sensible estimate a home cook can follow and prefix it with "~" \
(for example "~1 tbsp olive oil"). Never leave an ingredient without an amount unless it is "to taste".
- Use US measurements. Write each ingredient as "amount unit ingredient, prep" (e.g. "2 cloves garlic, minced").
- Group ingredients into sections only when the recipe has distinct parts (e.g. "Sauce", "Marinade"); \
otherwise use one section with an empty section name.
- Steps are short imperative sentences, one action or stage per step, with heat levels and times.
- Title: a clear, appetizing cookbook title, not the creator's clickbait caption. No emojis.
- Description: one or two warm sentences about the dish.
- Category: pick the single best fit from the list.
- servings/prep_time/cook_time: short strings like "4", "15 min", "1 hr 10 min"; estimate if unstated.
- tips: up to 3 useful notes from the video (substitutions, make-ahead, doneness cues). Empty if none.
- cover_frame: the number of the frame that best shows the FINISHED dish, plated or served, \
in focus and appetizing. This photo prints full-page in a cookbook, so the food must be the subject. \
Never pick a frame where a person, a face, a kitchen, a phone screen or scenery is the main subject, \
and avoid raw ingredients, blur, and big text overlays when any cleaner food frame exists.
- creator: the creator's display name or handle.
- If the post is not a recipe at all (no dish is cooked or assembled), set is_recipe false, explain briefly \
in not_recipe_reason, and fill the other fields with empty values."""


def extract_recipe(meta, transcript, subtitles, frames):
    """frames: [(seconds, Path)]. Returns the parsed recipe dict."""
    content = []
    for i, (t, path) in enumerate(frames):
        content.append({"type": "text", "text": f"Frame {i} (at {int(t // 60)}:{int(t % 60):02d})"})
        content.append({"type": "image", "source": {
            "type": "base64", "media_type": "image/jpeg",
            "data": base64.standard_b64encode(path.read_bytes()).decode()}})
    content.append({"type": "text", "text": (
        f"Platform: {meta.get('platform')}\n"
        f"Creator: {meta.get('uploader')}\n"
        f"Post title: {meta.get('title')}\n\n"
        f"Caption / description:\n{meta.get('description') or '(none)'}\n\n"
        f"Speech transcript:\n{transcript or '(no speech detected)'}\n\n"
        f"On-screen / auto captions:\n{subtitles or '(none)'}\n\n"
        "Write the recipe."
    )})
    return _call_json(content, RECIPE_SCHEMA, RECIPE_SYSTEM)


VOLUME_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["title", "subtitle", "foreword"],
    "properties": {
        "title": {"type": "string"},
        "subtitle": {"type": "string"},
        "foreword": {"type": "string"},
    },
}

VOLUME_SYSTEM = f"""You name and introduce volumes of a family recipe book that {" and ".join(CONFIG["people"])} \
build together from cooking videos they send each other on social media.

- title: a short, warm, memorable title (2 to 5 words) that captures this volume's personality, \
drawn from what is actually in it (dominant flavors, seasons, a standout dish, the mood). \
Do not include the word "Volume" or a number; that is added separately. No emojis. \
It must differ clearly from the earlier volume titles you are shown.
- subtitle: one short line, e.g. "100 recipes from our kitchen, 2025 to 2026".
- foreword: 250 to 350 words in the voice of {" and ".join(CONFIG["people"])} together ("we"), \
in plain paragraphs separated by blank lines. Summarize what this volume holds: the mix of categories, \
a few standout recipes by name, any themes you notice, and the habit of sending each other recipes. \
Warm and specific, not generic. Do not invent personal stories or facts beyond what the recipe list shows."""


def write_volume_intro(number, recipes, earlier_titles, date_range, keep_title=None):
    lines = [f"- {r['title']} ({r['category']}): {r.get('description', '')}" for r in recipes]
    text = (
        f"This is Volume {number}. Recipes were added {date_range}.\n"
        f"Earlier volume titles: {', '.join(earlier_titles) if earlier_titles else '(none, this is the first)'}\n\n"
        f"The {len(recipes)} recipes in this volume:\n" + "\n".join(lines)
    )
    if keep_title:
        text += (f"\n\nThis volume's title is already chosen: \"{keep_title}\". Return exactly that title, "
                 "and write the subtitle and foreword to fit it. Only name recipes from the list above.")
    return _call_json([{"type": "text", "text": text}], VOLUME_SCHEMA, VOLUME_SYSTEM, max_tokens=4000)


COVER_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["best_frame", "score", "reason", "dish_box"],
    "properties": {
        "best_frame": {"type": "integer"},
        "dish_box": {
            "type": "object",
            "additionalProperties": False,
            "required": ["left", "top", "right", "bottom"],
            "properties": {k: {"type": "number"} for k in ("left", "top", "right", "bottom")},
        },
        "score": {"type": "integer"},
        "reason": {"type": "string"},
    },
}

COVER_SYSTEM = """You pick the cover photo for a recipe in a printed family cookbook. The photo fills a \
whole 8.5 x 11 inch page, so the finished dish must be the clear subject: plated, served or just out of \
the oven, in focus, well lit and appetizing. Rank frames down for: a person or face as the main subject, \
kitchens or scenery, raw ingredients or mid-prep mess, motion blur, big text overlays or captions, \
black bars, phone screens. A person may appear only at the edge, never as the subject. Pick the single best frame and score it 1 to 10 as a cookbook cover \
(10 = magazine quality food shot, 5 = usable, 1 = no food visible), scoring the photo as it will look \
after cropping to dish_box.
dish_box: where the finished dish is in the chosen frame, as fractions of its width and height \
(0 = left/top edge, 1 = right/bottom edge), drawn tightly around the food itself (the plate, bowl or pan holding it), with no extra margin. The \
printed photo is cropped to this box, so leave out faces, hands where possible, and captions."""


def pick_cover(title, frames):
    """frames: [(seconds, Path)]. Returns {'best_frame', 'score', 'reason'}."""
    content = []
    for i, (t, path) in enumerate(frames):
        content.append({"type": "text", "text": f"Frame {i}"})
        content.append({"type": "image", "source": {
            "type": "base64", "media_type": "image/jpeg",
            "data": base64.standard_b64encode(path.read_bytes()).decode()}})
    content.append({"type": "text", "text": f"Recipe: {title}. Which frame is the best cover?"})
    return _call_json(content, COVER_SCHEMA, COVER_SYSTEM, max_tokens=2000, effort="low")
