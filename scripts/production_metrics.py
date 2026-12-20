"""Summarize approved production receipts. No media processing or filesystem writes."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import re


def require(valid, message):
    if not valid:
        raise ValueError(message)


def instant(value):
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    require(result.utcoffset() is not None, "Timestamps require an explicit time zone")
    return result


def summarize(log):
    start, end = (instant(log[k]) for k in ("started", "checked"))
    elapsed = (end - start).total_seconds()
    require(elapsed > 0, "Invalid production window")
    planned = set()
    for shot, first, last in log["ranges"]:
        require(isinstance(shot, str) and shot.strip(), "Missing shot ID")
        require(type(first) is int and type(last) is int and first <= last, "Bad inclusive range")
        for f in range(first, last + 1):
            key = (shot, f)
            require(key not in planned, f"Overlapping range {key}")
            planned.add(key)
    require(planned, "No planned exposures")
    seen, repeats = {}, 0
    for r in log["accepted"]:
        shot, frame, sha = r["shot"], r["frame"], r["sha256"]
        key = (shot, frame)
        require(type(frame) is int and key in planned, f"Unplanned frame {key}")
        require(re.fullmatch(r"[0-9a-fA-F]{64}", sha), f"Bad receipt for {key}")
        sha = sha.lower()
        if key in seen:
            require(seen[key] == sha, f"Two approvals disagree at {key}")
            repeats += 1
        seen[key] = sha
    missing = sorted(planned.difference(seen))
    samples = log.get("cache_allocated_bytes", [])
    require(all(type(s) is int and s >= 0 for s in samples), "Negative or invalid cache sample")
    return {
        "all_approved": not missing,
        "approved": len(seen),
        "expected": len(planned),
        "duplicate_records": repeats,
        "unapproved": len(missing),
        "first_gaps": missing[:20],
        "elapsed_s": round(elapsed, 6),
        "effective_fpm": round(60 * len(seen) / elapsed, 6),
        "observed_peak_cache_bytes": max(samples, default=None),
        "ending_cache_bytes": samples[-1] if samples else None,
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("manifest", type=Path, help="UTF-8 JSON, one version and one stage")
    result = summarize(json.loads(p.parse_args().manifest.read_text(encoding="utf-8-sig")))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["all_approved"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
