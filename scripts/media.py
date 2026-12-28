"""Download a social video, pull still frames, and transcribe the audio."""
import json
import os
import subprocess
from pathlib import Path

import yt_dlp


class MediaError(Exception):
    pass


def download(url, workdir):
    """Download the video (or images for photo posts) plus its caption/metadata.

    Instagram and Facebook often refuse anonymous downloads from cloud servers.
    If a YTDLP_COOKIES file is present (exported from a logged-in browser), it is used.
    """
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    opts = {
        "outtmpl": str(workdir / "video.%(ext)s"),
        "format": "bv*[height<=1920]+ba/b[height<=1920]/bv*+ba/b",
        "merge_output_format": "mp4",
        "writesubtitles": True,
        "writeautomaticsub": True,
        "subtitleslangs": ["en.*", "en"],
        "subtitlesformat": "vtt",
        "writethumbnail": True,
        "noplaylist": True,
        "quiet": True,
        "noprogress": True,
        "no_warnings": True,
        "retries": 3,
    }
    cookies = os.environ.get("YTDLP_COOKIES_FILE")
    if cookies and Path(cookies).exists():
        opts["cookiefile"] = cookies
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
    except yt_dlp.utils.DownloadError as e:
        raise MediaError(f"Couldn't download the video: {e}") from e

    if info.get("_type") == "playlist" and info.get("entries"):
        info = info["entries"][0]

    video = next((p for p in workdir.glob("video.*")
                  if p.suffix.lower() in (".mp4", ".mkv", ".webm", ".mov")), None)
    thumb = next((p for p in workdir.glob("video.*")
                  if p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp")), None)
    subs = ""
    for vtt in workdir.glob("*.vtt"):
        subs += vtt_to_text(vtt.read_text(errors="ignore")) + "\n"

    meta = {
        "title": info.get("title") or "",
        "description": info.get("description") or "",
        "uploader": info.get("uploader") or info.get("channel") or info.get("creator") or "",
        "uploader_url": info.get("uploader_url") or info.get("channel_url") or "",
        "duration": info.get("duration") or 0,
        "webpage_url": info.get("webpage_url") or url,
        "platform": info.get("extractor_key") or "",
    }
    if not video and not thumb:
        raise MediaError("The post downloaded, but it had no video or picture in it.")
    return {"meta": meta, "video": video, "thumbnail": thumb, "subtitles": subs.strip()}


def vtt_to_text(vtt):
    lines, last = [], None
    for line in vtt.splitlines():
        line = line.strip()
        if not line or line == "WEBVTT" or "-->" in line or line.isdigit() or line.startswith(("Kind:", "Language:", "NOTE")):
            continue
        if line != last:
            lines.append(line)
        last = line
    return " ".join(lines)


def probe_duration(video):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(video)],
        capture_output=True, text=True, check=True).stdout
    return float(json.loads(out)["format"].get("duration") or 0)


def detect_crop(video):
    """Find black letterbox bars (e.g. a landscape clip inside a vertical video). Returns an
    ffmpeg crop filter like 'crop=1080:608:0:656,' or '' when there is nothing to crop."""
    import re
    from collections import Counter
    try:
        out = subprocess.run(
            ["ffmpeg", "-hide_banner", "-i", str(video), "-vf", "cropdetect=24:2:0", "-t", "20",
             "-f", "null", "-"], capture_output=True, text=True).stderr
        dims = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                               "stream=width,height", "-of", "csv=p=0", str(video)],
                              capture_output=True, text=True).stdout.strip().split(",")
        W, H = int(dims[0]), int(dims[1])
    except Exception:
        return ""
    crops = Counter(re.findall(r"crop=(\d+:\d+:\d+:\d+)", out))
    if not crops:
        return ""
    w, h, x, y = map(int, crops.most_common(1)[0][0].split(":"))
    # Only crop real bars (more than 12% of the frame), never a sliver.
    if w * h > 0.88 * W * H or w < 200 or h < 200:
        return ""
    return f"crop={w}:{h}:{x}:{y},"


def extract_frames(video, workdir, count=None, width=768, crop=None):
    """Evenly spaced stills across the video. Returns [(seconds, path)]."""
    if crop is None:
        crop = detect_crop(video)
    duration = probe_duration(video)
    if count is None:
        count = int(min(20, max(8, duration / 4)))
    frames = []
    for i in range(count):
        # Skip the very first/last instants (black frames, end cards) but keep the tail,
        # since the finished dish is usually shown near the end.
        t = duration * (0.02 + 0.97 * i / max(count - 1, 1))
        t = min(t, max(duration - 0.3, 0))
        out = Path(workdir) / f"frame_{i:02d}.jpg"
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", str(video),
             "-frames:v", "1", "-vf", f"{crop}scale={width}:-2", "-q:v", "4", str(out)],
            check=True)
        if out.exists():
            frames.append((t, out))
    return frames


def save_full_frame(video, seconds, out_path, crop=None):
    """Grab one frame at full resolution for the cover photo (letterbox bars cropped off)."""
    if crop is None:
        crop = detect_crop(video)
    vf = ["-vf", crop.rstrip(",")] if crop else []
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{seconds:.2f}", "-i", str(video),
         "-frames:v", "1", *vf, "-q:v", "2", str(out_path)],
        check=True)


def transcribe(video):
    """Speech to text with a small local Whisper model (runs on CPU, no API cost)."""
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        return ""
    model_name = os.environ.get("WHISPER_MODEL", "base")
    try:
        import numpy as np
        # Decode with ffmpeg ourselves (16 kHz mono float) rather than through PyAV.
        pcm = subprocess.run(
            ["ffmpeg", "-loglevel", "error", "-i", str(video), "-vn", "-ac", "1", "-ar", "16000",
             "-f", "f32le", "-"], capture_output=True, check=True).stdout
        audio = np.frombuffer(pcm, dtype=np.float32)
        if audio.size < 16000:
            return ""
        model = WhisperModel(model_name, device="cpu", compute_type="int8")
        segments, _ = model.transcribe(audio, vad_filter=True)
        return " ".join(s.text.strip() for s in segments).strip()
    except Exception as e:  # no audio track, corrupt audio, etc.
        print(f"  transcription skipped: {e}")
        return ""


def fetch_webpage(url, workdir):
    """Recipe blogs and other web pages: pull the recipe text (JSON-LD when present) and main photo."""
    import html as htmlmod
    import re
    import requests
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    try:
        r = requests.get(url, timeout=30, headers={
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/605.1.15 "
                          "(KHTML, like Gecko) Version/17.0 Safari/605.1.15"})
        r.raise_for_status()
    except Exception as e:
        raise MediaError(f"Couldn't open the page: {e}") from e
    page = r.text

    def og(prop):
        m = re.search(rf'<meta[^>]+(?:property|name)=["\']{prop}["\'][^>]+content=["\']([^"\']+)', page, re.I) \
            or re.search(rf'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|name)=["\']{prop}["\']', page, re.I)
        return htmlmod.unescape(m.group(1)) if m else ""

    recipe_ld = ""
    for block in re.findall(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', page, re.S | re.I):
        if '"Recipe"' in block:
            recipe_ld = block.strip()[:15000]
            break
    text = re.sub(r"<(script|style|nav|header|footer)[^>]*>.*?</\1>", " ", page, flags=re.S | re.I)
    text = htmlmod.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text))).strip()

    thumb = None
    img_url = og("og:image")
    if img_url:
        try:
            img = requests.get(requests.compat.urljoin(url, img_url), timeout=30)
            img.raise_for_status()
            thumb = workdir / "page_image"
            thumb.write_bytes(img.content)
        except Exception:
            thumb = None
    if not thumb:
        raise MediaError("The page had no photo to use as a cover.")
    title = og("og:title") or (re.search(r"<title>(.*?)</title>", page, re.S | re.I) or [None, ""])[1]
    meta = {
        "title": htmlmod.unescape(title).strip(),
        "description": (f"Structured recipe data from the page:\n{recipe_ld}\n\n" if recipe_ld else "")
                       + f"Page text:\n{text[:12000]}",
        "uploader": og("og:site_name") or requests.utils.urlparse(url).netloc,
        "uploader_url": "",
        "duration": 0,
        "webpage_url": r.url,
        "platform": "Web",
    }
    return {"meta": meta, "video": None, "thumbnail": thumb, "subtitles": ""}
