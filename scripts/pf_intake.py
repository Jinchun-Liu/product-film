"""Conservative editorial and media intake. No network, no executable imports from records."""

import json
import math
import re
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import pf_terms as lex
from pf_store import STAGES, digest, dump, ident, node, uniq


def clean_url(raw):
    u = urlsplit(raw.strip())
    if u.scheme not in ("https", "http") or not u.hostname or u.username or u.password:
        raise ValueError("需要公开来源链接或本地视频路径")
    qs = dict(parse_qsl(u.query))
    bv = re.search(r"/video/(BV[a-zA-Z0-9]{10})(?:/|$)", u.path, re.I)
    if (u.hostname == "bilibili.com" or u.hostname.endswith(".bilibili.com")) and bv:
        p = int(qs.get("p", "1"))
        if p < 1:
            raise ValueError("分 P 从 1 开始")
        return "https://www.bilibili.com/video/" + bv.group(1) + "/" + ("?p=" + str(p) if p > 1 else "")
    params = [
        (k, v)
        for k, v in sorted(qs.items())
        if k.lower() not in ("spm_id_from", "share_source", "t", "start", "fbclid", "si", "share_medium")
        and not k.startswith("utm_")
    ]
    return urlunsplit((u.scheme, u.netloc.lower(), u.path, urlencode(params), ""))


def video(path):
    p = Path(path).expanduser().resolve(strict=True)
    if not p.is_file() or p.suffix.lower() not in (
        ".mp4",
        ".m4v",
        ".mov",
        ".mkv",
        ".webm",
        ".avi",
        ".mxf",
        ".mpg",
        ".mpeg",
        ".ts",
        ".wmv",
        ".flv",
        ".mts",
        ".m2ts",
        ".3gp",
        ".ogv",
    ):
        raise ValueError("需要本地视频文件")
    return p


def duration(path):
    try:
        import av
    except ImportError:
        return None
    with av.open(str(path), options={"protocol_whitelist": "file"}) as data:
        if not data.streams.video:
            raise ValueError("文件没有视频轨道")
        st = data.streams.video[0]
        if st.duration and st.time_base:
            return float(st.duration * st.time_base)
        return data.duration / av.time_base if data.duration else None


def fingerprint(path, clips, saved):
    """Reuse previous readings; sample a manual edit list in a single pass."""
    import av
    from pf_scan import _signals

    active = []
    for c in clips:
        if c.get("skip") or c.get("hashes"):
            continue
        a, b = float(c["start"]), float(c["end"])
        if not 0 <= a < b or not math.isfinite(b):
            raise ValueError("时间范围无效")
        history = saved.get((a, b))
        if history:
            c["hashes"] = history
            continue
        active.append([a, b, c, [], None])
    if not active:
        return
    with av.open(str(path), options={"protocol_whitelist": "file"}) as reader:
        stream = reader.streams.video[0]
        stream.thread_count = 4
        stream.thread_type = "AUTO"
        origin = None
        last = -1
        stop = max(t[1] for t in active)
        for frame in reader.decode(stream):
            if frame.pts is None or frame.is_corrupt:
                raise ValueError("无可靠显示时间或损坏帧")
            if origin is None:
                origin = frame.pts * frame.time_base
            t = float(frame.pts * frame.time_base - origin)
            if t <= last:
                raise ValueError("显示时间不递增，请人工复核")
            last = t
            if t + 1e-8 >= stop:
                break
            sig = None
            for row in active:
                a, b, c, group, prev = row
                if not a <= t + 1e-8 < b:
                    continue
                if sig is None:
                    sig = _signals(frame, None)
                step = float(abs(sig[1][1] - prev).mean()) if prev is not None else 0
                row[4] = sig[1][1]
                group.append((t, step, sig[0]["h"]))
    for a, b, c, group, _ in active:
        if not group:
            raise ValueError("所选时段无显示帧")
        peak = (
            max(group, key=lambda r: r[1])
            if "peak" not in c
            else min(group, key=lambda r: abs(r[0] - float(c["peak"])))
        )
        c["hashes"] = [group[0][2], peak[2], group[-1][2]]


def analyze(path, start=0, end=None):
    from pf_scan import scan

    p = video(path)
    result = scan(p, start, end)
    return dict(
        title=p.stem,
        path=str(p),
        kind="本地作品",
        source_id="sha256:" + digest(p),
        version="内容摘要",
        **result,
    )


def bag(x):
    if not isinstance(x, list) or not all(isinstance(s, str) for s in x):
        raise ValueError("标签、别名和分类值须使用字符串数组")
    return uniq(x)


def assess(row, verifiable):
    def filled(k):
        return isinstance(row.get(k), str) and row[k].strip() not in (
            "",
            "待定",
            "待复核",
            "未知",
            "很燃",
            "高级",
            "无",
            "无新增",
            "同上",
        )

    checks = dict(
        source=verifiable,
        observation=filled("observation"),
        use=all(filled(k) for k in ("purpose", "method", "reason", "conditions", "reuse")),
        delta=filled("delta"),
    )
    missing = [s for s, v in checks.items() if not v]
    if row.get("skip"):
        return "skipped", missing
    if row.get("failure"):
        return (
            "failed"
            if verifiable and all(row.get(k) for k in ("problem", "evidence", "correction"))
            else "review"
        ), missing
    if row.get("bookmark") and missing:
        return "bookmark", missing
    if missing:
        return "review", missing
    return "accepted", []


def visual_distance(a, b):
    if len(a) < 3 or len(b) < 3:
        return 1.0
    if not all(re.fullmatch("[a-fA-F0-9]{16}", v) for v in a + b):
        return 1.0
    return (
        sum(
            (int(x, 16) ^ int(y, 16)).bit_count()
            for x, y in zip([a[0], a[len(a) // 2], a[-1]], [b[0], b[len(b) // 2], b[-1]])
        )
        / 192
    )


def overlap(a, b):
    dt = max(0, min(a["end"], b["end"]) - max(a["start"], b["start"]))
    return dt / max(0.0000001, max(a["end"] - a["start"], b["end"] - b["start"]))


def combine(lib, old, new):
    old["aliases"] = uniq(
        old["aliases"] + new["aliases"] + ([new["title"]] if new["title"] != old["title"] else [])
    )
    for k in ("tags", "domains"):
        old[k] = uniq(old[k] + new[k])
    for k, vs in new["facets"].items():
        old["facets"][k] = uniq(old["facets"].get(k, []) + vs)
    for k in ("url", "play_url", "summary", "image"):
        if not old[k]:
            old[k] = new[k]
    if (
        new["status"] == "accepted"
        and old["status"] == "accepted"
        and new["data"].get("reuse")
        and old["data"].get("reuse") != new["data"]["reuse"]
    ):
        usecase = {
            k: new["data"].get(k)
            for k in (
                "purpose",
                "method",
                "reason",
                "conditions",
                "reuse",
                "delta",
                "observation",
                "evidence",
                "params",
            )
        }
        if usecase not in old["data"].setdefault("uses", []):
            old["data"]["uses"].append(usecase)
    for k, v in new["data"].items():
        if k not in ("missing", "conflict") and not old["data"].get(k) and v:
            old["data"][k] = v
    if new["url"] and old["url"] != new["url"]:
        old["data"]["sources"] = uniq(old["data"].get("sources", []) + [new["url"]])
    if (
        old["status"] in ("bookmark", "review")
        and new["status"] == "accepted"
        and not old["data"].get("conflict")
    ):
        old.update(status="accepted", stage=new["stage"], quality=new["quality"], summary=new["summary"])
        old["data"]["missing"] = []
        for key in ("purpose", "method", "observation", "reason", "conditions", "reuse", "delta"):
            old["data"][key] = new["data"].get(key)
    if len(old["data"].get("hashes", [])) >= 3:
        old["data"]["visual_check"] = "动作三帧指纹"
    if old["status"] == "accepted" and new["status"] == "accepted":
        old["quality"] = max(old["quality"], new["quality"])
    return lib.put(old, replace=True)


def check_stage(stage, detail):
    if stage == "用户认可" and not (
        isinstance(detail.get("approval"), str) and detail["approval"].strip()
    ):
        raise ValueError("需提供用户认可原话或记录位置")
    if stage == "跨项目验证":
        projects = detail.get("projects")
        if (
            not isinstance(projects, list)
            or len({p.strip().casefold() for p in projects if isinstance(p, str) and p.strip()}) < 2
        ):
            raise ValueError("需两个独立项目及验证依据")


def user_record(lib, d):
    kind = d["kind"]
    stage = d.get("stage", "已分析")
    if kind not in (
        "method",
        "asset",
        "component",
        "validation",
        "failure",
        "note",
        "layer",
        "keyframe",
        "beat",
        "section",
        "transition",
    ):
        raise ValueError("不支持的记录类型")
    links = bag(d.get("links", []))
    for key in links:
        lib.require(key)
    if not d.get("source") or not d.get("version"):
        raise ValueError("独立条目需要来源、版本")
    key = ident(kind, d["source"], d.get("source_id") or d["title"], d["version"])
    if kind == "failure" and not all(d.get(k) for k in ("problem", "evidence", "correction")):
        raise ValueError("失败案例需问题、依据和修正结果")
    if stage not in STAGES or (stage in STAGES[3:] and not d.get("evidence")):
        raise ValueError("需要阶段对应的证据")
    check_stage(stage, d)
    if d.get("parent"):
        lib.require(d["parent"])
    if d.get("work_id"):
        lib.require(d["work_id"])
    status = (
        "failed"
        if kind == "failure"
        else "accepted"
        if d.get("evidence") and d.get("summary") and stage != "待复核"
        else "review"
    )
    r = node(
        key,
        kind,
        d["title"],
        tags=bag(d.get("tags", [])),
        aliases=bag(d.get("aliases", [])),
        domains=uniq(bag(d.get("domains", [])) + lex.classify(d["title"])),
        data=d,
        facets=d.get("facets", {}),
        summary=d.get("summary", d.get("problem", "")),
        stage=stage,
        status=status,
        quality=4 if status == "accepted" else 1,
        parent=d.get("parent", ""),
        work_id=d.get("work_id", ""),
        start=d.get("start"),
        end=d.get("end"),
    )
    # Recognize a source already ingested before a human reviewed it.
    # Repeat intake must preserve that decision and its evidence.
    if (
        lib.get(key)
        and lib.db.execute("SELECT 1 FROM history WHERE entry=? AND doc=?", (key, dump(r))).fetchone()
    ):
        return {"id": key, "action": "merged"}
    fresh = lib.put(r)
    for link in links:
        lib.link(key, "关联", link)
    return {"id": key, "action": "merged" if not fresh else "added" if status == "accepted" else status}


def intake(lib, entries, auto=False):
    if not isinstance(entries, list):
        entries = [entries]
    events = []
    works = lib.rows("work")
    shots = [s for s in lib.rows("shot") if s["start"] is not None]
    for item in entries:
        if not isinstance(item, dict):
            raise ValueError("条目需要 JSON 对象")
        d = json.loads(dump(item))
        if d.get("record"):
            events.append(user_record(lib, d))
            continue
        if d.get("skip"):
            events.append(dict(action="skipped", reason=d.get("reason", "无新增用途")))
            continue
        p = video(d["path"]) if d.get("path") else None
        url = clean_url(d["url"]) if d.get("url") else p.as_uri() if p else ""
        if not url and not d.get("source_id"):
            raise ValueError("需要原片网址、文件或项目 ID")
        h = digest(p) if p else ""
        seconds = duration(p) if p else None
        reported = d.get("source_id", "")
        if h and reported.startswith("sha256:") and reported != "sha256:" + h:
            raise ValueError("扫描后视频已改变")
        ver = str(d.get("version") or (h[:16] if h else "未标注"))
        sid = d.get("source_id") or url
        match = next(
            (
                w
                for w in works
                if (h and h == w["data"].get("sha256"))
                or (
                    not h
                    and ((url and url == w["url"]) or (not url and sid == w["data"].get("source_id")))
                    and (ver == w["data"].get("version") or (ver == "未标注" and w["data"].get("bv")))
                )
            ),
            None,
        )
        wid = match["id"] if match else ident("work", h or url or sid, ver if not h else "")
        title = d.get("title") or (p.stem if p else sid)
        existed = bool(match)
        if not match:
            match = node(
                wid,
                "work",
                title,
                url=url,
                status="bookmark" if d.get("bookmark") else "review",
                stage="待复核",
                tags=bag(d.get("tags", [])),
                aliases=bag(d.get("aliases", [])),
                facets=d.get("facets", {}),
                data=dict(
                    version=ver,
                    source_id=sid,
                    author=d.get("author", ""),
                    category=d.get("kind", "收藏"),
                    path=str(p) if p else "",
                    sha256=h,
                    source=url,
                ),
                quality=1,
            )
            lib.put(match)
            works.append(match)
        else:
            before = dump(match)
            if url and url != match["url"]:
                match["data"]["sources"] = uniq(match["data"].get("sources", []) + [url])
            if p and str(p) != match["data"].get("path"):
                if not Path(match["data"].get("path", "")).is_file():
                    match["data"]["path"] = str(p)
                    if match["url"].startswith("file:"):
                        match["url"] = p.as_uri()
                else:
                    match["data"]["locations"] = uniq(match["data"].get("locations", []) + [str(p)])
            match["aliases"] = uniq(
                match["aliases"]
                + bag(d.get("aliases", []))
                + ([title] if title != match["title"] else [])
            )
            if before != dump(match):
                lib.put(match, replace=True)
        if seconds and not match["data"].get("duration"):
            match["data"]["duration"] = seconds
            lib.put(match, replace=True)
        if auto:
            if not p:
                raise ValueError("自动拆片需读取本地原片")
            from pf_scan import scan

            detail = scan(p, float(d.get("start", 0)), d.get("end"))
            d.update(detail)
        if d.get("shots") and d.get("fps"):
            meta = {
                k: d[k]
                for k in (
                    "fps",
                    "width",
                    "height",
                    "duration",
                    "time_base",
                    "hash_algorithm",
                    "algorithm_sha",
                )
                if k in d
            }
            if not match["data"].get("scan_info"):
                match["data"]["scan_info"] = meta
                lib.put(match, replace=True)
        clips = list(d.get("shots") or ([d] if "start" in d and "end" in d else []))
        for block in d.get("sections", []):
            lo, hi = float(block["start"]), float(block["end"])
            if not 0 <= lo < hi or seconds and hi > seconds + 1e-6:
                raise ValueError("段落范围超出源时长")
            section = ident("section", wid, lo, hi)
            if not lib.get(section):
                lib.put(
                    node(
                        section,
                        "section",
                        block["title"],
                        start=lo,
                        end=hi,
                        parent=wid,
                        work_id=wid,
                        status="review",
                        stage="待复核",
                        summary=block.get("summary", ""),
                        data={"source": sid},
                    )
                )
            for shot in block.get("shots", []):
                if float(shot["start"]) < lo or float(shot["end"]) > hi:
                    raise ValueError("镜头超出段落")
                clips.append(dict(shot, _section=section))
        if not clips:
            events.append(
                dict(id=wid, action="merged" if existed else match["status"], reason="仅作品定位")
            )
            continue
        if p and seconds:
            if any(float(c["end"]) > seconds + 1e-6 for c in clips):
                raise ValueError("镜头时间超出原片时长")
            fingerprint(
                p,
                clips,
                {(s["start"], s["end"]): s["data"].get("hashes") for s in shots if s["work_id"] == wid},
            )
        for c in clips:
            a, b = float(c["start"]), float(c["end"])
            if not math.isfinite(a + b) or not 0 <= a < b:
                raise ValueError("区间必须为 [入点,出点)")
            boundary = seconds or match["data"].get("duration")
            if boundary and b > float(boundary) + 1e-6:
                raise ValueError(f"区间 {a} 至 {b} 秒超出原片 {boundary} 秒")
            if c.get("skip"):
                events.append(dict(action="skipped", reason=c.get("reason", "无新增用途")))
                continue
            if not isinstance(c, dict):
                raise ValueError("镜头需要对象")
            label = c.get("title") or c.get("focus") or title
            text = " ".join(
                str(c.get(k, ""))
                for k in (
                    "title",
                    "focus",
                    "method",
                    "purpose",
                    "motion",
                    "action",
                    "observation",
                    "reuse",
                )
            )
            tags = uniq(bag(d.get("tags", [])) + bag(c.get("tags", [])))
            methods = uniq(lex.method_ids(text) + bag(c.get("methods", [])))
            if c.get("hashes") and (
                not isinstance(c["hashes"], list)
                or len(c["hashes"]) < 3
                or not all(re.fullmatch(r"[0-9a-fA-F]{16}", v) for v in c["hashes"])
            ):
                raise ValueError("无效画面指纹")
            for k in methods:
                lib.require(k)
            status, missing = assess(
                c, bool((p or url) and ver != "未标注" and (p or d.get("author") or d.get("source_id")))
            )
            if status == "review" and d.get("bookmark"):
                status = "bookmark"
            if p and not seconds and status == "accepted":
                status = "review"
                missing.append("duration")
            quality = 1 if status != "accepted" else (5 if c.get("evidence") and p else 4 if p else 3)
            key = ident("shot", wid, round(a, 8), round(b, 8))
            childdata = {k: v for k, v in c.items() if k not in ("path", "url", "shots", "work_id")}
            childdata.update(
                missing=missing,
                visual_check="动作三帧指纹" if c.get("hashes") else "未核画面",
                methods=methods,
            )
            group = c.get("_section") or wid
            if group != wid:
                g = lib.require(group)
                if g["kind"] != "section" or g["work_id"] != wid:
                    raise ValueError("段落不属于这部作品")
            r = node(
                key,
                "shot",
                label,
                work_id=wid,
                parent=group,
                start=a,
                end=b,
                status=status,
                stage="已分析" if status == "accepted" else ("已观察" if c.get("hashes") else "待复核"),
                summary=c.get("reuse") or c.get("observation") or c.get("motion") or c.get("problem", ""),
                quality=quality,
                facets={**d.get("facets", {}), **c.get("facets", {})},
                tags=tags,
                domains=uniq(bag(c.get("domains", [])) + lex.classify(text + " " + " ".join(tags))),
                aliases=uniq(bag(c.get("aliases", [])) + ([c["method"]] if c.get("method") else [])),
                data=childdata,
            )
            close = [x for x in shots if x["work_id"] == wid and overlap(x, r) > 0.0]
            prior = next(
                (x for x in close if abs(x["start"] - a) < 1e-7 and abs(x["end"] - b) < 1e-7), None
            )
            similar = [
                x
                for x in shots
                if x["work_id"] != wid
                and visual_distance(c.get("hashes", []), x["data"].get("hashes", [])) <= 0.12
            ]
            conflict = [x for x in close if overlap(x, r) >= 0.7] + similar
            neighbors = [
                x
                for x in shots
                if set(x["data"].get("methods", [])).intersection(methods)
                or (
                    c.get("method")
                    and lex.normalize(c["method"]) == lex.normalize(x["data"].get("method", ""))
                )
            ]
            if not neighbors and methods:
                for mid in methods:
                    neighbor = next(
                        (
                            lib.get(b)
                            for rel, b in lib.related(mid)
                            if rel in ("参考画面", "应用位置", "技法") and b != key
                        ),
                        None,
                    )
                    if neighbor:
                        neighbors = [neighbor]
                        break
            if prior and (prior["status"] == "failed") != (status == "failed"):
                key = ident("shot", wid, a, b, status)
                r["id"] = key
                prior = lib.get(key)
            if prior:
                key = prior["id"]
                combine(lib, prior, r)
                action = "merged"
            else:
                if conflict and status != "failed":
                    r.update(status="review", stage="待复核", quality=1)
                    r["data"]["conflict"] = [x["id"] for x in conflict]
                action = (
                    r["status"]
                    if r["status"] != "accepted"
                    else ("variant" if neighbors and c.get("delta") else "added")
                )
                lib.put(r)
                shots.append(r)
                for x in close:
                    lib.link(key, "时间重叠", x["id"])
                for x in similar:
                    lib.link(key, "疑似同画面", x["id"])
                if neighbors:
                    lib.link(key, "技法变体" if action == "variant" else "相似方法", neighbors[0]["id"])
            for k in methods:
                lib.link(key, "技法", k)
            if status == "failed":
                fid = ident("failure", key)
                if not lib.get(fid):
                    lib.put(
                        node(
                            fid,
                            "failure",
                            c["problem"],
                            parent=key,
                            work_id=wid,
                            status="failed",
                            summary=c["correction"],
                            data=childdata,
                            start=a,
                            end=b,
                        )
                    )
            for kind, items in [
                ("keyframe", c.get("keyframes", [])),
                ("beat", c.get("beats", [])),
                ("layer", c.get("layers", [])),
            ]:
                for idx, child in enumerate(items):
                    lo = float(child.get("time", child.get("start", a)))
                    hi = lo if kind == "keyframe" else float(child.get("end", b))
                    if lo < a - 1e-6 or hi > b + 1e-6 or lo >= b or hi < lo:
                        raise ValueError("子项超出镜头范围")
                    ck = ident(kind, key, idx, lo, hi, child.get("role") or child.get("title"))
                    if not lib.get(ck):
                        lib.put(
                            node(
                                ck,
                                kind,
                                child.get("title") or child.get("role") or kind,
                                parent=key,
                                work_id=wid,
                                start=lo,
                                end=hi,
                                stage="已观察",
                                status="review" if status == "review" else (prior or r)["status"],
                                quality=1,
                                data=child,
                                summary=child.get("summary", ""),
                                tags=bag(child.get("tags", [])),
                            )
                        )
            if (prior or r)["status"] == "accepted" and match["status"] in ("bookmark", "review"):
                match.update(status="accepted", stage="已分析", quality=3)
                lib.put(match, replace=True)
            final = prior or r
            if group != wid:
                lib.link(key, "段落", group)
                if final["status"] == "accepted" and g["status"] == "review":
                    g.update(status="accepted", stage="已分析")
                    lib.put(g, replace=True)
            events.append(
                dict(
                    id=key,
                    action=action,
                    status=final["status"],
                    missing=final["data"].get("missing", []),
                    overlap=[x["id"] for x in close if x["id"] != key][:5],
                    visual=[x["id"] for x in similar][:5],
                    methods=final["data"].get("methods", []),
                )
            )
    return {
        "counts": {
            k: sum(x["action"] == k for x in events)
            for k in ("added", "merged", "variant", "review", "skipped", "failed", "bookmark")
        },
        "changes": dict(lib.counts),
        "items": events,
    }
