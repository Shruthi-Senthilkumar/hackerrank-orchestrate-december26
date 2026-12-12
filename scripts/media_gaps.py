"""Count scored cases whose evidence involves an ad whose media is not in creatives.json yet."""
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "code"))
from agent import config, media, tools  # noqa: E402


def gaps(input_csv=None):
    cache = media.load_cache()
    missing_paths = set()
    case_gaps = {}
    path = input_csv or config.DEFAULT_INPUT
    with open(path, encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            scopes = [s["scope_id"] for s in tools.get_case_scopes(r["case_id"])]
            ads = {d["ad_id"] for d in tools.get_deliveries(scopes, r["as_of"])}
            for a in sorted(ads):
                ad = tools.get_ad(a)
                for p in ad["media_paths"]:
                    if media.cached_description(p, cache) is None:
                        missing_paths.add(p)
                        case_gaps.setdefault(r["case_id"], set()).add(a)
    return case_gaps, missing_paths


if __name__ == "__main__":
    cg, mp = gaps()
    print(f"cases with an un-inspected ad: {len(cg)} of 500; missing media files: {len(mp)}")
