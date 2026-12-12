"""Safe media access: validated paths inside dataset/media, creative schemas, frame extraction, cache."""
import hashlib
import json
import subprocess
from io import BytesIO
from pathlib import Path
from typing import List, Optional

from pydantic import BaseModel, Field

from . import config, db

_MIME = {"jpg": "image/jpeg", "png": "image/png", "mp4": "video/mp4"}
_SHA_BY_PATH = {}
MAX_FALLBACK_FRAMES = 6


class ImageDescription(BaseModel):
    scene: str = ""
    people: List[str] = Field(default_factory=list)
    product: str = ""
    objects: List[str] = Field(default_factory=list)
    background: str = ""
    on_screen_text: List[str] = Field(default_factory=list)
    cta_visible: bool = False
    brand_cues: List[str] = Field(default_factory=list)
    tags: List[str] = Field(default_factory=list)


class TimelineEntry(BaseModel):
    start: str = "00:00"
    end: str = "00:00"
    visual: str = ""
    on_screen_text: str = ""
    audio_or_voiceover: str = ""


class VideoDescription(BaseModel):
    duration_s: Optional[float] = None
    timeline: List[TimelineEntry] = Field(default_factory=list)
    product_first_seen: str = ""
    cta_first_seen: str = ""
    opening_hook: str = ""
    tags: List[str] = Field(default_factory=list)


def split_paths(raw):
    """A catalog media_path may list several files (carousel), separated by whitespace/newlines."""
    return str(raw or "").split()


TEMPLATES = {
    "ImageDescription": '{"scene":"","people":[],"product":"","objects":[],"background":"","on_screen_text":[],'
                        '"cta_visible":false,"brand_cues":[],"tags":[]}',
    "VideoDescription": '{"duration_s":0,"timeline":[{"start":"00:00","end":"00:03","visual":"","on_screen_text":"",'
                        '"audio_or_voiceover":""}],"product_first_seen":"","cta_first_seen":"","opening_hook":"","tags":[]}',
}


def substantive(desc):
    """False when a description is an empty shell (rejects useless model output before caching)."""
    if isinstance(desc, VideoDescription):
        return bool(desc.opening_hook or any(t.visual for t in desc.timeline))
    return bool(desc.scene and (desc.tags or desc.on_screen_text or desc.objects))


def sniff(head):
    """Return 'jpg', 'png', 'mp4' from magic bytes, else None."""
    if head[:3] == b"\xff\xd8\xff":
        return "jpg"
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if head[4:8] == b"ftyp":
        return "mp4"
    return None


def resolve_inside_media(path):
    """Resolve to an absolute path that must lie inside dataset/media."""
    base = config.MEDIA_DIR.resolve()
    raw = Path(path)
    p = (raw if raw.is_absolute() else config.DATASET / raw).resolve()
    if base != p and base not in p.parents:
        raise ValueError(f"media path escapes dataset/media: {path}")
    if not p.is_file():
        raise FileNotFoundError(str(path))
    return p


def validate_media(path):
    """Check location, size (< 20 MB) and magic bytes; return bytes, mime, kind and sha256."""
    p = resolve_inside_media(path)
    size = p.stat().st_size
    if size >= config.MAX_MEDIA_BYTES:
        raise ValueError(f"media too large: {size} bytes")
    data = p.read_bytes()
    ext = sniff(data[:16])
    if ext is None:
        raise ValueError("unsupported media type (magic bytes)")
    sha = hashlib.sha256(data).hexdigest()
    _SHA_BY_PATH[str(p)] = sha
    return {"path": str(p), "bytes": data, "mime": _MIME[ext], "ext": ext, "size": size, "sha256": sha,
            "kind": "video" if ext == "mp4" else "image"}


def _segment_boundaries_ms(path):
    """Distinct segment boundaries (ms) of deliveries of ads that use this media file."""
    rel = "media/" + str(path).replace("\\", "/").split("/media/")[-1]
    ads = [a["ad_id"] for a in db.query("ads", "select ad_id from ads where media_path=?", (rel,))]
    if not ads:
        return []
    dels = [d["delivery_id"] for d in db.query(
        "delivery_report", f"select delivery_id from delivery_report where ad_id in ({db.marks(ads)})", ads)]
    if not dels:
        return []
    ms = set()
    for r in db.query("video_segment_metrics", f"select segment_start_ms s, segment_end_ms e from "
                      f"video_segment_metrics where delivery_id in ({db.marks(dels)})", dels):
        ms.update((r["s"], r["e"]))
    return sorted(ms)


def shrink(data, max_side=640):
    """Downscale an image to a JPEG with the longest side <= max_side (cuts vision tokens for the fallback)."""
    from PIL import Image
    img = Image.open(BytesIO(data)).convert("RGB")
    img.thumbnail((max_side, max_side))
    buf = BytesIO()
    img.save(buf, "JPEG", quality=80)
    return buf.getvalue()


def extract_frames(path, times_ms, max_frames=12, max_side=512):
    """Grab JPEG frames at times (ms) with the bundled ffmpeg; returns [(bytes, mime)] aligned to times_ms."""
    import imageio_ffmpeg
    from PIL import Image
    exe = imageio_ffmpeg.get_ffmpeg_exe()
    out = []
    for t in list(times_ms)[:max_frames]:
        proc = subprocess.run([exe, "-v", "error", "-ss", f"{t / 1000:.3f}", "-i", str(path), "-frames:v", "1",
                               "-f", "image2pipe", "-vcodec", "png", "-"], capture_output=True, timeout=60)
        if not proc.stdout:
            continue
        img = Image.open(BytesIO(proc.stdout)).convert("RGB")
        img.thumbnail((max_side, max_side))
        buf = BytesIO()
        img.save(buf, "JPEG", quality=80)
        out.append((buf.getvalue(), "image/jpeg"))
    return out


def fallback_images(info):
    """Images for the text-model fallback: the picture itself, or frames at segment boundaries."""
    if info["kind"] == "image":
        return [(shrink(info["bytes"]), "image/jpeg", "Image")]
    times = _segment_boundaries_ms(info["path"]) or [0, 1000, 3000, 5000, 8000]
    times = sorted(set(times))
    if len(times) > MAX_FALLBACK_FRAMES:  # evenly spaced pick, always keeping the first and last boundary
        step = (len(times) - 1) / (MAX_FALLBACK_FRAMES - 1)
        times = [times[round(i * step)] for i in range(MAX_FALLBACK_FRAMES)]
    frames = extract_frames(info["path"], times)
    return [(b, mime, f"Frame at t={t / 1000:.1f}s") for (b, mime), t in zip(frames, times)]


# --- cache keyed by sha256 (committed: makes runs reproducible and saves quota) ---

def load_cache():
    if config.CREATIVE_CACHE.is_file():
        return json.loads(config.CREATIVE_CACHE.read_text(encoding="utf-8"))
    return {}


def save_cache(cache):
    config.CREATIVE_CACHE.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(cache, ensure_ascii=False, indent=1, sort_keys=True)
    config.CREATIVE_CACHE.write_text(text + "\n", encoding="utf-8", newline="\n")


def cached_description(media_path, cache=None):
    """Return the cached creative description for a catalog media path, or None."""
    cache = load_cache() if cache is None else cache
    p = resolve_inside_media(media_path)
    sha = _SHA_BY_PATH.get(str(p)) or hashlib.sha256(p.read_bytes()).hexdigest()
    _SHA_BY_PATH[str(p)] = sha
    entry = cache.get(sha)
    return entry["description"] if entry else None
