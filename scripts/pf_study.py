"""Attach reviewed studies and frame evidence to existing stable IDs.

Input is an explicitly reviewed manifest and sibling WebPs. Never follow source URLs.
"""

import hashlib
import json
import math
import re
import shutil
from fractions import Fraction
from pathlib import Path

from pf_store import digest, ident, node, play, textpath, uniq

FIELDS = ("art", "camera", "rhythm", "fx", "steps", "check", "frames")


def verify(sheet, path):
    from PIL import Image

    if digest(path) != sheet["sha256"]:
        raise ValueError("接触表摘要不同")
    rows = sheet["frames"]
    if not (0 < len(rows) == sheet["count"] == sheet["verified_cells"] <= 240):
        raise ValueError("有效格数不符")
    first = rows[0]["index"]
    base = Fraction(sheet["time_base"])
    cols = sheet["columns"]
    if cols <= 0 or math.ceil(len(rows) / cols) != sheet["rows"]:
        raise ValueError("网格尺寸不符")
    with Image.open(path) as img:
        if (
            img.format != "WEBP"
            or img.size != (sheet["width"], sheet["height"])
            or img.width * img.height > 16_000_000
        ):
            raise ValueError("接触表格式或尺寸不符")
        for i, r in enumerate(rows):
            pts = float((r["pts"] - sheet["first_pts"]) * base)
            if (
                r["index"] != first + i
                or r["local_index"] != i
                or abs(pts - r["time"]) > 1.0e-7
                or not sheet["start"] - 1.0e-7 <= pts < sheet["end"]
            ):
                raise ValueError("帧号与显示时间不符")
            if i and (
                pts <= rows[i - 1]["time"]
                or abs(pts - rows[i - 1]["time"] - rows[i - 1]["duration"]) > 1.0e-7
            ):
                raise ValueError("显示时间不连续")
            x, y, w, h = r["box"]
            if not (
                0 <= x < w <= img.width
                and 0 <= y < h <= img.height
                and w - x == sheet["tile_width"]
                and h - y == sheet["tile_height"]
            ):
                raise ValueError("无效格子范围")
            if (i % cols and x < rows[i - 1]["box"][2]) or (i >= cols and y < rows[i - cols]["box"][3]):
                raise ValueError("格子次序错误")
            payload = img.crop((x, y, w, h)).convert("RGB").tobytes()
            if hashlib.sha256(payload).hexdigest() != r["sha256"]:
                raise ValueError(f"格子校验失败 F{r['index']}")
    if rows[-1]["time"] + rows[-1]["duration"] < sheet["end"] - 1.0e-6:
        raise ValueError("片尾缺帧")


def attach(lib, shot, source, info, folder):
    a, b = info["start"], info["end"]
    if not (shot["start"] - 1e-7 <= a < b <= shot["end"] + 1e-7 and b - a < source["duration"]):
        raise ValueError("证据区间必须位于指定镜头内")
    if (
        not info["reason"].strip()
        or info["source_sha256"] != source["sha256"]
        or info["shot"] != shot["id"]
    ):
        raise ValueError("缺少时序目的或来源版本不符")
    uid = ident("asset", source["sha256"], round(a, 9), round(b, 9))
    rel = "library/sheets/" + uid.partition(":")[2] + ".webp"
    data = {
        **info,
        "sheet": True,
        "source": rel,
        "url": source["url"],
        "play_url": play(source["url"], a),
    }
    name = data.pop("filename")
    if not re.fullmatch(r"[\w@.-]+\.webp", name):
        raise ValueError("请使用同目录的 WebP 文件名")
    dest = textpath(rel, lib.home)
    if not dest.is_relative_to(lib.home) or dest.parent != lib.home / "sheets":
        raise ValueError("图片目录超出素材库")
    old = lib.get(uid)
    if old:
        if old["data"]["sha256"] != data["sha256"] or old["image"] != rel:
            raise ValueError("相同时段已有不同证据，请人工复核")
        verify(data, dest)
    else:
        for other in lib.rows("asset"):
            if not other["data"].get("sheet"):
                continue
            if other["data"]["sha256"] == data["sha256"]:
                raise ValueError("已存在相同图像 " + other["id"])
            if (
                other["work_id"] == shot["work_id"]
                and min(b, other["end"]) >= max(a, other["start"]) - 1e-7
            ):
                raise ValueError("已有覆盖或相连区间 " + other["id"])
        path = folder / name
        if not path.is_file() or path.resolve().parent != folder or path.is_symlink():
            raise ValueError("需要随包提供同目录图件")
        verify(data, path)
        dest.parent.mkdir(exist_ok=True, parents=True)
        with path.open("rb") as src, dest.open("xb") as dst:
            lib.newfiles.append(dest)
            shutil.copyfileobj(src, dst)
        if digest(dest) != data["sha256"]:
            raise ValueError("归档副本校验失败")
        lib.put(
            node(
                uid,
                "asset",
                shot["title"] + " · 逐帧接触表",
                work_id=shot["work_id"],
                parent=shot["id"],
                image=rel,
                url=data["url"],
                play_url=data["play_url"],
                start=a,
                end=b,
                quality=5,
                stage="已观察",
                summary=data["reason"],
                data=data,
                tags=uniq(["逐帧接触表", *shot["tags"]]),
                domains=shot["domains"],
            )
        )
    lib.link(shot["id"], "逐帧证据", uid)
    shot["image"] = rel
    shot["data"]["sheet_id"] = uid
    # Search a single displayed cell, not the contact sheet with its captions.
    from pf_scan import _dhash
    from PIL import Image

    with Image.open(dest) as page:
        shot["data"]["focus_hashes"] = [
            _dhash(page.crop(f["box"]).convert("RGB").resize((96, 54), Image.Resampling.BOX))
            for f in data["frames"]
        ]
    return uid


def apply(lib, bundle):
    path = Path(bundle).resolve(strict=True)
    pack = json.loads(path.read_text("utf-8-sig"))
    if pack.get("format") != "reviewed-shots/1":
        raise ValueError("未知的审片清单")
    sources = pack["works"]
    for key, source in sources.items():
        row = lib.require(key)
        d = row["data"]
        if (
            row["kind"] != "work"
            or source["url"] != row["url"]
            or not re.fullmatch("[a-f0-9]{64}", source["sha256"])
        ):
            raise ValueError("原片标识无效 " + key)
        if d.get("playback", {}).get("sha256") not in (None, source["sha256"]):
            raise ValueError("需要新版本作品 " + key)
        if source["duration"] <= 0 or source["frame_count"] < 1:
            raise ValueError("缺失片长或帧数")
        d.update(playback=source, version=source["version"], visual_check=source["scope"])
        d["source"] = source["url"]
        row.update(stage="已分析", quality=5)
        lib.put(row, replace=True)
    sheets = []
    for key, entry in pack["shots"].items():
        r = lib.require(key)
        d = r["data"]
        if r["kind"] != "shot" or r["status"] != "accepted":
            raise ValueError("先审核镜头 " + key)
        source = sources[r["work_id"]]
        study = entry["study"]
        if not all(isinstance(study.get(k), str) and study[k].strip() for k in FIELDS):
            raise ValueError("拆解字段不完整 " + key)
        if d.get("study") and d["study"] != study:
            raise ValueError("已有另一版拆解，请先复核 " + key)
        evidence = entry["anchors"]
        lo, hi = evidence["range"]
        if (
            not 0 <= lo < hi <= source["frame_count"]
            or not evidence["anchors"]
            or not all(lo <= i < hi for i in evidence["anchors"] + evidence["indices"])
        ):
            raise ValueError("取样或区间错误 " + key)
        if len(evidence["hashes"]) != 3 or not all(
            re.fullmatch("[a-f0-9]{16}", h) for h in evidence["hashes"]
        ):
            raise ValueError("指纹格式错误")
        if entry.get("title") and entry["title"] != r["title"]:
            r["aliases"] = uniq(r["aliases"] + [r["title"]])
            r["title"] = entry["title"]
        r.update(quality=5 if entry.get("sheet") else 4, stage="已分析")
        d.update(
            study=study,
            anchors=evidence,
            hashes=evidence["hashes"],
            version=source["version"],
            evidence=study["frames"],
            source=source["url"],
            visual_check="全帧接触表已核对" if entry.get("sheet") else "按显示时间复看所列锚点",
            precision="段落按秒定位。原片帧号从 0 开始，逐格图按显示时间，不推算缺帧。",
            **{k: study[k] for k in ("art", "camera", "rhythm", "fx", "check")},
        )
        if entry.get("sheet"):
            sheets.append(attach(lib, r, source, entry["sheet"], path.parent))
        lib.put(r, replace=True)
    for src, relation, dst in pack.get("links", []):
        lib.require(src)
        lib.require(dst)
        lib.link(src, relation, dst)
    return dict(
        works=len(sources), shots=len(pack["shots"]), sheets=len(sheets), changes=dict(lib.counts)
    )


def decisions(lib, report):
    rows = json.loads(Path(report).read_text("utf-8-sig"))
    if len(set(x["id"] for x in rows)) != len(rows):
        raise ValueError("重复审核 ID")
    for x in rows:
        r = lib.require(x["id"])
        w = lib.require(r["work_id"])
        if (
            r["kind"] != x["kind"]
            or x["source"] != w["id"]
            or x["source_sha256"] != w["data"].get("sha256")
        ):
            raise ValueError("审核原片不匹配")
        if not x["observation"].strip() or not x["reason"].strip() or not x["frames"]:
            raise ValueError("缺少实看帧或判断依据")
        if x["status"] not in ("accepted", "skipped"):
            raise ValueError("需逐条给出审核或跳过结论")
        d = r["data"]
        if r["status"] != "review":
            if d.get("inspection") == x:
                continue
            raise ValueError("只处理待复核记录 " + r["id"])
        for linked in x["links"]:
            lib.require(linked)
            lib.link(r["id"], "复核对照", linked)
        d.update(inspection=x, review_evidence=x["observation"], decision=x["status"])
        r.update(status=x["status"], summary=x["observation"], stage="已观察")
        if r["status"] == "accepted":
            if not all(x.get(k) for k in ("method", "purpose", "delta", "reuse", "conditions", "title")):
                raise ValueError("缺少收录理由或方法")
            r.update(
                title=x["title"], stage="已分析", quality=3, aliases=uniq(r["aliases"] + [r["title"]])
            )
            d.update(
                {
                    k: x[k]
                    for k in (
                        "method",
                        "purpose",
                        "delta",
                        "reuse",
                        "conditions",
                        "params",
                        "observation",
                        "reason",
                    )
                    if k in x
                }
            )
            d["missing"] = []
        lib.put(r, replace=True)
    return dict(items=len(rows), changes=dict(lib.counts))
