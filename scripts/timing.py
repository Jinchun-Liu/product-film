"""Measure shot boundaries in a product-film CSV. This audits the plan, not the edit."""
import argparse
import csv
import json
from fractions import Fraction
from pathlib import Path

from board import load_plan


def audit(rows, fps, frames=None, max_cuts=None):
    if fps <= 0 or (max_cuts is not None and max_cuts < 0):
        raise ValueError("帧率须为正，切换数须为非负数")
    takes = []
    for row in rows:
        if not takes or takes[-1]["take"] != row["take"]:
            takes.append(dict(take=row["take"], start=row["start"]))
        takes[-1]["end"] = row["end"]
    for take in takes:
        take["seconds"] = round(float((take["end"] - take["start"]) / fps), 6)
    cuts = [t["start"] for t in takes[1:]]
    end = takes[-1]["end"]
    errors = []
    if frames is not None and end != frames:
        errors.append(f"总长 {end} 帧，约定 {frames} 帧")
    if max_cuts is not None and len(cuts) > max_cuts:
        errors.append(f"切换 {len(cuts)} 次，上限 {max_cuts} 次")
    return dict(fps=str(fps), frames=end, seconds=round(float(end / fps), 6),
                takes=takes, cuts=len(cuts), cut_frames=cuts, errors=errors)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("plan", type=Path)
    p.add_argument("--fps", required=True, help="30 或 30000/1001")
    p.add_argument("--frames", type=int)
    p.add_argument("--max-cuts", type=int)
    args = p.parse_args()
    try:
        result = audit(load_plan(args.plan), Fraction(args.fps), args.frames, args.max_cuts)
    except (ValueError, OSError, ZeroDivisionError, csv.Error, OverflowError) as e:
        p.error(str(e))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if result["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
