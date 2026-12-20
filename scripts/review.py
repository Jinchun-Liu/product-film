"""Nonblocking, versioned local review proxies. The agent polls status and posts links."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess as sp
import sys
import time
import uuid
from datetime import datetime, timezone

WIN = os.name == "nt"
SCALE = ("scale=w='if(gte(iw,ih),min(iw,1280),min(iw,720))':"
         "h='if(gte(iw,ih),min(ih,720),min(ih,1280))':"
         "force_original_aspect_ratio=decrease:force_divisible_by=2:flags=bicubic")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save(path, obj):
    tmp = path.with_name(uuid.uuid4().hex + ".tmp")
    try:
        with tmp.open("x", encoding="utf-8") as f:
            json.dump(obj, f, indent=2, ensure_ascii=False)
        for n in range(10):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                if n == 9:
                    raise
                time.sleep(.05)
    finally:
        tmp.unlink(missing_ok=True)


def locate(binary):
    if binary:
        value = shutil.which(binary)
    else:
        value = shutil.which("ffmpeg")
        if not value:
            try:
                from imageio_ffmpeg import get_ffmpeg_exe
                value = get_ffmpeg_exe()
            except (ImportError, RuntimeError):
                value = None
    if not value:
        raise ValueError("需要 FFmpeg，请用 --ffmpeg 指定可执行文件")
    return str(Path(value).resolve())


def stamp(path):
    s = path.stat()
    if not path.is_file() or not s.st_size:
        raise ValueError("请提供已写完的非空本地片段")
    return [s.st_size, s.st_mtime_ns]


def update(folder, job, state, **fields):
    job.update(state=state, updated=now(), **fields)
    save(folder / "state.json", job)


def lower_priority():
    if not WIN:
        try:
            os.nice(10)
        except OSError:
            pass


def run(cmd):
    flags = (sp.CREATE_NO_WINDOW | sp.BELOW_NORMAL_PRIORITY_CLASS) if WIN else 0
    sp.run(cmd, stdin=sp.DEVNULL, stdout=sp.DEVNULL, check=True, creationflags=flags)


def encode(exe, folder, job, kind):
    src = Path(job["source"])
    if stamp(src) != job["stamp"]:
        raise ValueError("源片已改变，请从稳定的版本重新提交")
    target = folder / (kind + ".mp4")
    tmp = folder / (kind + ".part.mp4")
    if target.exists() or tmp.exists():
        raise ValueError("同版本输出已存在")
    common = [exe, "-nostdin", "-hide_banner", "-v", "error", "-xerror",
              "-threads", "2", "-filter_threads", "1", "-protocol_whitelist", "file"]
    vf = ("fps=fps='min(source_fps,15)':round=up," if kind == "quick" else "") + SCALE
    run(common + ["-n", "-i", str(src), "-map", "0:V:0", "-map", "0:a:0?",
                  "-map_metadata", "-1", "-map_chapters", "-1", "-vf", vf,
                  "-fps_mode", "passthrough", "-c:v", "libx264", "-preset", "veryfast",
                  "-threads:v", "2", "-crf", "23", "-pix_fmt", "yuv420p",
                  "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart",
                  "-abort_on", "empty_output_stream", str(tmp)])
    # Decode before publication. Never expose a half-written MP4 as ready.
    run(common + ["-i", str(tmp), "-map", "0:V:0", "-map", "0:a:0?",
                  "-threads:v", "1", "-abort_on", "empty_output_stream", "-f", "null", "-"])
    if stamp(src) != job["stamp"]:
        raise ValueError("转码期间源片发生变化，输出未发布")
    tmp.rename(target)
    job["ready"][kind] = str(target)


def worker(folder, exe):
    lower_priority()
    job = read(folder / "state.json")
    if job["state"] != "queued":
        return 1
    try:
        # Private mutex for encoders, separate from state and feedback. Process death
        # automatically releases it. The producer never opens or waits for this lock.
        mutex = sqlite3.connect(folder.parent / ".encoder.sqlite3", timeout=86400)
        try:
            mutex.execute("BEGIN IMMEDIATE")
            if read(folder / "state.json")["state"] != "queued":
                return 1
            for kind in (["quick", "motion"] if job["motion"] else ["quick"]):
                update(folder, job, "encoding_" + kind, pid=os.getpid())
                encode(exe, folder, job, kind)
            update(folder, job, "ready")
        finally:
            mutex.close()
    except Exception as error:
        print(error, file=sys.stderr)
        update(folder, job, "failed", error=str(error), log=str(folder / "worker.log"))
        return 1
    return 0


def label(s):
    if not re.fullmatch(r"[\w-]{1,64}", s):
        raise argparse.ArgumentTypeError("编号用汉字、字母、数字、下划线或连字符，最多 64 字符")
    return s


def enqueue(root, folder, a):
    src = a.source.resolve(strict=True)
    exe = locate(a.ffmpeg)
    job = dict(segment=a.segment, version=a.version, source=str(src), stamp=stamp(src),
               created=now(), motion=a.motion, ready={})
    root.mkdir(parents=True, exist_ok=True)
    # An approved segment may only be reopened by an explicit new revision.
    for p in root.glob("job-*/state.json"):
        old = read(p)
        if old["segment"] == a.segment and not a.reopen:
            if (p.parent / "approved.json").exists():
                raise ValueError("该段已有认可版本，确认改动范围后用新版本号和 --reopen")
    try:
        folder.mkdir()
    except FileExistsError:
        raise ValueError("同段同版已提交，使用 status 查看，改稿请换版本号") from None
    update(folder, job, "queued")
    try:
        opts = (dict(creationflags=sp.CREATE_NO_WINDOW | sp.CREATE_NEW_PROCESS_GROUP |
                     sp.BELOW_NORMAL_PRIORITY_CLASS) if WIN else dict(start_new_session=True))
        with (folder / "worker.log").open("xb") as log:
            proc = sp.Popen([sys.executable, "-B", "-X", "utf8", str(Path(__file__).resolve()),
                             "_worker", str(folder), exe], stdin=sp.DEVNULL, stdout=log,
                            stderr=sp.STDOUT, close_fds=True, **opts)
        return dict(segment=a.segment, version=a.version, state="submitted",
                    worker=proc.pid, manifest=str(folder / "state.json"))
    except OSError as err:
        update(folder, job, "failed", error=str(err))
        raise


def list_jobs(root, segment):
    results = []
    for p in root.glob("job-*/state.json"):
        job = read(p)
        if segment is not None and job["segment"] != segment:
            continue
        folder = p.parent
        job["notes"] = sorted([read(n) for n in folder.glob("note-*.json")], key=lambda n:n["at"])
        lock = folder / "approved.json"
        job["approval"] = read(lock) if lock.is_file() else None
        job["unreported"] = [k for k in job["ready"] if not (folder / ("sent-" + k + ".json")).exists()]
        results.append(job)
    return sorted(results, key=lambda j:j["created"])


def main():
    if len(sys.argv) == 4 and sys.argv[1] == "_worker":
        return worker(Path(sys.argv[2]), sys.argv[3])
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", required=True, type=Path, help="项目专用审片目录")
    subs = p.add_subparsers(dest="command", required=True)
    for cmd in ["add", "status", "sent", "feedback"]:
        s = subs.add_parser(cmd)
        if cmd == "status":
            s.add_argument("--segment", type=label)
            continue
        s.add_argument("segment", type=label)
        s.add_argument("version", type=label)
        if cmd == "add":
            s.add_argument("source", type=Path)
            s.add_argument("--motion", action="store_true", help="额外保留原帧率版")
            s.add_argument("--ffmpeg")
            s.add_argument("--reopen", action="store_true")
        elif cmd == "sent":
            s.add_argument("kind", choices=("quick", "motion"))
        elif cmd == "feedback":
            s.add_argument("text")
            flags = s.add_mutually_exclusive_group()
            flags.add_argument("--approve", action="store_true")
            flags.add_argument("--common", action="store_true")
    a = p.parse_args()
    try:
        root = a.root.resolve()
        if a.command == "status":
            out = list_jobs(root, a.segment)
        else:
            folder = root / ("job-" + a.segment + "." + a.version)
            if folder.is_symlink():
                raise ValueError("请使用本项目的普通目录")
            if a.command == "add":
                out = enqueue(root, folder, a)
            else:
                job = read(folder / "state.json")
                if (job["segment"],job["version"]) != (a.segment,a.version):
                    raise ValueError("片段或版本不一致")
                if a.command == "sent":
                    if a.kind not in job["ready"]:
                        raise ValueError("该审片文件尚未生成")
                    out = dict(at=now(), reported=a.kind)
                    save(folder / ("sent-" + a.kind + ".json"), out)
                else:
                    if not a.text.strip():
                        raise ValueError("反馈不能为空")
                    if a.approve and job["state"] != "ready":
                        raise ValueError("所有所需审片文件就绪后才能锁定")
                    out = dict(at=now(), text=a.text, common=a.common, approved=a.approve)
                    dst = folder / ("approved.json" if a.approve else "note-"+uuid.uuid4().hex+".json")
                    if dst.exists():
                        raise ValueError("该版已锁定")
                    save(dst, out)
        print(json.dumps(out, ensure_ascii=False, indent=2))
    except (OSError, ValueError, KeyError, RuntimeError) as e:
        p.error(str(e))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
