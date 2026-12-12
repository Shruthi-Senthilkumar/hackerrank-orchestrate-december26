"""Describe every catalog image/video once and cache results by sha256 (code/creative_cache/creatives.json)."""
import argparse
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "code"))
from agent import config, db, llm, media  # noqa: E402

IMAGE_PROMPT = (
    "Describe this ad image for a marketing analyst. Fill: scene; people (who is shown, what they do); product; "
    "objects; background; on_screen_text (every visible text line, verbatim, one list item per line); "
    "cta_visible (true only if a call-to-action button or phrase is visible); brand_cues (logos, colours, packaging); "
    "tags (5-10 short labels of things viewers see). Describe only what is visible; do not guess."
)
VIDEO_PROMPT = (
    "Describe this ad video for a marketing analyst. Fill: duration_s; timeline (consecutive entries with "
    "start and end as mm:ss measured from the start of the video, visual, on_screen_text verbatim, "
    "audio_or_voiceover verbatim or described); product_first_seen and cta_first_seen (mm:ss, or empty if never); "
    "opening_hook (what happens in the first 3 seconds); tags (5-10 short labels). "
    "Describe only what is visible or audible; do not guess."
)


def catalog_files():
    """Distinct media files -> list of ad ids using them, most-delivered first."""
    files = {}
    for r in db.query("ads", "select ad_id, media_path from ads where media_path is not null order by ad_id"):
        for p in media.split_paths(r["media_path"]):
            files.setdefault(p, []).append(r["ad_id"])
    used = {r["ad_id"]: r["n"] for r in db.query("delivery_report", "select ad_id, count(*) n from delivery_report group by ad_id")}
    ranked = sorted(files, key=lambda p: (-sum(used.get(a, 0) for a in files[p]), p))
    return {p: files[p] for p in ranked}


def process(rel, ad_ids, cache, stats):
    try:
        info = media.validate_media(rel)
    except (ValueError, FileNotFoundError) as e:
        stats["failed"].append((rel, str(e)[:80]))
        return None
    sha = info["sha256"]
    if sha in cache:
        entry = cache[sha]
        if rel not in entry["media_paths"]:
            entry["media_paths"].append(rel)
        stats["cached"] += 1
        return entry
    schema, prompt = ((media.VideoDescription, VIDEO_PROMPT) if info["kind"] == "video"
                      else (media.ImageDescription, IMAGE_PROMPT))
    try:
        desc = llm.describe_media(rel, schema, prompt, max_tokens=8192 if info["kind"] == "video" else 3000)
    except Exception as e:  # noqa: BLE001
        stats["failed"].append((rel, f"{type(e).__name__}: {str(e)[:100]}"))
        return None
    cache[sha] = {"media_paths": [rel], "ad_ids": ad_ids, "kind": info["kind"],
                  "description": desc.model_dump(), "model": llm.LAST_VISION_MODEL}
    media.save_cache(cache)
    stats["done"] += 1
    return cache[sha]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--first", action="store_true", help="only 1 image and 1 video, print compact JSON")
    args = ap.parse_args()
    files = catalog_files()
    cache = media.load_cache()
    stats = {"done": 0, "cached": 0, "failed": []}
    if args.first:
        picked = []
        for kind in ("jpg", "mp4"):
            rel = next(p for p in files if p.lower().endswith(kind))
            picked.append(rel)
        for rel in picked:
            entry = process(rel, files[rel], cache, stats)
            print(rel, json.dumps(entry["description"] if entry else None, ensure_ascii=False)[:1800])
    else:
        for rel in files:
            process(rel, files[rel], cache, stats)
            if llm.vision_exhausted():
                print("vision quota exhausted: stopping; rerun later to resume")
                break
        media.save_cache(cache)
    print(f"done={stats['done']} cached={stats['cached']} failed={len(stats['failed'])} total={len(files)}")
    for rel, why in stats["failed"][:10]:
        print("FAILED", rel, why)


if __name__ == "__main__":
    main()
