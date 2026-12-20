"""Frame-accurate contact sheets. Only the requested single WebP is published."""

from __future__ import annotations

import hashlib
import os
import tempfile
from fractions import Fraction
from pathlib import Path
from urllib.parse import unquote

# Lossless sheets for an effect, not film archives. Fail closed instead of dropping frames.
_MAX_PIXELS = 16_000_000
_BUDGET = "逐帧图超过可读预算，请缩短到完整的关键动作，暂存文字记录。"


def _clock(seconds):
    ms = round(seconds * 1000)
    minutes, ms = divmod(ms, 60_000)
    return f"{minutes:02}:{ms // 1000:02}.{ms % 1000:03}"


def _tick(seconds, time_base):
    """Snap floating arithmetic noise only. Never round a cut to a nominal frame."""
    value = seconds / time_base
    nearest = round(value)
    return nearest if abs(value - nearest) < Fraction(1, 1_000_000) else value


def _thumbnail(frame, width, sar):
    import numpy as np
    from av.video.reformatter import Colorspace

    if frame.color_trc in (16, 18):
        raise ValueError("HDR 需要先确认色彩变换，请保留原始时间码并待复核。")
    rotation = frame.rotation % 360
    if rotation % 90:
        raise ValueError("原片包含非直角显示旋转，需要先核实画幅。")
    ratio = sar * frame.width / frame.height
    height = round(width * ratio if rotation % 180 else width / ratio)
    if height < 16 or width * height > _MAX_PIXELS:
        raise ValueError(_BUDGET)
    w, h = (height, width) if rotation % 180 else (width, height)
    options = {}
    if frame.colorspace in (1, 4, 5, 6, 7, 9):
        options["src_colorspace"] = Colorspace(frame.colorspace)
    tile = frame.to_image(width=w, height=h, interpolation="LANCZOS", **options)
    if rotation:
        tile = tile.rotate(rotation, expand=True)
    # Compare decoded pixels before resizing. A thin moving detail must not become
    # a false exact repeat just because two thumbnails look alike.
    try:
        pixels = frame.to_ndarray()
        if not isinstance(pixels, np.ndarray):
            raise ValueError("planar palette")
    except (ValueError, NotImplementedError):
        pixels = frame.to_ndarray(format="rgb24")
    digest = hashlib.sha256(np.ascontiguousarray(pixels)).hexdigest()
    signal = np.array(tile.resize((32, 18)), dtype=np.int16)
    return tile, digest, signal


def _variable(times):
    # Coarse time bases can alternate 33 and 34 ticks for CFR 30 fps.
    deltas = [r - l for l, r in zip(times, times[1:])]
    if not deltas:
        return False
    low, high = min(deltas), max(deltas)
    if low == high:
        return False
    if high - low > 1 or low < 5:
        return True
    expected = (times[-1] - times[0]) / len(deltas)
    return any(abs(t - times[0] - expected * i) > 1.01 for i, t in enumerate(times))


def _decode(source, start, end, width):
    import av

    # A seekable in-memory playback buffer can be examined without persisting the film.
    media = source if hasattr(source, "read") else str(source)
    with av.open(media, mode="r", options={"protocol_whitelist": "file"}) as reader:
        if not reader.streams.video:
            raise ValueError("文件中没有视频流。")
        video = reader.streams.video[0]
        ctx = video.codec_context
        ctx.thread_count = 4
        ctx.thread_type = "AUTO"
        base = Fraction(video.time_base)
        rate = video.average_rate or video.guessed_rate
        sar = video.sample_aspect_ratio or Fraction(1)
        lo, hi = _tick(start, base), _tick(end, base)
        times, packet_pts, frames, tiles, probes = [], [], [], [], []
        previous, finished, last_duration = None, False, 0
        # Count actual decoded display frames from the beginning even with B-frames,
        # edit lists and a non-zero first PTS. Packet timing only informs VFR detection.
        for packet in reader.demux(video):
            if packet.pts is not None:
                packet_pts.append(packet.pts)
            if finished:
                continue
            for frame in packet.decode():
                if frame.pts is None or frame.time_base != base or frame.is_corrupt:
                    raise ValueError("缺少可靠显示时间或检测到损坏帧，保留为待复核。")
                if times and frame.pts <= times[-1]:
                    raise ValueError("显示时间未严格递增，无法证明帧序。")
                times.append(frame.pts)
                last_duration = frame.duration or 0
                offset = frame.pts - times[0]
                if offset < lo:
                    previous = frame
                    continue
                if not probes:
                    probes.append(_thumbnail(previous, width, sar)[1:] if previous else None)
                    previous = None
                if offset >= hi:
                    probes.append(_thumbnail(frame, width, sar)[1:])
                    finished = True
                    break
                tile, digest, signal = _thumbnail(frame, width, sar)
                if tiles and tile.size != tiles[0].size:
                    raise ValueError("片段内显示画幅发生变化，需要分别判断。")
                if (len(tiles) + 1) * width * tile.height > _MAX_PIXELS or len(tiles) >= 240:
                    raise ValueError(_BUDGET)
                frames.append(
                    dict(
                        index=len(times) - 1,
                        local_index=len(frames),
                        pts=frame.pts,
                        time=float(offset * base),
                    )
                )
                tiles.append(tile)
                probes.append((digest, signal))
        if not frames:
            raise ValueError("指定时间内没有可显示的帧。")
        if not finished:
            probes.append(None)
            if last_duration and hi > times[-1] - times[0] + last_duration:
                raise ValueError("出点超过视频末帧的结束时间。")
            if video.frames and video.frames > len(times):
                raise ValueError("解码帧少于源文件声明的帧数，需复核。")
        vfr = _variable(times)
        if finished and len(packet_pts) > len(times):
            vfr = vfr or _variable(sorted(set(packet_pts)))
        for row in frames:
            i = row["index"]
            duration = (times[i + 1] - times[i]) if i + 1 < len(times) else last_duration
            row["duration"] = float(duration * base) if duration else None
        info = dict(
            count=len(frames),
            frames=frames,
            time_base=str(base),
            first_pts=times[0],
            fps=float(rate) if rate else None,
            rate=str(rate) if rate else None,
            vfr=vfr,
            stream=video.index,
            sample_aspect_ratio=str(sar),
        )
        _inspect(info, probes)
        return info, tiles


def _inspect(info, probes):
    """Flags are candidates for visual review, never grounds for removing a cell."""
    import numpy as np

    flags = dict(flashes=[], repeats=[], near_repeats=[], black_frames=[], white_frames=[])
    frames = info["frames"]
    levels = [float(p[1].mean()) if p is not None else None for p in probes]
    flashes = set()
    for i, row in enumerate(info["frames"]):
        prev, (digest, a), nxt = probes[i : i + 3]
        index = row["index"]
        if np.mean(a < 15) > 0.98:
            flags["black_frames"].append(index)
        if np.mean(a > 240) > 0.98:
            flags["white_frames"].append(index)
        if prev is not None:
            if prev[0] == digest:
                flags["repeats"].append(index)
            elif np.abs(prev[1] - a).mean() < 1.0:
                flags["near_repeats"].append(index)
        if prev is not None and nxt is not None:
            before, after = prev[1], nxt[1]
            jump = min(np.abs(a - before).mean(), np.abs(a - after).mean())
            overshoot = min((a - before).mean(), (a - after).mean())
            undershoot = min((before - a).mean(), (after - a).mean())
            if max(overshoot, undershoot) >= 48 or (jump >= 70 and np.abs(before - after).mean() < 24):
                flashes.add(index)
        # Catch short bright or dark holds that bridge a cut. Keep intervals in
        # display time, since six frames do not last equally long in every source.
        if prev is not None and abs(levels[i + 1] - levels[i]) >= 48:
            sign = 1 if levels[i + 1] > levels[i] else -1
            elapsed, weakest = 0.0, float("inf")
            for j in range(i, len(frames)):
                elapsed += frames[j]["duration"] or float("inf")
                if elapsed > 0.150001 or levels[j + 2] is None:
                    break
                weakest = min(weakest, sign * levels[j + 1])
                if weakest - sign * levels[i] < 42:
                    break
                if weakest - sign * levels[j + 2] >= 42:
                    flashes.update(range(index, frames[j]["index"] + 1))
                    break
    flags["flashes"] = sorted(flashes)
    info.update(flags)


def _font(size, mono=False, bold=False):
    from PIL import ImageFont

    if mono:
        names = ("consola.ttf", "DejaVuSansMono.ttf", "Menlo.ttc")
    else:
        names = (("msyhbd.ttc",) if bold else ()) + (
            "msyh.ttc",
            "NotoSansSC-VF.ttf",
            "NotoSansCJK-Regular.ttc",
            "PingFang.ttc",
            "DejaVuSans.ttf",
        )
    for name in names:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            pass
    return ImageFont.load_default(size=size)


def _wrap(value, font, width):
    text = " ".join(str(value).splitlines()).strip()
    while text:
        lo, hi = 1, len(text)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if font.getlength(text[:mid]) <= width:
                lo = mid
            else:
                hi = mid - 1
        yield text[:lo]
        text = text[lo:]


def _compose(info, tiles, columns):
    from PIL import Image, ImageDraw

    cols = min(columns, len(tiles))
    rows = (len(tiles) + cols - 1) // cols
    w, h = tiles[0].size
    margin, gap, band = 20, 6, 30
    inside = cols * w + (cols - 1) * gap
    wide = inside + 2 * margin
    ink, sub, aqua, back = "#edf4f5", "#a0b7c3", "#59e3cf", "#0b1217"
    kind = "VFR  /  NOMINAL FPS" if info["vfr"] else "FPS"
    speed = f"{float(info['fps']):.5f}".rstrip("0").rstrip(".") if info["fps"] else "?"
    timing = (
        f"[{_clock(info['start'])}, {_clock(info['end'])})     "
        f"{kind} {speed}     {info['count']} FRAMES     TIME BASE {info['time_base']}"
    )
    specs = [
        (info["title"], _font(24, bold=True), ink, 35),
        (f"{info['version']}    /    {info['source_id']}", _font(15), sub, 23),
        (timing, _font(16, mono=True), aqua, 25),
        ("SOURCE   " + unquote(info["url"]), _font(13), sub, 19),
        ("PLAY        " + unquote(info["play_url"]), _font(13), sub, 19),
    ]
    lines, height = [], 14
    for message, face, color, step in specs:
        for line in _wrap(message, face, inside):
            lines.append((line, face, color, height))
            height += step
    top = height + 15
    tall = top + rows * (h + band + gap) - gap + margin
    if max(wide, tall) > 16383 or wide * tall > _MAX_PIXELS:
        raise ValueError(_BUDGET)
    canvas = Image.new("RGB", (wide, tall), back)
    draw = ImageDraw.Draw(canvas)
    for line, face, color, y in lines:
        draw.text((margin, y), line, fill=color, font=face)
    mono = _font(15 if w >= 250 else 12, mono=True)
    draw.line((margin, top - 7, wide - margin - 1, top - 7), fill="#32454f")
    for i, (tile, row) in enumerate(zip(tiles, info["frames"])):
        r, c = divmod(i, cols)
        x = margin + c * (w + gap)
        y = top + r * (h + band + gap)
        canvas.paste(tile, (x, y))
        row["box"] = [x, y, x + w, y + h]
        row["sha256"] = hashlib.sha256(tile.tobytes()).hexdigest()
        draw.rectangle((x, y + h, x + w - 1, y + h + band - 1), fill="#15212a")
        label = f"F{row['index']:05}  +{i:03}"
        stamp = _clock(row["time"])
        if mono.getlength(label + stamp) + 20 > w:
            raise ValueError(_BUDGET)
        draw.text((x + 7, y + h + 6), label, font=mono, fill=aqua)
        draw.text((x + w - 7, y + h + 6), stamp, font=mono, fill=ink, anchor="ra")
    info.update(columns=cols, rows=rows, width=wide, height=tall, tile_width=w, tile_height=h)
    return canvas


def _publish(canvas, output, info):
    from PIL import Image

    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=output.parent, suffix=".webp", delete=False) as temp:
        scratch = Path(temp.name)
    try:
        canvas.save(scratch, "WEBP", lossless=True, method=3)
        with Image.open(scratch) as check:
            check.load()
            if check.format != "WEBP" or check.size != canvas.size:
                raise ValueError("接触表回读尺寸有误。")
            for row in info["frames"]:
                cell = check.crop(tuple(row["box"])).convert("RGB")
                if hashlib.sha256(cell.tobytes()).hexdigest() != row["sha256"]:
                    raise ValueError(f"源帧 {row['index']} 缩图回读不同。")
            info["verified_cells"] = len(info["frames"])
        info["bytes"] = scratch.stat().st_size
        info["sha256"] = hashlib.sha256(scratch.read_bytes()).hexdigest()
        if os.name == "nt":
            # On Windows rename fails if the target already exists.
            os.rename(scratch, output)
        else:
            os.link(scratch, output)
    finally:
        scratch.unlink(missing_ok=True)


def make_sheet(
    source, output, start, end, *, title, version, source_id, url, play_url, width=320, columns=6
):
    """Create a new lossless WebP covering [start,end) in display seconds.

    Absolute frame numbers and local indices are zero-based. Time is relative
    to first_pts and each pts is the unmodified stream timestamp in time_base.
    """
    try:
        source, output = Path(source).resolve(strict=True), Path(output)
        if not source.is_file():
            raise ValueError("需要可读取的原始视频文件。")
        if output.suffix.lower() != ".webp" or output.is_symlink() or output.exists():
            raise ValueError("输出必须是未使用的 WebP 路径，已有文件不会覆盖。")
        start, end = Fraction(str(start)), Fraction(str(end))
        if not 0 <= start < end:
            raise ValueError("需要非负入点和较晚的出点。")
        if not isinstance(width, int) or not 192 <= width <= 1280:
            raise ValueError("格宽应在 192 至 1280 像素之间。")
        if not isinstance(columns, int) or not 1 <= columns <= 16:
            raise ValueError("列数应在 1 至 16 之间。")
        attrs = dict(title=title, version=version, source_id=source_id, url=url, play_url=play_url)
        if any(v is None or not str(v).strip() or len(str(v)) > 4096 for v in attrs.values()):
            raise ValueError("需要完整的片名、版本、来源 ID、原片和起播地址。")
        before = source.stat()
        info, tiles = _decode(source, start, end, width)
        after = source.stat()
        if (before.st_size, before.st_mtime_ns, before.st_ino) != (
            after.st_size,
            after.st_mtime_ns,
            after.st_ino,
        ):
            raise ValueError("读取期间原片发生了变化。")
        info.update({k: str(v) for k, v in attrs.items()}, start=float(start), end=float(end))
        canvas = _compose(info, tiles, columns)
        _publish(canvas, output, info)
        return info
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"接触表生成失败，{exc}") from exc
