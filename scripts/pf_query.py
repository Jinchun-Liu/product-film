"""Rank related evidence, keeping failed trials and unreviewed material out by default."""

import re
from collections import Counter
from pathlib import Path

import pf_terms as lex
from pf_store import dump, safe_output, textpath

WEIGHTS = {
    "method": 15,
    "component": 8,
    "transition": 9,
    "beat": 8,
    "shot": 7,
    "asset": 6,
    "validation": 6,
    "work": 4,
    "section": 3,
    "layer": 0,
    "keyframe": 1,
    "note": 0,
}

_BV = re.compile(r"BV[0-9a-z]{10}", re.I)
_SPECIFIC = re.compile(
    r"r6|impulse|实测|验收|参数|\d+(?:\.\d+)?\s*(?:hz|fps|px|mm|帧|秒|度|°|ms|db|%)", re.I
)
_UNIT_SPACE = re.compile(r"(?<=\d)\s+(?=hz|fps|px|mm|帧|秒|度|°|ms|db|%)", re.I)


def _fold(s):
    return _UNIT_SPACE.sub("", s.casefold())


def _order(hits, byid, query, exact, needle):
    """Use a representative per source before repeats. Keep numeric or identity lookups literal."""
    if needle:
        return sorted(hits, key=lambda x: (-x[1]["hash_similarity"], -x[0], x[1]["id"]))
    named = _BV.fullmatch(query)
    targeted = _SPECIFIC.search(query)

    def key(item):
        score, hit = item
        rid = hit["id"]
        row = byid[rid]
        k = row["kind"]
        work = row["id"] if k == "work" else row["work_id"]
        film = byid.get(work, {}).get("data", {})
        order = film.get("order", 99999)
        if not isinstance(order, (int, float)):
            order = 99999
        tie = (order, row.get("start") or 0, rid)
        approved = row["status"] == "accepted"
        if named:
            own = work.casefold() == "work:" + query
            return (not approved, not own, {"work": 0, "shot": 1}.get(k, 2), *tie)
        sample = work.startswith("work:BV")
        if rid.casefold() == query or rid in exact:
            group = 0
        elif targeted:
            # Project lookups should not return methods that merely cite a project first.
            group = 1
            if work in ("work:r6-50", "work:impulse-a") and re.search(r"r6|impulse", query):
                score += 45 + (25 if k == "work" else 0)
            if "实测" in query and k == "validation":
                score += 35
        elif sample:
            group = {"shot": 1, "work": 2}.get(k, 3)
            if k == "shot":
                score += (6 if row["image"] else 0) + (4 if row["data"].get("study") else 0)
        else:
            group = 4
            if work in ("work:r6-50", "work:impulse-a"):
                score -= 10
        return (not approved, group, -score, *tie)

    ranked = sorted(hits, key=key)
    if named or targeted:
        return ranked
    seen = Counter()

    def alternate(item):
        hit = item[1]
        tier = key(item)[:2]
        if tier[1] != 1:
            return (*tier, 0)
        film = byid[hit["id"]]["work_id"]
        seen[(tier, film)] += 1
        return (*tier, seen[(tier, film)])

    return sorted(ranked, key=alternate)


def stamp(t):
    return "" if t is None else f"{int(t // 60):02}:{t % 60:06.3f}"


def compact(r):
    entry = {
        k: r.get(k)
        for k in (
            "id",
            "kind",
            "title",
            "work",
            "work_id",
            "url",
            "start",
            "end",
            "play_url",
            "image",
            "summary",
            "stage",
            "status",
            "tags",
            "domains",
        )
        if r.get(k) not in ("", None, [])
    }
    if r.get("start") is not None:
        entry["timecode"] = stamp(r["start"]) + "–" + stamp(r["end"])
    for k in (
        "method",
        "study",
        "rhythm",
        "params",
        "source",
        "motion",
        "camera",
        "fx",
        "art",
        "use",
        "action",
        "check",
        "graphics",
        "sound",
        "command",
        "reason",
        "conditions",
        "evidence",
        "problem",
        "correction",
        "visual_check",
        "missing",
        "conflict",
    ):
        if r["data"].get(k):
            entry[k] = r["data"][k]
    return entry


def search(
    lib,
    words="",
    *,
    kind=None,
    status="accepted",
    stage=None,
    motion=None,
    image=None,
    domain=None,
    facets=(),
    limit=8,
    tags=(),
):
    from pf_scan import distance, image_hash

    rows = lib.catalog()
    needle = image_hash(Path(image)) if image else ""
    original = words
    only_refs = bool(re.match(r"^(?:样片|参考片)(?:\s|$)", words.strip()))
    if only_refs:
        words = re.sub(r"^(?:样片|参考片)(?:\s+|$)", "", words.strip())
    query = _fold(lex.normalize(words).strip())
    terms = query.split()
    byid = {r["id"]: r for r in rows}
    mids = set(lex.method_ids(words))
    mids.update(
        m["id"] for m in lex.METHODS if words and words.casefold() in (a.casefold() for a in m["aliases"])
    )
    exact = set()
    for r in rows:
        if (
            r["kind"] == "method"
            and query
            and (query == _fold(r["title"]) or query in [_fold(t) for t in r["aliases"]])
        ):
            mids.add(r["id"])
            exact.add(r["id"])
    moves = {
        "推近": "径向外扩",
        "推进": "径向外扩",
        "后拉": "径向内收",
        "拉远": "径向内收",
        "右移": "向右",
        "左移": "向左",
        "上移": "向上",
        "下移": "向下",
        "向右": "向右",
        "向左": "向左",
        "静止": "低运动",
    }
    results = []
    for r in rows:
        k = r["kind"]
        d = r["data"]
        work = r["id"] if k == "work" else r["work_id"]
        if only_refs and not work.startswith("work:BV"):
            continue
        if _BV.fullmatch(query) and work.casefold() != "work:" + query:
            continue
        study = d.get("study") if isinstance(d.get("study"), dict) else {}
        if (
            kind
            and k != kind
            or stage
            and r["stage"] != stage
            or status != "all"
            and r["status"] != status
        ):
            continue
        if domain and domain not in r["domains"] or not set(tags) <= set(r["tags"]):
            continue
        if any(v not in r["facets"].get(axis, []) for axis, v in facets):
            continue
        if motion and not any(
            t
            in " ".join(
                [
                    d.get("motion", ""),
                    *r["tags"],
                    d.get("camera", ""),
                    d.get("action", ""),
                    str(study.get("camera", "")),
                ]
            )
            for t in {motion, moves.get(motion, motion)}
        ):
            continue
        rank = WEIGHTS.get(k, 0) + r["quality"] * 3 + (6 if r["status"] == "accepted" else 0)
        method = mids.intersection(r["links"])
        if query:
            head = _fold(lex.normalize(r["title"]))
            w = byid.get(r["work_id"], {})
            names = " ".join(
                [
                    *r["tags"],
                    *r["domains"],
                    *r["aliases"],
                    work,
                    *w.get("aliases", []),
                    str(w.get("data", {}).get("source_id", "")),
                ]
            )
            fields = lex.normalize(
                names
                + " "
                + r["summary"]
                + " "
                + r["work"]
                + " "
                + r["id"]
                + " "
                + dump(d)
                + " "
                + dump(r["facets"])
            )
            names, fields = _fold(names), _fold(fields)
            related = " ".join(byid[mid]["title"] for mid in method if mid in byid)
            if r["id"] in mids:
                if len(terms) > 1 and not all(
                    t in fields or t in head or t in names.casefold() for t in terms
                ):
                    continue
                rank += 100
            elif method and (
                len(terms) == 1 or all(t in fields or t in head or t in related.casefold() for t in terms)
            ):
                rank += {"shot": 62, "beat": 64, "component": 58, "transition": 55, "validation": 50}.get(
                    k, 30
                ) + len(method)
            elif not all(t in fields or t in head or t in names.casefold() for t in terms):
                continue
            rank += sum(14 * (t in head) + 6 * (t in names.casefold()) + 2 * (t in fields) for t in terms)
            if head == query:
                rank += 25
        if motion and d.get("motion"):
            rank += 15
        similarity = None
        if needle:
            codes = list(d.get("hashes", [])) + list(d.get("focus_hashes", []))
            if r["image"] and r["kind"] in ("beat", "keyframe", "transition"):
                codes.append(image_hash(textpath(lib.require(r["id"])["image"], lib.home)))
            if not codes:
                continue
            similarity = round(1 - min(distance(needle, h) for h in codes), 4)
            rank += similarity * 2000
        result = compact(r)
        if similarity is not None:
            result["hash_similarity"] = similarity
        results.append((rank, result))
    results = _order(results, byid, query, exact, needle)
    out = []
    seen = set()
    for score, r in results:
        key = r.get("image") if needle else None
        if key and key in seen:
            continue
        if key:
            seen.add(key)
        out.append(r)
    return dict(
        query=original,
        normalized=lex.normalize(original),
        methods=sorted(mids),
        total=len(out),
        results=out[:limit],
    )


def display(result):
    lines = [f"检索「{result['normalized']}」 · {result['total']} 项"]
    for r in result["results"]:
        lines.append(
            "\n" + r["id"] + "  " + r["title"] + "  " + r.get("timecode", "") + "  " + r["stage"]
        )
        if r.get("work") and r["work"] != r["title"]:
            lines.append(r["work"])
        if r.get("summary"):
            lines.append(r["summary"])
        if r.get("params"):
            lines.append(dump(r["params"]))
        study = r.get("study") or {}
        if r["kind"] == "shot" and r.get("work_id", "").startswith("work:BV"):
            for field, label in (
                ("art", "美术"),
                ("camera", "运镜"),
                ("rhythm", "节奏"),
                ("fx", "特效"),
                ("steps", "建议复现"),
                ("frames", "帧号依据"),
                ("check", "验收"),
            ):
                value = study.get(field) if isinstance(study, dict) else None
                value = value or r.get(field)
                if value:
                    lines.append(f"  {label}　{value}")
        if r.get("image"):
            lines.append(r["image"])
        if r.get("play_url"):
            lines.append(r["play_url"])
        if r.get("command"):
            lines.append(r["command"])
        if r.get("source"):
            lines.append(r["source"])
    return "\n".join(lines)


def storyboard(lib, keys, output, fps=30, seconds=None):
    """A starting board retains the source link in its own provenance column via the check text."""
    import csv
    import io

    import board

    rows = {x["id"]: x for x in lib.catalog()}
    out = io.StringIO(newline="")
    writer = csv.DictWriter(out, fieldnames=board.FIELDS, lineterminator="\n")
    writer.writeheader()
    start = 0
    for n, key in enumerate(keys):
        r = rows[key]
        d = r["data"]
        study = d.get("study") if isinstance(d.get("study"), dict) else {}
        if r["status"] != "accepted":
            raise ValueError("先复核候选再进入分镜 " + key)
        span = seconds if seconds else ((r["end"] - r["start"]) if r["end"] is not None else 2.0)
        stop = start + max(1, round(span * fps))
        writer.writerow(
            dict(
                section=r["work"] or "方法",
                take=f"S{n + 1:02}",
                start=start,
                end=stop,
                sample=(start + stop) // 2,
                focus=r["title"],
                action=d.get("action") or d.get("use") or r["summary"] or "确定动作起点和落点",
                camera=study.get("camera") or d.get("camera") or "根据新主体重新定机位",
                graphics=d.get("graphics") or study.get("fx") or d.get("fx") or "核对图层与画面焦点",
                sound=d.get("sound") or "按新片节奏设计声音落点",
                check=(study.get("check") or d.get("check") or "验证前因、峰值和结果")
                + " · "
                + key
                + " "
                + r["play_url"],
            )
        )
        start = stop
    if Path(output).suffix.lower() != ".csv" or fps <= 0 or seconds is not None and seconds <= 0:
        raise ValueError("指定 CSV、正帧率与时长")
    safe_output(output, "\ufeff" + out.getvalue())
    board.load_plan(Path(output))
    return dict(file=str(output), frames=start, fps=fps)
