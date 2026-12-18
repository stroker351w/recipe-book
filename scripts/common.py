"""Shared paths, categories and small helpers."""
import json
import re
import unicodedata
from pathlib import Path
from urllib.parse import urlparse, urlunparse, parse_qsl, urlencode

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
RECIPES_DIR = DATA / "recipes"
DOCS = ROOT / "docs"
MEDIA = DOCS / "media"
PDF_DIR = DOCS / "pdf"
VOLUMES_FILE = DATA / "volumes.json"
FAILED_FILE = DATA / "failed.json"
CONFIG = json.loads((ROOT / "config.json").read_text())

# Commonly used cookbook sections, in the order they appear on the site and in the book.
CATEGORIES = [
    "Breakfast & Brunch",
    "Appetizers & Snacks",
    "Soups & Stews",
    "Salads",
    "Pasta & Noodles",
    "Chicken & Poultry",
    "Beef, Pork & Lamb",
    "Seafood",
    "Vegetarian Mains",
    "Side Dishes",
    "Breads & Baking",
    "Desserts",
    "Drinks",
    "Sauces, Dips & Dressings",
]

ALLOWED_HOSTS = (
    "tiktok.com", "tiktokv.com", "instagram.com", "facebook.com", "fb.watch", "fb.com", "fb.me",
    "youtube.com", "youtu.be", "pinterest.com", "pin.it",
)


def slugify(text, max_len=60):
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower()
    return text[:max_len].strip("-") or "recipe"


def category_slug(cat):
    return slugify(cat.replace("&", "and"))


def normalize_url(url):
    """Strip tracking params so the same video shared twice counts as a duplicate."""
    url = url.strip()
    p = urlparse(url)
    host = p.netloc.lower().removeprefix("www.").removeprefix("m.")
    keep = []
    for k, v in parse_qsl(p.query):
        # YouTube needs v=, Facebook watch needs v= too; drop everything else.
        if k in ("v", "story_fbid", "id"):
            keep.append((k, v))
    path = p.path.rstrip("/")
    return urlunparse(("https", host, path, "", urlencode(keep), ""))


def host_allowed(url):
    host = urlparse(url).netloc.lower()
    return any(host == h or host.endswith("." + h) for h in ALLOWED_HOSTS)


def load_json(path, default):
    try:
        return json.loads(Path(path).read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def save_json(path, data):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def load_recipes():
    """All recipes, oldest first (seq order)."""
    recipes = [load_json(p, None) for p in sorted(RECIPES_DIR.glob("*.json"))]
    return sorted([r for r in recipes if r], key=lambda r: r["seq"])
