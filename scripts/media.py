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


def extract_frames(video, workdir, count=None, width=768):
    """Evenly spaced stills across the video. Returns [(seconds, path)]."""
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
             "-frames:v", "1", "-vf", f"scale={width}:-2", "-q:v", "4", str(out)],
            check=True)
        if out.exists():
            frames.append((t, out))
    return frames


def save_full_frame(video, seconds, out_path):
    """Grab one frame at full resolution for the cover photo."""
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{seconds:.2f}", "-i", str(video),
         "-frames:v", "1", "-q:v", "2", str(out_path)],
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
