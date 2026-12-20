"""Offline integration check. Generates two short synthetic sources in a temporary directory."""
import argparse
import json
from pathlib import Path
import subprocess as sp
import sys
import tempfile
import time

from review import locate


def check(exe):
    with tempfile.TemporaryDirectory(prefix="film-test-") as base:
        root = Path(base)
        work = root / "审片 测试"
        prefix = [sys.executable, "-B", "-X", "utf8", str(Path(__file__).with_name("review.py")),
                  "--root", str(work)]

        def call(*args, expected=0):
            p = sp.run(prefix + list(args), capture_output=True, encoding="utf-8", timeout=15)
            if p.returncode != expected:
                raise RuntimeError(p.stderr or p.stdout)
            return json.loads(p.stdout) if not expected else None

        def add(seg, rev, src, *args, expected=0):
            return call("add", seg, rev, src, "--ffmpeg", exe, *args, expected=expected)

        def wait_for_all():
            deadline = time.monotonic() + 90
            while time.monotonic() < deadline:
                rows = call("status")
                if all(j["state"] in ("ready", "failed") for j in rows):
                    return {(j["segment"], j["version"]): j for j in rows}
                time.sleep(.15)
            raise TimeoutError("审片进程没有按时完成")

        def clip(name, spec, audio):
            path = root / name
            cmd = [exe, "-nostdin", "-v", "error", "-f", "lavfi", "-i", spec]
            if audio:
                cmd += ["-f", "lavfi", "-i", "sine=duration=2:sample_rate=48000"]
            sp.run(cmd + ["-c:v", "libx264", "-threads", "2", "-pix_fmt", "yuv420p", str(path)],
                   check=True, timeout=30)
            return path

        first = clip("台灯 01.mp4", "testsrc2=size=640x360:rate=30:duration=2", True)
        second = clip("02.mp4", "testsrc2=size=180x320:rate=12:duration=2", False)
        broken = root / "bad.mp4"
        broken.write_bytes(b"broken")
        add("片头", "v1", first, "--motion")
        add("片头", "v1", first, expected=2)
        add("失败", "v1", broken)
        add("竖屏", "v1", second)
        jobs = wait_for_all()
        a, b = jobs["片头", "v1"], jobs["竖屏", "v1"]
        assert jobs["失败", "v1"]["state"] == "failed" and not jobs["失败", "v1"]["ready"]
        assert a["state"] == b["state"] == "ready", jobs
        assert a["unreported"] == ["quick", "motion"] and b["unreported"] == ["quick"]
        for path, n in ((a["ready"]["quick"], 30), (a["ready"]["motion"], 60), (b["ready"]["quick"], 24)):
            run = sp.run([exe, "-nostdin", "-v", "error", "-progress", "pipe:1", "-i", path,
                          "-map", "0:v:0", "-fps_mode", "passthrough", "-f", "null", "-"],
                         capture_output=True, check=True, text=True, timeout=30)
            count = [int(s.split("=")[1]) for s in run.stdout.splitlines() if s.startswith("frame=")][-1]
            assert count == n, (count, n)
        call("sent", "片头", "v1", "quick")
        call("feedback", "片头", "v1", "所有镜头控制亮部", "--common")
        call("feedback", "片头", "v1", "确认", "--approve")
        current = call("status", "--segment", "片头")[0]
        assert current["approval"] and current["notes"][0]["common"] and current["unreported"] == ["motion"]
        add("片头", "v2", second, expected=2)
        add("片头", "v2", second, "--reopen")
        add("失败", "v2", second)
        fixed = wait_for_all()
        assert len(fixed) == 5 and fixed["失败", "v2"]["state"] == fixed["片头", "v2"]["state"] == "ready"
        assert fixed["片头", "v1"]["approval"] == current["approval"]
        print("OK: worker, motion, low-fps, silent, error isolation, retry, reporting, approval, revision")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("请使用启用断言的 Python")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ffmpeg")
    check(locate(parser.parse_args().ffmpeg))
