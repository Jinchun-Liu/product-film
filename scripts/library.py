"""Animation library CLI. The global --home option selects an isolated database."""

from __future__ import annotations

import argparse
import json
import math
import os
import sqlite3
import subprocess
import sys
from fractions import Fraction
from pathlib import Path

import pf_terms as lex
from pf_store import DEFAULT, KINDS, STAGES, STATUS, Library, dump, safe_output


def sec(v):
    try:
        xs = str(v).split(":")
        if len(xs) > 3:
            raise ValueError()
        n = sum(float(Fraction(x)) * 60**i for i, x in enumerate(reversed(xs)))
        if not math.isfinite(n) or n < 0:
            raise ValueError()
        return n
    except (ValueError, ZeroDivisionError):
        raise argparse.ArgumentTypeError("用秒数、分:秒或帧数/帧率")


def read(path):
    return json.loads(Path(path).read_text("utf-8-sig"))


def emit(o):
    print(json.dumps(o, ensure_ascii=False, indent=2, allow_nan=False))


def args(argv):
    p = argparse.ArgumentParser(description="动画素材库 · 查询、拆片、验证与入库")
    p.add_argument("--home", type=Path, default=DEFAULT, help="数据库所在目录")
    sub = p.add_subparsers(dest="action", required=True)
    for k in ["migrate", "stats", "check", "terms"]:
        sub.add_parser(k)
    s = sub.add_parser("find", help="口语、分类、图片、运动检索")
    s.add_argument("words", nargs="*")
    s.add_argument("--kind", choices=KINDS)
    s.add_argument("--status", choices=(*STATUS, "all"), default="accepted")
    s.add_argument("--stage", choices=STAGES)
    s.add_argument("--domain")
    s.add_argument("--image", type=Path)
    s.add_argument("--motion")
    s.add_argument("--tag", action="append", default=[])
    s.add_argument("--facet", action="append", default=[])
    s.add_argument("--limit", type=int, default=8)
    s.add_argument("--json", action="store_true")
    s = sub.add_parser("case", help="只读查询技能内置分镜与复盘，无需数据库")
    s.add_argument("project", choices=("impulse-a", "r6-50"))
    s.add_argument("words", nargs="*", help="多个词须同时命中")
    at = s.add_mutually_exclusive_group()
    at.add_argument("--frame", type=int, help="从 0 起算的原片帧号")
    at.add_argument("--time", help="秒、分:秒或帧数/帧率")
    s.add_argument("--out", type=Path, help="把完整案例写入新 HTML 分镜板，不能同时筛选")
    s.add_argument("--json", action="store_true")
    s = sub.add_parser("show")
    s.add_argument("key")
    s.add_argument("--history", action="store_true")
    s = sub.add_parser("browse")
    s.add_argument("--out", type=Path)
    s = sub.add_parser("scan", help="只分析本地视频，输出可审核清单")
    s.add_argument("video", type=Path)
    s.add_argument("--start", type=sec, default=0)
    s.add_argument("--end", type=sec)
    s.add_argument("--out", type=Path)
    s = sub.add_parser("inbox", help="只读列出正常素材")
    s.add_argument("root", type=Path)
    s.add_argument("--out", type=Path)
    s = sub.add_parser("ingest")
    s.add_argument("input", type=Path)
    s.add_argument("--scan", action="store_true")
    s.add_argument("--dry-run", action="store_true")
    s = sub.add_parser("review")
    s.add_argument("key")
    s.add_argument(
        "decision",
        choices=["accepted", "review", "bookmark", "failed", "skipped", "duplicate", "variant"],
    )
    s.add_argument("--evidence", required=True)
    s.add_argument("--other", default="")
    s.add_argument("--stage", choices=STAGES)
    s.add_argument("--detail", type=Path)
    s = sub.add_parser("sheet")
    s.add_argument("key")
    s.add_argument("--start", type=sec)
    s.add_argument("--end", type=sec)
    s.add_argument("--why", required=True)
    s.add_argument("--columns", type=int, default=6)
    s.add_argument("--width", type=int, default=320)
    s = sub.add_parser("board")
    s.add_argument("keys", nargs="+")
    s.add_argument("--fps", type=int, default=30)
    s.add_argument("--seconds", type=float)
    s.add_argument("--out", type=Path, required=True)
    for key in ("export", "restore", "study", "decisions"):
        s = sub.add_parser(key)
        s.add_argument("file", type=Path)
    return p.parse_args(argv)


def output(obj, path):
    if path:
        if path.suffix.lower() != ".json":
            raise ValueError("输出路径须为 .json")
        safe_output(path, dump(obj) + "\n")
        emit({"file": str(path), "bytes": path.stat().st_size})
    else:
        emit(obj)


def run(a):
    cmd = a.action
    if cmd == "case":
        from pf_case import display, search, write_board

        if a.out and (a.words or a.frame is not None or a.time is not None):
            raise ValueError("输出整片分镜时请去掉搜索词、--frame 和 --time")
        result = search(a.project, " ".join(a.words), a.frame, a.time)
        if a.out:
            emit(write_board(result, a.out))
            return
        if a.json:
            emit(result)
        else:
            print(display(result))
        return
    if cmd == "terms":
        emit(
            {
                "fields": lex.FACETS,
                "domains": lex.DOMAINS,
                "methods": {m["id"]: m["title"] for m in lex.METHODS},
            }
        )
        return
    if cmd == "scan":
        from pf_intake import analyze

        output(analyze(a.video, a.start, a.end), a.out)
        return
    if cmd == "inbox":
        from pf_inbox import discover

        output(discover(a.root), a.out)
        return
    if cmd == "ingest" and a.dry_run:
        import tempfile

        from pf_intake import intake

        with tempfile.TemporaryDirectory() as td, Library(a.home) as lib:
            target = Path(td) / "library.sqlite3"
            with sqlite3.connect(target) as copy:
                lib.db.backup(copy)
            copy.close()
            with Library(td, write=True) as test:
                result = intake(test, read(a.input), a.scan)
        emit(dict(dry_run=True, **result))
        return
    with Library(
        a.home,
        write=cmd in ("ingest", "sheet", "review", "study", "decisions"),
        create=cmd in ("migrate", "restore"),
    ) as lib:
        if cmd == "migrate":
            from pf_seed import migrate, validate_seed

            migrate(lib)
            result = {"home": str(lib.home), "source": validate_seed(lib), "changes": dict(lib.counts)}
        elif cmd in ("study", "decisions"):
            import pf_study

            result = pf_study.apply(lib, a.file) if cmd == "study" else pf_study.decisions(lib, a.file)
        elif cmd == "ingest":
            from pf_intake import intake

            result = intake(lib, read(a.input), a.scan)
        elif cmd == "review":
            from pf_ops import review

            result = review(
                lib, a.key, a.decision, a.evidence, a.other, a.stage, read(a.detail) if a.detail else None
            )
        elif cmd == "sheet":
            from pf_ops import sheet

            result = sheet(lib, a.key, a.start, a.end, a.why, a.columns, a.width)
        elif cmd == "find":
            from pf_query import display, search

            if not 1 <= a.limit <= 1000 or any("=" not in f for f in a.facet):
                raise ValueError("limit 范围 1–1000，分类格式为 --facet product=机器人")
            result = search(
                lib,
                " ".join(a.words),
                kind=a.kind,
                status=a.status,
                stage=a.stage,
                motion=a.motion,
                image=a.image,
                domain=a.domain,
                facets=[f.split("=", 1) for f in a.facet],
                limit=a.limit,
                tags=a.tag,
            )
            if not a.json:
                print(display(result))
                return
        elif cmd == "show":
            r = lib.require(a.key)
            result = dict(
                record=next(x for x in lib.catalog() if x["id"] == r["id"]), links=lib.related(a.key)
            )
            if a.history:
                result["history"] = [
                    json.loads(x[0])
                    for x in lib.db.execute(
                        "SELECT doc FROM history WHERE entry=? ORDER BY rev", (a.key,)
                    )
                ]
        elif cmd == "stats":
            result = lib.stats()
        elif cmd == "check":
            from pf_ops import check

            result = check(lib)
            if result["errors"] or result["integrity"] != "ok":
                emit(result)
                return 2
        elif cmd == "export":
            output(lib.snapshot(), a.file)
            return
        elif cmd == "restore":
            lib.restore(read(a.file))
            result = dict(changes=dict(lib.counts))
        elif cmd == "browse":
            from pf_browse import render

            dst = a.out or lib.home / "动画素材库.html"
            render(lib.catalog(), dst)
            result = {"file": str(dst), "bytes": dst.stat().st_size}
        elif cmd == "board":
            from pf_query import storyboard

            result = storyboard(lib, a.keys, a.out, a.fps, a.seconds)
    emit(result)


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf8")
    a = args(argv)
    if a.action in ("sheet", "scan", "ingest", "study") or getattr(a, "image", None):
        from importlib.util import find_spec

        if any(not find_spec(k) for k in ("av", "PIL", "numpy")):
            exe = Path(os.environ.get("ANIMATION_PYTHON") or sys.executable)
            if exe.is_file() and exe.resolve() != Path(sys.executable).resolve():
                return subprocess.call(
                    [
                        str(exe),
                        "-B",
                        "-X",
                        "utf8",
                        str(Path(__file__).resolve()),
                        *(argv if argv is not None else sys.argv[1:]),
                    ]
                )
            if a.action != "ingest" or a.scan:
                raise ValueError("媒体分析需安装 av、numpy 和 Pillow，或设置 ANIMATION_PYTHON")
    return run(a)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, KeyError, TypeError, sqlite3.Error, OSError, ImportError) as e:
        print("操作未完成，" + str(e), file=sys.stderr)
        sys.exit(2)
