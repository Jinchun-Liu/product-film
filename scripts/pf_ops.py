"""Editorial actions, contact sheets and physical checks."""

from pathlib import Path

from pf_intake import check_stage, video
from pf_seed import validate_seed
from pf_store import ROOT, digest, ident, node, play, textpath, uniq, validate


def review(lib, key, decision, evidence, other="", stage=None, detail=None):
    r = lib.require(key)
    d = r["data"]
    detail = detail or {}
    if not evidence.strip():
        raise ValueError("写出审核依据")
    if r["kind"] == "failure" and decision not in ("failed", "skipped"):
        raise ValueError("复盘记录独立保存，把修正后结果作为新版本录入")
    if decision in ("variant", "duplicate"):
        peer = lib.require(other)
        if key == other or peer["status"] != "accepted" or peer["kind"] != r["kind"]:
            raise ValueError("需要另一条已审核记录")
        lib.link(key, "合并来源" if decision == "duplicate" else "技法变体", other)
        if decision == "duplicate":
            peer["aliases"] = uniq(peer["aliases"] + r["aliases"] + [r["title"]])
            peer["tags"] = uniq(peer["tags"] + r["tags"])
            peer["domains"] = uniq(peer["domains"] + r["domains"])
            if r.get("work_id"):
                source = lib.require(r["work_id"])
                peer["data"]["sources"] = uniq(
                    peer["data"].get("sources", []) + [play(source["url"], r["start"])]
                )
            if r["image"] and not peer["image"]:
                peer["image"] = r["image"]
            lib.put(peer, replace=True)
    if decision in ("accepted", "variant") and r["status"] != "accepted":
        if d.get("conflict") and not detail.get("difference"):
            raise ValueError("请明确与疑似重复记录的差异")
        if r["kind"] == "shot":
            if not r["work_id"]:
                raise ValueError("镜头缺少原片")
            source = lib.require(r["work_id"])
            if not source["url"] or source["data"].get("version") == "未标注":
                raise ValueError("缺少可追溯来源和版本")
            for k in ("purpose", "method", "reason", "conditions", "reuse", "delta", "observation"):
                if not str(detail.get(k) or d.get(k) or "").strip():
                    raise ValueError("缺少审核项 " + k)
            r["summary"] = detail.get("reuse") or d["reuse"]
            d["missing"] = []
        if decision == "variant" and not detail.get("difference"):
            raise ValueError("写明变体的实质差异")
    check_stage(stage, detail)
    if decision == "failed" and not all(detail.get(k) or d.get(k) for k in ("problem", "correction")):
        raise ValueError("需要说明问题和修正结果")
    d.update(
        {
            k: v
            for k, v in detail.items()
            if k
            in (
                "purpose",
                "method",
                "reason",
                "conditions",
                "reuse",
                "delta",
                "observation",
                "difference",
                "approval",
                "projects",
                "problem",
                "correction",
                "params",
            )
        }
    )
    if r["kind"] == "shot" and detail.get("reuse"):
        r["summary"] = detail["reuse"]
    if r["kind"] == "shot" and detail.get("method"):
        import pf_terms

        newmethods = pf_terms.method_ids(detail["method"])
        r["aliases"] = uniq(r["aliases"] + [detail["method"]])
        d["methods"] = uniq(d.get("methods", []) + newmethods)
        for mid in newmethods:
            lib.link(key, "技法", mid)
    d.update(review_evidence=evidence, decision=decision)
    r["status"] = {"variant": "accepted", "duplicate": "skipped"}.get(decision, decision)
    r["stage"] = stage or (
        "已分析" if r["stage"] == "待复核" and r["status"] == "accepted" else r["stage"]
    )
    if r["status"] == "accepted":
        r["quality"] = max(4, r["quality"])
    lib.put(r, replace=True)
    if r["kind"] == "shot" and r["status"] == "accepted" and r["work_id"]:
        work = lib.require(r["work_id"])
        if work["status"] in ("bookmark", "review"):
            work.update(status="accepted", stage="已分析")
            lib.put(work, replace=True)
    return {"id": key, "status": r["status"], "stage": r["stage"], "changes": dict(lib.counts)}


def sheet(lib, key, start, end, why, columns, width):
    from pf_sheet import make_sheet

    r = lib.require(key)
    w = lib.require(r["work_id"] or key)
    if w["kind"] != "work" or r["status"] not in ("accepted", "failed") or not why.strip():
        raise ValueError("选已审核的时段并给出逐帧观察的目的")
    info = w["data"]
    if not info.get("path") or not info.get("sha256"):
        raise ValueError("只有索引，没有原片。请先收录可读版本")
    path = video(info["path"])
    if digest(path) != info["sha256"]:
        raise ValueError("原片内容已改变，请按新版本入库")
    a = start if start is not None else r["start"]
    b = end if end is not None else r["end"]
    if a is None or b is None or not 0 <= a < b:
        raise ValueError("指定最短动作区间")
    if r["start"] is not None and (a >= r["end"] or b <= r["start"]):
        raise ValueError("接触表与所选动作没有交集")
    if info.get("duration") and b > info["duration"] + 1e-7:
        raise ValueError("超出成片时长")
    uid = ident("asset", info["sha256"], round(a, 9), round(b, 9))
    rel = "library/sheets/" + uid.split(":")[1] + ".webp"
    out = textpath(rel, lib.home)
    for asset in lib.rows("asset"):
        if not asset["data"].get("sheet") or asset["work_id"] != w["id"]:
            continue
        if uid == asset["id"] or (abs(asset["start"] - a) < 1e-8 and abs(asset["end"] - b) < 1e-8):
            prior = textpath(asset["image"], lib.home)
            if not prior.is_file() or digest(prior) != asset["data"]["sha256"]:
                raise ValueError("已登记图件丢失或变动，请从快照恢复对应 sheets 目录")
            lib.link(key, "逐帧证据", asset["id"])
            return {
                "action": "merged",
                "id": asset["id"],
                "file": str(prior),
                "count": asset["data"]["count"],
            }
        if min(b, asset["end"]) - max(a, asset["start"]) >= -1e-8:
            raise ValueError("已存在重叠或连续的接触表，请检查并引用 " + asset["id"])
    if out.exists() or out.is_symlink():
        raise ValueError("目标图已存在，请核对原索引")
    if info.get("duration") and b - a >= info["duration"] - 1e-6:
        return dict(action="review", id=key, reason="保留文字记录，请缩小至最短完整动作，避免覆盖整片")
    uri = path.as_uri()
    jump = play(uri, a)
    try:
        report = make_sheet(
            path,
            out,
            a,
            b,
            title=w["title"],
            version=info.get("version", "v1"),
            source_id=w["id"],
            url=uri,
            play_url=jump,
            columns=columns,
            width=width,
        )
        lib.newfiles.append(out)
        report.update(
            sheet=True,
            reason=why,
            sha256=digest(out),
            source_sha256=info["sha256"],
            bytes=out.stat().st_size,
            source=rel,
        )
        entry = node(
            uid,
            "asset",
            r["title"] + " · 逐帧接触表",
            work_id=w["id"],
            parent=key,
            start=a,
            end=b,
            image=rel,
            url=uri,
            play_url=jump,
            summary=why,
            status=r["status"],
            stage="已观察",
            quality=5,
            tags=uniq(["逐帧接触表", *r["tags"]]),
            domains=r["domains"],
            data=report,
        )
        lib.put(entry)
        lib.link(key, "逐帧证据", uid)
    except ValueError as exc:
        if out in lib.newfiles:
            out.unlink(missing_ok=True)
        if "待复核" in str(exc) or "可读预算" in str(exc) or "需要先确认" in str(exc):
            msg = str(exc)
            r["data"]["sheet_review"] = {"reason": msg, "start": a, "end": b}
            lib.put(r, replace=True)
            return dict(action="review", id=key, reason=msg)
        raise
    except Exception:
        if out in lib.newfiles:
            out.unlink(missing_ok=True)
        raise
    return dict(
        action="added",
        id=uid,
        file=str(out),
        play_url=jump,
        **{
            k: report[k]
            for k in ("count", "fps", "vfr", "flashes", "repeats", "bytes", "rows", "columns")
        },
    )


def check(lib):
    out = lib.stats()
    out["integrity"] = lib.db.execute("PRAGMA integrity_check").fetchone()[0]
    errors = [list(x) for x in lib.db.execute("pragma foreign_key_check")]
    if lib.get("work:r6-50"):
        out["legacy"] = validate_seed(lib)
    verified = set()
    for r in lib.rows():
        validate(r)
        ref = r["image"]
        if ref:
            p = textpath(ref, lib.home)
            if not p.is_file():
                errors.append([r["id"], "缺图", ref])
            elif (
                r["data"].get("sha256")
                and r["kind"] in ("asset", "keyframe")
                and digest(p) != r["data"]["sha256"]
            ):
                errors.append([r["id"], "图片校验失败"])
        if r["kind"] in ("asset", "work") and r["data"].get("path"):
            p = Path(r["data"]["path"])
            if p not in verified:
                if not p.is_file():
                    errors.append([r["id"], "外部文件缺失"])
                elif r["data"].get("sha256") and digest(p) != r["data"]["sha256"]:
                    errors.append([r["id"], "来源已变动"])
                verified.add(p)
        if r["kind"] == "component" and r["data"].get("source", "").startswith("scripts/"):
            p = ROOT / r["data"]["source"]
            if not p.is_file() or r["data"].get("sha256") and digest(p) != r["data"]["sha256"]:
                errors.append([r["id"], "组件版本变动"])
        if r["data"].get("sheet"):
            d = r["data"]
            f = d["frames"]
            if (
                len(f) != d["count"]
                or not f
                or [x["index"] for x in f] != list(range(f[0]["index"], f[0]["index"] + len(f)))
                or any(x["pts"] >= y["pts"] for x, y in zip(f, f[1:]))
            ):
                errors.append([r["id"], "接触表序列错误"])
    out["errors"] = errors
    return out
