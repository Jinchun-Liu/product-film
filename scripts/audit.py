"""Read-only local movie audit. Decode the first picture stream and first audio track."""
import argparse
from fractions import Fraction
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import sys


def executable(explicit):
    if explicit:
        return str(Path(explicit).resolve()) if Path(explicit).is_file() else explicit
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        from imageio_ffmpeg import get_ffmpeg_exe
        return get_ffmpeg_exe()
    except (ImportError, RuntimeError, OSError) as exc:
        raise ValueError("FFmpeg unavailable. Supply --ffmpeg PATH.") from exc


def run(command):
    return subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True,
                          encoding="utf-8", errors="replace")


def measure(args, report):
    movie = args.movie.resolve(strict=True)
    if not movie.is_file():
        raise ValueError("Expected a local movie file")
    digest = hashlib.sha256()
    before = movie.stat()
    with movie.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    report["sha256"] = digest.hexdigest()
    ffmpeg = executable(args.ffmpeg)
    filters = run([ffmpeg, "-hide_banner", "-filters"])
    meter = bool(re.search(r"\bloudnorm\b", filters.stdout))
    # The null muxer discards decoded output. Passthrough prevents frame synthesis.
    command = [ffmpeg, "-nostdin", "-hide_banner", "-nostats", "-progress", "pipe:1",
               "-xerror", "-err_detect", "explode", "-protocol_whitelist", "file",
               "-noautorotate", "-i", str(movie), "-map", "0:V:0", "-map", "0:a:0?"]
    if meter:
        command += ["-af", "loudnorm=print_format=json"]
    result = run(command + ["-fps_mode", "passthrough", "-f", "null", "-"])
    if result.returncode and "Unrecognized option 'fps_mode'" in result.stderr:
        result = run(command + ["-vsync", "0", "-f", "null", "-"])
    log = result.stderr
    header = log.split("Stream mapping:", 1)[0]
    streams = re.findall(r"^\s*Stream #0:\d+[^\n]*?: (Video|Audio): (.*)$", header, re.M)
    video = next((s for kind, s in streams if kind == "Video" and "(attached pic)" not in s), "")
    audio = next((s for kind, s in streams if kind == "Audio"), "")
    size = re.search(r"\b([1-9]\d*x[1-9]\d*)\b", video)
    fps = re.search(r"([\d.]+) fps\b", video)
    duration = re.search(r"Duration: (\d+):(\d+):([\d.]+)", header)
    counts = re.findall(r"^frame=\s*(\d+)$", result.stdout, re.M)
    complete = result.returncode == 0 and "progress=end" in result.stdout.splitlines()
    report.update(
        size=size[1] if size else None, fps=float(fps[1]) if fps else None,
        frames=int(counts[-1]) if counts else None, decode_complete=complete,
        duration_seconds=(3600 * int(duration[1]) + 60 * int(duration[2]) +
                          float(duration[3])) if duration else None,
        video_codec=video.split()[0] if video else None,
        has_audio=bool(audio), audio_codec=audio.split()[0] if audio else None,
        integrated_lufs=None, true_peak_dbtp=None,
    )
    errors = report["errors"]
    after = movie.stat()
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        errors.append("Movie changed during audit")
    if not complete:
        errors.append(f"FFmpeg decode failed (exit {result.returncode}): {log.strip()[-1800:]}")
        return
    if audio and meter:
        for field, key in [("integrated_lufs", "input_i"), ("true_peak_dbtp", "input_tp")]:
            readings = re.findall(r'"' + key + r'"\s*:\s*"([^"]+)"', log)
            if readings:
                value = float(readings[-1])
                report[field] = value if math.isfinite(value) else readings[-1]
    if not video or not size or not report["frames"]:
        errors.append("Missing video stream, dimensions or decoded frames")
    if args.require_audio and not audio:
        errors.append("Required audio stream is missing")
    for field in ("frames", "size", "fps"):
        expected = getattr(args, field)
        actual = report[field]
        if expected is None:
            continue
        # FFmpeg's input banner rounds common fractional frame rates to two decimals.
        if field == "fps" and actual is not None and abs(actual - float(expected)) <= 0.005:
            continue
        if actual != expected:
            errors.append(f"{field}: expected {expected}, got {actual}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("movie", type=Path)
    parser.add_argument("--fps", type=Fraction, help="reported fps, e.g. 30000/1001")
    parser.add_argument("--frames", type=int)
    parser.add_argument("--size", help="encoded WIDTHxHEIGHT")
    parser.add_argument("--require-audio", action="store_true")
    parser.add_argument("--ffmpeg", help="path to FFmpeg")
    parser.add_argument("--out", type=Path, help="also create a new JSON file")
    args = parser.parse_args()
    report = {"movie": str(args.movie), "errors": []}
    try:
        measure(args, report)
    except (OSError, ValueError, OverflowError) as exc:
        report["errors"].append(str(exc))
    report["ok"] = not report["errors"]
    if args.out:
        try:
            with args.out.open("x", encoding="utf-8") as target:
                target.write(json.dumps(report, indent=2) + "\n")
        except OSError as exc:
            report["errors"].append(f"Cannot create report: {exc}")
            report["ok"] = False
    print(json.dumps(report, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())

