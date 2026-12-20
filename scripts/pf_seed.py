"""Import the immutable reference set without copying its sample images."""

import csv
import itertools
import json
import os
from pathlib import Path

import pf_terms as lex
from pf_store import ROOT, digest, ident, node, play, textpath

R6 = "work:r6-50"
MASTER = ROOT / "assets" / "R6_Full_Film_4K.mp4"
SHA = "dcc5b44a1b7e3caf5a0606f9b05f567b7887e322aa5dafe78135d3f835be0e04"


def readcsv(s):
    with (ROOT / "assets" / s).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def ref(bv, t):
    return f"shot:{bv}@{t}"


def beat(n):
    return f"beat:r6-{n:02}"


def master_path():
    return Path(os.environ.get("R6_MASTER", MASTER))


def migrate(lib):
    def add(r):
        old = lib.get(r["id"])
        if old and old != r:
            # Preserve any enrichments and editorial decisions made after migration.
            if old.get("data", {}).get("review_evidence"):
                return
            if r["kind"] in ("method", "note", "component", "validation"):
                lib.put(r, replace=True)
                return
            if old["data"].get("legacy") == r["data"].get("legacy") and r["data"].get("legacy"):
                return
            if (
                old["id"] == R6
                and r["data"].get("sha256")
                and (r["url"] != old["url"] or not old["data"].get("path"))
            ):
                old["data"].update(r["data"])
                old["url"] = r["url"]
                lib.put(old, replace=True)
                return
            if old["kind"] == r["kind"] and (old["id"] == R6 or old["work_id"] == R6):
                return
        lib.put(r)

    films = json.loads((ROOT / "references/clips.json").read_text("utf-8-sig"))
    # Existing personal records and edits always take precedence.
    fresh = not any(lib.get("work:" + f["bv"]) for f in films)
    for i, f in enumerate(films):
        bv = f["bv"]
        wid = "work:" + bv
        url = f"https://www.bilibili.com/video/{bv}/"
        info = {k: v for k, v in f.items() if k != "clips"}
        tutorial = any(
            x in f["title"] for x in ("教程", "讲解", "为什么", "生成器", "制作动态", "大佬分享")
        ) or bv in ("BV1XgCRBjEKR", "BV1myDAB2EsD")
        add(
            node(
                wid,
                "work",
                f["title"],
                url=url,
                summary=f["role"],
                tags=["参考片", "教程" if tutorial else "案例"],
                aliases=[bv, f["author"]],
                data={
                    **info,
                    "legacy": info,
                    "order": i,
                    "version": "P1 · 存量索引",
                    "source_id": bv,
                    "p": 1,
                    "visual_check": "存量观察记录，本次未回读外部原片",
                },
            )
        )
        for n, c in enumerate(f["clips"]):
            cid = ref(bv, c["start"])
            add(
                node(
                    cid,
                    "shot",
                    c["focus"],
                    work_id=wid,
                    parent=wid,
                    start=c["start"],
                    end=c["end"],
                    summary=c["use"],
                    tags=c["tags"],
                    aliases=c.get("keywords", []),
                    domains=lex.classify(" ".join([c["focus"], *c["tags"], c["fx"], c["camera"]])),
                    url=url,
                    play_url=play(url, c["start"]),
                    data={
                        **c,
                        "order": n,
                        "source": f["source"],
                        "precision": "整秒回看区间，可能含多个剪辑点",
                        "legacy": c,
                        "bv": bv,
                    },
                )
            )
    path = master_path()
    ok = path.is_file() and path.stat().st_size == 585301335 and digest(path) == SHA
    if path.is_file() and not ok:
        raise ValueError("R6_MASTER 与索引基准文件不同，请作为独立版本收录")
    url = path.resolve().as_uri() if ok else ""
    add(
        node(
            R6,
            "work",
            "R6 双足机械腿 · 50 米冲刺",
            stage="已应用",
            tags=["原创", "产品片", "机械腿"],
            url=url,
            summary="从二维工程图到装配，再随同一轮冲刺观察传动。",
            facets={"product": ["机器人"]},
            data=dict(
                version="4K60" if ok else "60 fps 分镜",
                duration=92,
                fps=60,
                frames=5520,
                source_id="R6-50m",
                sha256=SHA if ok else "",
                path=str(path.resolve()) if ok else "",
                sample_source="assets/r6.csv",
                source="references/casebook.md",
            ),
        )
    )
    if ok:
        add(
            node(
                "asset:r6-master",
                "asset",
                "R6 4K60 原片位置",
                stage="已应用",
                work_id=R6,
                url=url,
                quality=5,
                data=dict(
                    path=str(path.resolve()),
                    sha256=SHA,
                    location="只读外部引用",
                    version="4K60",
                    size=path.stat().st_size,
                ),
            )
        )
    actions = readcsv("r6.csv")
    groups = {}
    for field, kind in [("section", "section"), ("take", "shot")]:
        for _, items in itertools.groupby(actions, key=lambda a: a[field]):
            seq = list(items)
            r = seq[0]
            key = kind + ":r6-" + r[field]
            parent = R6 if kind == "section" else groups[r["section"]]
            groups[r[field]] = key
            add(
                node(
                    key,
                    kind,
                    r[field]
                    if kind == "section"
                    else r["take"] + " · " + r["section"] + " / " + r["focus"],
                    work_id=R6,
                    parent=parent,
                    start=int(r["start"]) / 60,
                    end=int(seq[-1]["end"]) / 60,
                    stage="已应用",
                    summary=" → ".join(x["focus"] for x in seq),
                    tags=["R6", r["section"]],
                    data=dict(source="assets/r6.csv", fps=60),
                )
            )
    for n, r in enumerate(actions, 1):
        a, b, f = map(int, (r["start"], r["end"], r["sample"]))
        image = f"@/assets/r6/{n:03}.jpg"
        if not textpath(image, lib.home).is_file():
            image = ""
        common = dict(start=a / 60, end=b / 60, work_id=R6, stage="已应用")
        add(
            node(
                beat(n),
                "beat",
                r["focus"],
                parent=groups[r["take"]],
                image=image,
                **common,
                summary=r["action"],
                tags=["R6", r["section"]],
                quality=4,
                domains=lex.classify(" ".join(r.values())),
                data={**r, "legacy": r, "fps": 60, "source": "assets/r6.csv", "order": n},
            )
        )
        add(
            node(
                f"keyframe:r6-{n:02}",
                "keyframe",
                r["focus"] + " · F" + str(f),
                parent=beat(n),
                work_id=R6,
                stage="已观察",
                image=image,
                start=f / 60,
                end=(f + 1) / 60,
                data=dict(frame=f, source=image or "assets/r6.csv",
                          sha256=digest(textpath(image, lib.home)) if image else ""),
            )
        )
        for layer, label in [("graphics", "图形"), ("sound", "声音"), ("camera", "机位")]:
            add(
                node(
                    f"layer:r6-{n:02}-{layer}",
                    "layer",
                    r["focus"] + " / " + label,
                    parent=beat(n),
                    **common,
                    summary=r[layer],
                    tags=[label],
                    data=dict(role=layer, source="assets/r6.csv", availability="分镜描述"),
                )
            )
    for i, r in enumerate(readcsv("cuts.csv")):
        f = int(r["frame"])
        lo = f + int(r["before"])
        hi = f + int(r["after"])
        key = "transition:r6-" + str(f)
        imgs = [f"@/assets/cuts/{3 * i + j:03}.jpg" for j in (1, 2, 3)]
        imgs = [p if textpath(p, lib.home).is_file() else "" for p in imgs]
        add(
            node(
                key,
                "transition",
                r["focus"],
                start=lo / 60,
                end=(hi + 1) / 60,
                work_id=R6,
                parent=R6,
                stage="已应用",
                image=imgs[1],
                tags=["R6", "闪切", "转场"],
                domains=["转场", "剪辑节奏"],
                summary=f"F{lo} → F{f} → F{hi}",
                data={
                    **r,
                    "source": "assets/cuts.csv",
                    "legacy": r,
                    "order": i,
                    "fps": 60,
                    "samples": imgs,
                },
            )
        )
        for img, frame in zip(imgs, (lo, f, hi)):
            add(
                node(
                    f"keyframe:cut-{f}-{frame}",
                    "keyframe",
                    r["focus"] + " · F" + str(frame),
                    parent=key,
                    work_id=R6,
                    image=img,
                    stage="已观察",
                    start=frame / 60,
                    end=(frame + 1) / 60,
                    data=dict(frame=frame, source=img or "assets/cuts.csv",
                              sha256=digest(textpath(img, lib.home)) if img else ""),
                )
            )
        for n, item in enumerate(actions, 1):
            if int(item["start"]) <= hi and int(item["end"]) > lo:
                lib.link(key, "接力", beat(n))
    for m in lex.METHODS:
        add(
            node(
                m["id"],
                "method",
                m["title"],
                tags=m["tags"],
                domains=m["domains"],
                summary=m["summary"],
                aliases=m["aliases"],
                data=m,
                quality=4,
            )
        )
        for s in m["refs"]:
            bv, start = s.split("@")
            lib.link(m["id"], "参考画面", ref(bv, int(start)))
        for n in m["r6"]:
            lib.link(m["id"], "应用位置", beat(n))
    for path in sorted((ROOT / "references").glob("*.md")):
        if path.stem not in (
            "art-direction",
            "casebook",
            "cinematography",
            "creative-direction",
            "materials-and-fx",
            "mechanisms",
            "production-pipeline",
            "production-r6",
            "sound-and-master",
            "toolkit",
            "library-intake",
            "directing",
            "general-animation",
            "sample-direction",
            "shot-revision",
            "director-session",
            "look-development",
            "screening",
            "async-review",
        ):
            continue
        body = path.read_text("utf-8-sig")
        src = "references/" + path.name
        for i, chunk in enumerate(body.split("\n## ")):
            name, _, content = chunk.partition("\n")
            name = name.lstrip("# ").strip()
            if not content.strip():
                continue
            key = ident("note", src, name)
            add(
                node(
                    key,
                    "note",
                    name,
                    summary=content.strip()[:190],
                    domains=lex.classify(name),
                    data={"source": src, "body": content, "order": i, "sha256": digest(path)},
                    quality=2,
                )
            )
            for m in lex.METHODS:
                if m["source"] == src and (
                    m.get("heading") == name or not m.get("heading") and m["id"] in lex.method_ids(name)
                ):
                    lib.link(m["id"], "方法出处", key)
    for r in readcsv("cuts.csv"):
        lib.link("method:flash-cut", "转场时序", "transition:r6-" + r["frame"])
    for line in (
        (ROOT / "references/casebook.md")
        .read_text("utf8")
        .split("改稿中遇到的问题")[-1]
        .split("\n## ")[0]
        .splitlines()
    ):
        cols = [s.strip() for s in line.strip(" |").split("|")]
        if len(cols) != 3 or not any("\u4e00" <= x <= "\u9fff" for x in cols[0]):
            continue
        fail = ident("failure", "r6", cols[0])
        add(
            node(
                fail,
                "failure",
                cols[0],
                summary=cols[1],
                parent=R6,
                work_id=R6,
                status="failed",
                tags=["改稿复盘"],
                data=dict(
                    source="references/casebook.md",
                    problem=cols[0],
                    correction=cols[1],
                    check=cols[2],
                    evidence="改稿与定版选择记录",
                ),
            )
        )
        for mid in lex.method_ids(" ".join(cols)):
            lib.link(fail, "修正方法", mid)
    add(
        node(
            "work:impulse-a",
            "work",
            "R6 IMPULSE A · 历史制作实测",
            summary="128 秒、120 Hz、83 镜头的独立项目。",
            tags=["生产复盘"],
            data={"source": "references/production-r6.md", "duration": 128, "fps": 120, "version": "A"},
        )
    )
    add(
        node(
            "validation:impulse-throughput",
            "validation",
            "双路渲染签收速度",
            work_id="work:impulse-a",
            summary="349 帧，9290.940 秒。串行对照仅有邻帧估算。",
            quality=4,
            domains=["渲染", "制作管理"],
            tags=["吞吐", "生产基线"],
            data={
                "source": "references/production-r6.md",
                "params": {
                    "approved": 349,
                    "seconds": 9290.940,
                    "frames_per_minute": 2.254,
                    "gpu": "4070 Ti SUPER 16 GiB",
                },
                "scope": "历史单项目实测，非本机新跑",
            },
        )
    )
    add(
        node(
            "failure:impulse-memory",
            "failure",
            "渲染中内存不足",
            status="failed",
            parent="validation:impulse-throughput",
            work_id="work:impulse-a",
            summary="保留签收帧并缩小计算块，压力大时延后重型合成。",
            data={"source": "references/production-r6.md", "evidence": "历史记录保住 3 帧并按原画质续作"},
        )
    )
    for name, title, args in [
        ("board", "分镜与离线导演板", "--help"),
        ("review", "异步分段审片与版本反馈", "--help"),
        ("director_board", "导演访谈与预演手册分镜板", "--help"),
        ("selection", "多方向选图与并排审片", "--help"),
        ("timing", "分镜时长与切换次数核对", "--help"),
        ("shots", "旧版精确检索", "--tags"),
        ("production_metrics", "签收速度统计", "--help"),
        (
            "track_boxes",
            "低频延迟框与中心连线",
            "assets/track-demo.json --out tracks.json --preview tracking.html",
        ),
    ]:
        file = ROOT / "scripts" / (name + ".py")
        if not file.exists():
            continue
        cid = "component:" + name
        add(
            node(
                cid,
                "component",
                title,
                summary="随技能安装的独立工具。" + ("按制作记录新写。" if name == "track_boxes" else ""),
                stage="已观察",
                quality=3,
                tags=["Python"],
                facets={"software": ["Python"]},
                data=dict(
                    source="scripts/" + file.name,
                    sha256=digest(file),
                    command="python -B -X utf8 scripts/" + file.name + " " + args,
                ),
            )
        )
        if name == "track_boxes":
            lib.link(cid, "实现", "method:delayed-tracking")
    report = lib.home / "核验/R6对应.json"
    if ok and report.is_file():
        proof = json.loads(report.read_text("utf-8-sig"))
        a = proof["source"]
        b = proof["summary"]["all"]
        if (
            a["sha256"] == SHA
            and a["decoded_frames"] == 5520
            and b["matched"] == 86
            and not a["pts_mismatches"]
            and not a["corrupt_frames"]
        ):
            add(
                node(
                    "validation:r6-pts",
                    "validation",
                    "R6 原片与分镜位置核对",
                    parent="asset:r6-master",
                    work_id=R6,
                    summary="5,520 帧按 PTS 连续解码。86 张样图匹配，其中 14 张与邻帧相近。",
                    stage="已观察",
                    quality=5,
                    tags=["时间基准", "帧号"],
                    data={
                        "source": "library/核验/R6对应.json",
                        "sha256": digest(report),
                        "params": b,
                        "evidence": "4K 画面和既有样帧，音频仅读取元数据",
                    },
                )
            )
    if fresh:
        from pf_study import apply
        apply(lib, ROOT / "references/studies.json")
    validate_seed(lib)


def validate_seed(lib):
    films = json.loads((ROOT / "references/clips.json").read_text("utf-8-sig"))
    for f in films:
        meta = lib.require("work:" + f["bv"])["data"]["legacy"]
        clips = [lib.require(ref(f["bv"], c["start"]))["data"]["legacy"] for c in f["clips"]]
        if {**meta, "clips": clips} != f:
            raise ValueError("片段字段不一致 " + f["bv"])
    for n, row in enumerate(readcsv("r6.csv"), 1):
        if lib.require(beat(n))["data"]["legacy"] != row:
            raise ValueError("R6 动作不一致")
    for r in readcsv("cuts.csv"):
        if lib.require("transition:r6-" + r["frame"])["data"]["legacy"] != r:
            raise ValueError("转场不一致")
    return dict(
        films=len(films),
        clips=sum(len(x["clips"]) for x in films),
        tags=len({t for x in films for c in x["clips"] for t in c["tags"]}),
        beats=len(readcsv("r6.csv")),
        transitions=len(readcsv("cuts.csv")),
    )
