"""Read the skill's own frame plans without opening or updating the user's catalogue."""

import json
import re
from fractions import Fraction

import board
import pf_terms as lex
from pf_store import safe_output


ASSETS = board.ROOT / "assets"
PLANS = {"impulse-a": ("impulse-a.csv", 120, 15360), "r6-50": ("r6.csv", 60, 5520)}


def frame_at(value, fps):
    # Keep rational boundaries exact, including e.g. 323/60 at 60 fps.
    minutes, sep, seconds = value.rpartition(":")
    try:
        t = Fraction(seconds)
        if t < 0 or (sep and (not minutes.isdecimal() or t >= 60)):
            raise ValueError
        return int((int(minutes or 0) * 60 + t) * fps)
    except (ValueError, ZeroDivisionError):
        raise ValueError("时间请用非负秒数、分:秒或帧数/帧率") from None


def stamp(frame, fps):
    # The earliest whole millisecond inside this frame can be pasted back into --time.
    ms = (frame * 1000 + fps - 1) // fps
    return f"{ms // 60000:02}:{ms // 1000 % 60:02}.{ms % 1000:03}"


def load_studies(fps, frames):
    studies = {}
    for item in json.loads((ASSETS / "impulse-studies.json").read_text("utf-8-sig")):
        key, params = item["source_id"], item["params"]
        start, end = params["range"]
        if key in studies or params["fps"] != fps or not 0 <= start < end <= frames:
            raise ValueError(f"复盘编号重复、帧率或区间有误 {key}")
        cues = item.get("keyframes", [])
        keys = [p["frame"] for p in cues]
        if (keys != sorted(set(keys)) or
                any(not start <= p["frame"] < end or p["time"] != p["frame"] / fps for p in cues)):
            raise ValueError(f"关键帧与复盘区间或时基不一致 {key}")
        studies[key] = item
    return studies


def search(project, words="", frame=None, time=None):
    filename, fps, frames = PLANS[project]
    if time is None and frame is None and re.fullmatch(r"[Ff][0-9]+", words.strip()):
        frame, words = int(words.strip()[1:]), ""
    if time is not None:
        frame = frame_at(time, fps)
    if frame is not None and not 0 <= frame < frames:
        raise ValueError(f"{project} 有效帧号为 0–{frames - 1}")
    rows = board.load_plan(ASSETS / filename)
    if rows[-1]["end"] != frames:
        raise ValueError(f"{filename} 应为 {frames} 帧")
    studies = load_studies(fps, frames) if project == "impulse-a" else {}
    normalized = lex.normalize(words)
    terms = normalized.casefold().split()
    results, selected = [], {}
    for number, row in enumerate(rows, 1):
        start, end = row["start"], row["end"]
        if frame is not None and not start <= frame < end:
            continue
        lo, hi = (frame, frame + 1) if frame is not None else (start, end)
        related = {}
        for key, item in studies.items():
            a, b = item["params"]["range"]
            if a < hi and lo < b:
                related[key] = item
        linked = {m for item in related.values() for m in item["links"] if m.startswith("method:")}
        methods = [m for m in lex.METHODS if m["id"] in linked or
                   (project == "r6-50" and number in m["r6"])]
        text = [str(v) for v in row.values()]
        for method in methods:
            # A production study may compare a method without using all of its variants.
            text.extend([method["id"], method["title"]])
            if project == "r6-50":
                text.extend(method["aliases"])
        for item in related.values():
            text.extend([item["source_id"], item["title"], *item["aliases"], *item["tags"],
                         item["summary"], item.get("sound", ""), *item["study"].values()])
        corpus = lex.normalize("\n".join(text)).casefold()
        if not all(term in corpus for term in terms):
            continue
        selected.update(related)
        cues = [p for item in related.values() for p in item.get("keyframes", [])
                if start <= p["frame"] < end]
        if not cues and project == "impulse-a" and frame is None:
            cues = [dict(frame=row["sample"], time=row["sample"] / fps, role=row["focus"])]
        results.append(dict(
            row, number=number, start_seconds=start / fps, end_seconds=end / fps,
            sample_seconds=row["sample"] / fps, timecode=f"{stamp(start, fps)}–{stamp(end, fps)}",
            methods=[m["id"] for m in methods], studies=list(related), cues=cues,
        ))
    return dict(source="技能内置分镜与复盘", plan=f"assets/{filename}", project=project,
                fps=fps, frames=frames, frame=frame, query=words, normalized=normalized,
                total=len(results), results=results, studies=selected)


def display(result):
    lines = [f"{result['source']} · {result['project']} · {result['fps']} fps · "
             f"零基帧 [起,止) · {result['total']} 段"]
    if not result["total"]:
        hints = "装配、脚尖特写、三包、撞击" if result["project"] == "impulse-a" else "起念、装配、冲线"
        lines.append("试着拆开动作和修饰词，或按帧定位。可查" + hints + "。")
    for row in result["results"]:
        lines.append("\n#{number}  {section} {take} · {focus}  {timecode}  "
                     "F[{start},{end})  样帧 F{sample}".format(**row))
        for key, label in zip(("action", "camera", "graphics", "sound", "check"),
                              ("动作", "运镜", "图形", "声音", "验收")):
            lines.append(f"  {label}　{row[key]}")
        if row["studies"]:
            lines.append("  复盘　" + "、".join(row["studies"]))
    for key, item in result["studies"].items():
        a, b = item["params"]["range"]
        lines.append(f"\n{key}  {item['title']}  F[{a},{b})\n{item['summary']}")
        study = item["study"]
        for field, label in (("art", "美术"), ("camera", "运镜"), ("rhythm", "节奏"),
                             ("fx", "特效"), ("steps", "复现建议"), ("frames", "依据帧"), ("check", "验收")):
            lines.append(f"  {label}　{study[field]}")
        for field, label in (("sound", "终混"), ("conditions", "适用条件"), ("delta", "差异"),
                             ("reuse", "迁移"), ("evidence", "依据")):
            if item.get(field):
                lines.append(f"  {label}　{item[field]}")
        lines.append("  对照　" + "、".join(item["links"]))
    return "\n".join(lines)


def write_board(result, path):
    """Export a complete plan with its own clock, text studies and no source media."""
    if path.suffix.lower() != ".html":
        raise ValueError("请指定新建的 .html 文件")
    impulse = result["project"] == "impulse-a"
    guides = board.GUIDES + [
        ("样片选镜", "references/sample-direction.md"),
        ("镜头改稿", "references/shot-revision.md"),
    ]
    if impulse:
        guides += [("IMPULSE A · 复盘", "references/impulse-a.md"),
                   ("生产实测", "references/production-r6.md")]
    docs = [(title, board.article((board.ROOT / src).read_text("utf-8-sig"))) for title, src in guides]
    entry = "references/impulse-a.md" if impulse else "references/casebook.md"
    payload = dict(title="R6 IMPULSE A" if impulse else "R6 五十米版", aspect="16:9",
                   fps=result["fps"], frames=result["frames"], rows=result["results"],
                   studies=result["studies"], docs=docs, guide=next(i for i, (_, p) in enumerate(guides) if p == entry),
                   catalog=json.loads((board.ROOT / "references/clips.json").read_text("utf-8-sig")))
    if not impulse:
        payload["cuts"] = board.load_cuts()
    page = (ASSETS / "board.html").read_text("utf-8-sig")
    if page.count("/*DATA*/null") != 1:
        raise ValueError("分镜模板缺少唯一数据入口")
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    text = text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    safe_output(path, page.replace("/*DATA*/null", text))
    return dict(file=str(path), project=result["project"], fps=result["fps"], frames=result["frames"],
                beats=result["total"], studies=len(result["studies"]))
