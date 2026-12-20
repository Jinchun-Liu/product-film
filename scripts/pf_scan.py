"""Read-only video analysis. All times are seconds from the first displayed PTS.

Only a pair of thumbnails is needed for frame differences, plus one short-term
anchor for patch motion. No thumbnails or video are returned or written.
The cut, flash, repeated-frame and motion labels are review candidates.
"""

from __future__ import annotations

import hashlib
import math
import re
from pathlib import Path
from statistics import median

# Keep the text-only search paths usable without the media dependencies.
_SIZE = (96, 54)
_HASH_RE = re.compile(r"[a-fA-F0-9]{16}\Z")
_EPS = 1e-8


def distance(a: str, b: str) -> float:
    """Normalized Hamming distance of two 64-bit dHashes."""
    if not all(isinstance(x, str) and _HASH_RE.fullmatch(x) for x in (a, b)):
        raise ValueError("dHash 需要 16 个十六进制字符")
    return (int(a, 16) ^ int(b, 16)).bit_count() / 64


def _dhash(im) -> str:
    import numpy as np
    from PIL import Image

    small = np.asarray(im.convert("L").resize((9, 8), Image.Resampling.LANCZOS))
    # One code value of dead band reduces quantization noise in smooth gradients.
    return np.packbits(np.diff(small.astype(np.int16), axis=1) > 1).tobytes().hex()


def image_hash(source) -> str:
    """Use the same orientation and dHash as the video scanner for an image."""
    from PIL import Image, ImageOps

    with Image.open(Path(source)) as im:
        corrected = ImageOps.exif_transpose(im)
        return _dhash(corrected.convert("RGB").resize(_SIZE, Image.Resampling.BOX))


def _flow(previous, current):
    """Screen-space displacement in 24 patches. Never equate this to camera motion."""
    import numpy as np

    y, x = np.mgrid[10:44:11, 10:86:15]
    y, x = y.ravel(), x.ravel()
    windows = np.lib.stride_tricks.sliding_window_view
    ref = windows(previous, (9, 9))[y - 4, x - 4]
    textured = ref.std(axis=(1, 2)) >= 0.035
    if not textured.any():
        return None
    ref, y, x = ref[textured], y[textured], x[textured]
    area = windows(current, (19, 19))[y - 9, x - 9]
    test = windows(area, (9, 9), axis=(1, 2)).reshape(len(ref), 121, 81)
    test = test - test.mean(axis=2, keepdims=True)
    ref = ref.reshape(len(ref), 1, 81)
    ref = ref - ref.mean(axis=2, keepdims=True)
    # Normalized patch correlation discounts global changes in light intensity.
    norm = np.linalg.norm(ref, axis=2) * np.linalg.norm(test, axis=2)
    corr = (ref * test).sum(axis=2) / np.maximum(norm, 1e-6)
    corr[:, 60] += 0.04  # static tie-breaker for periodic patterns
    best = corr.argmax(axis=1)
    keep = corr.max(axis=1) >= 0.78
    if not keep.any():
        return None
    dy, dx = best[keep] // 11 - 5, best[keep] % 11 - 5
    mov = (dx != 0) | (dy != 0)
    qty = int(mov.sum())
    if not qty:
        return "稳态"
    if qty < 0.46 * len(dx) or qty < 4:
        return "局部位移"
    vectors = np.stack([dx[mov], dy[mov]], axis=1)
    points = np.stack([x[keep][mov] - 47.5, y[keep][mov] - 26.5], axis=1)
    unit = vectors / np.linalg.norm(vectors, axis=1, keepdims=True)
    radial = (unit * points).sum(axis=1) / np.linalg.norm(points, axis=1)
    if abs(radial.mean()) > 0.72 and np.linalg.norm(unit.mean(axis=0)) < 0.65:
        return "径向外扩" if radial.mean() > 0 else "径向内收"
    if np.linalg.norm(unit.mean(axis=0)) < 0.70:
        return "多向位移"
    hx, hy = unit.mean(axis=0)
    direction = ("右" if hx > 0 else "左") if abs(hx) >= abs(hy) else ("下" if hy > 0 else "上")
    return "画面向" + direction + "位移"


def _signals(frame, prev):
    """Area-reduce in the decoder before transferring RGB to Python."""
    import numpy as np
    from PIL import Image

    rgb = frame.reformat(
        width=_SIZE[0], height=_SIZE[1], format="rgb24", interpolation="AREA"
    ).to_ndarray()
    angle = getattr(frame, "rotation", 0) or 0
    if angle % 360:
        rgb = np.rot90(rgb, round(angle / 90))
        rgb = np.asarray(Image.fromarray(rgb).resize(_SIZE))
    im = Image.fromarray(rgb)
    thumb = im.resize((6, 4), Image.Resampling.BOX).tobytes()
    color = rgb.astype(np.float32) / 255
    y = color @ np.array([0.299, 0.587, 0.114], np.float32)
    row = dict(
        h=_dhash(im),
        thumb=thumb,
        light=float(y.mean()),
        contrast=float(y.std()),
        saturation=float(np.ptp(color, axis=2).mean()),
        tint=float((color[:, :, 2] - color[:, :, 0]).mean()),
        score=0.0,
        step=0.0,
        change=0.0,
        repeated=False,
    )
    if prev is not None:
        delta = np.abs(color - prev[0])
        change = y - prev[1]
        step = float(change.mean())
        structure = float(np.abs(change - step).mean())
        score = 0.5 * delta.mean() + 0.25 * (delta.max(axis=2) > 0.15).mean() + 0.25 * structure
        row.update(score=float(score), step=step, change=structure, repeated=bool(delta.max() == 0))
    return row, (color, y)


def _boundaries(rows):
    """Adaptive hard-cut peaks. Collapse short opposite light impulses into flashes."""
    n = len(rows)
    edges = []
    for i, row in enumerate(rows):
        if row["score"] < 0.125:
            continue
        # A patterned image with a near-uniform exposure step retains its geometry.
        if row["change"] < 0.016 and abs(row["step"]) > 0.10 and rows[i - 1]["contrast"] > 0.04:
            continue
        neighbors = [
            r["score"] for r in rows[max(1, i - 6) : i + 7] if r is not row and not r["repeated"]
        ]
        if row["score"] > 2.05 * (median(neighbors) if len(neighbors) > 2 else 0) + 0.026:
            edges.append(i)
    # Ignore a weak shoulder beside a much stronger editing point (e.g. a
    # sliding wipe). Keep strong short inserts and all flash evidence below.
    cuts = set()
    for k, i in enumerate(edges):
        near = edges[max(0, k - 3) : k + 4]
        if all(
            rows[i]["score"] >= 0.55 * rows[j]["score"]
            for j in near
            if abs(rows[i]["t"] - rows[j]["t"]) <= 0.05 + _EPS
        ):
            cuts.add(i)
    flashes = []
    original_edges = set(edges)
    i = 1
    while i < n - 1:
        step = rows[i]["step"]
        if abs(step) < 0.17:
            i += 1
            continue
        j = i + 1
        while j < n and rows[j]["t"] - rows[i]["t"] <= 0.135 + _EPS:
            if rows[j]["step"] * (1 if step > 0 else -1) < -0.16:
                break
            j += 1
        if j == n or rows[j]["t"] - rows[i]["t"] > 0.135 + _EPS:
            i += 1
            continue
        if step > 0:
            kind = "闪白" if rows[i]["light"] >= 0.88 else "亮闪"
        else:
            kind = "闪黑" if rows[i]["light"] <= 0.12 else "暗闪"
        flashes.append((i, j, kind))
        # A flash across a cut may contain a structural edit, as in a negative
        # overlay. Use that interior change first. If the image simply returned,
        # neither pulse edge should split the action.
        interior = [k for k in range(i + 1, j) if k in original_edges]
        cuts.difference_update(range(i, j + 1))
        before, after = rows[i - 1], rows[j]
        delta = sum(abs(a - b) for a, b in zip(before["thumb"], after["thumb"])) / (72 * 255)
        if interior:
            cuts.add(max(interior, key=lambda k: rows[k]["change"]))
        elif delta > 0.12 or (delta > 0.055 and distance(before["h"], after["h"]) > 0.24):
            cuts.add(j)
        i = j + 1
    return sorted(cuts), flashes


def _motion(rows, anchor, pulses):
    from collections import Counter

    valid = [r["flow"] for r in rows if r.get("flow") and r["anchor"] >= anchor]
    moving = Counter(label for label in valid if label != "稳态")
    spread = max(r["light"] for r in rows) - min(r["light"] for r in rows)
    strength = median([r["change"] for r in rows[1:]] or [0.0])
    if moving and sum(moving.values()) >= len(valid) * 0.18:
        label, count = moving.most_common(1)[0]
        return label if count >= sum(moving.values()) * 0.55 else "多向位移"
    if spread > 0.09 and strength < 0.012:
        return "亮度脉冲" if pulses else "明暗变化"
    if strength > 0.008:
        return "画面变化"
    return "低运动" if len(rows) > 1 else "单帧"


def _beats(rows, stop, pulses, motion):
    """Use PTS-normalized contrast activity. Spacing is in seconds, not frames."""
    values = [0.0]
    for a, b in zip(rows, rows[1:]):
        dt = b["t"] - a["t"]
        values.append((b["change"] + 0.3 * abs(b["step"])) / dt)
    strongest = max(values)
    # Prefer the middle of a flat-topped peak. Frame duplication on a slow
    # copy should not make the selected fingerprint jump to the first frame.
    peak = (
        min(
            (k for k, v in enumerate(values) if v >= 0.985 * strongest),
            key=lambda k: abs(k - len(rows) // 2),
        )
        if strongest > 0.015
        else len(rows) // 2
    )
    if len(rows) < 3 or strongest <= 0.015:
        return peak, "中间取样", [dict(start=rows[0]["t"], end=stop, title=motion)]
    base = median(v for v, row in zip(values[1:], rows[1:]) if not row["repeated"])
    t = [r["t"] for r in rows] + [stop]
    # A genuine dwell separates two actions even if their peak speeds match.
    # Do not split on isolated holds in undercranked or retimed footage.
    holds = []
    floor = max(0.015, min(0.060, 0.08 * strongest))
    k = 0
    while k < len(rows):
        if values[k] > floor:
            k += 1
            continue
        left = k
        while k < len(rows) and values[k] <= floor:
            k += 1
        if t[k] - t[left] >= 0.18 and k - left > 1:
            holds.append((left, k))
    peaks = []
    for k in range(2, len(rows) - 1):
        if (
            values[k] > max(base * 1.65, 0.15, 0.20 * strongest)
            and values[k - 1] <= values[k] > values[k + 1]
        ):
            if abs(rows[k]["t"] - rows[peak]["t"]) >= 0.25 and (
                not peaks or rows[k]["t"] - rows[peaks[-1]]["t"] >= 0.25
            ):
                peaks.append(k)
    peaks.append(peak)
    peaks.sort()
    bounds = [0]
    for left, right in zip(peaks, peaks[1:]):
        bounds.append(min(range(left + 1, right + 1), key=values.__getitem__))
    bounds.append(len(rows))
    breaks = sorted({*bounds, *(k for pair in holds for k in pair)})
    rests = {a: b for a, b in holds}
    beats, role = [], "变化峰值"
    rest_until = 0
    for a, b in zip(breaks, breaks[1:]):
        if a < rest_until:
            continue
        if a in rests:
            rest_until = rests[a]
            beats.append(dict(start=t[a], end=t[rest_until], title="停留"))
            continue
        p = peak if a <= peak < b else max(range(a, b), key=values.__getitem__)
        title = "亮度峰值" if abs(rows[p]["step"]) > 2 * rows[p]["change"] else "变化峰值"
        if any(first <= rows[p]["index"] <= last for first, last, _ in pulses):
            title = "闪帧交接"
        if p == peak:
            role = title
        beats.append(dict(start=t[a], end=t[b], title=title, peak=t[p], index=rows[p]["index"]))
    return peak, role, beats


def _shot(rows, stop, number, pulses):
    first, last = rows[0], rows[-1]
    motion = _motion(rows, first["index"], pulses)
    peak, role, beats = _beats(rows, stop, pulses, motion)
    markers = [(first, "起幅"), (rows[peak], role), (last, "落幅")]
    level = median(r["light"] for r in rows)
    sat = median(r["saturation"] for r in rows)
    tint = median(r["tint"] for r in rows)
    tags = [motion]
    if motion.startswith("画面向"):
        tags.append("横向位移" if motion[3] in "左右" else "纵向位移")
    if level <= 0.24:
        tags.append("暗调")
    if level >= 0.74:
        tags.append("亮调")
    if sat <= 0.055:
        tags.append("低饱和")
    if sat > 0.30:
        tags.append("高饱和")
    if abs(tint) > 0.07:
        tags.append("冷色" if tint > 0 else "暖色")
    if any(r["repeated"] for r in rows[1:]):
        tags.append("重复帧候选")
    if pulses:
        tags += ["闪切", *dict.fromkeys(f[2] for f in pulses)]
    if number > 1:
        tags.append("硬切候选")
    if median(r["contrast"] for r in rows) < 0.035:
        tags.append("低纹理")
    keyframes = [dict(time=r["t"], index=r["index"], role=label) for r, label in markers]
    return dict(
        start=first["t"],
        end=stop,
        title=f"镜头 {number:03} · {motion}",
        tags=tags,
        motion=motion,
        hashes=[r["h"] for r, _ in markers],
        keyframes=keyframes,
        beats=beats,
        count=len(rows),
        features=dict(
            luma=round(level, 4),
            saturation=round(sat, 4),
            contrast=round(median(r["contrast"] for r in rows), 4),
            cut_score=round(first["score"], 4),
        ),
        repeats=[r["index"] for r in rows[1:] if r["repeated"]],
        flashes=[dict(first=i, last=j, type=kind) for i, j, kind in pulses],
    )


def scan(source: Path, start=0.0, end=None) -> dict:
    """Decode displayed frames in [start, end), returning reviewable observations.

    Decoding from the beginning avoids inventing source frame numbers after a
    VFR seek. Source duration is reported when known, even on a partial scan.
    """
    import av

    start = float(start)
    if not math.isfinite(start) or start < 0:
        raise ValueError("起点应为非负有限秒数")
    if end is not None:
        end = float(end)
        if not math.isfinite(end) or end <= start:
            raise ValueError("终点需晚于起点且为有限秒数")
    path = Path(source).resolve(strict=True)
    rows = []
    origin = prev = anchor = None
    stop = None
    with av.open(str(path), options={"protocol_whitelist": "file"}) as container:
        if not container.streams.video:
            raise ValueError("文件中没有视频轨道")
        stream = container.streams.video[0]
        stream.codec_context.thread_count = 4
        stream.codec_context.thread_type = "AUTO"
        rate = float(stream.average_rate or stream.guessed_rate or 0)
        tick = float(stream.time_base)
        duration = float(stream.duration * stream.time_base) if stream.duration else None
        for n, frame in enumerate(container.decode(stream)):
            if frame.pts is None or frame.time_base is None:
                raise ValueError(f"第 {n} 帧缺少显示时间戳")
            pts = frame.pts * frame.time_base
            if origin is None:
                origin = pts
            t = float(pts - origin)
            if end is not None and t + _EPS >= end:
                stop = end
                break
            if t + _EPS < start:
                continue
            if rows and t <= rows[-1]["t"]:
                raise ValueError(f"第 {n} 帧显示时间未递增，需检查原片时间基准")
            if frame.is_corrupt:
                raise ValueError(f"第 {n} 帧解码异常")
            if not rows:
                width, height = frame.width, frame.height
                if (getattr(frame, "rotation", 0) or 0) % 180:
                    width, height = height, width
            row, prev = _signals(frame, prev)
            row.update(t=t, index=n)
            if anchor is None:
                anchor = (t, n, prev[1])
            elif t - anchor[0] >= 0.08 - _EPS:
                row.update(flow=_flow(anchor[2], prev[1]), anchor=anchor[1])
                anchor = (t, n, prev[1])
            rows.append(row)
            tail = float((frame.duration or 0) * frame.time_base)
        if not rows:
            raise ValueError("所选时段没有可以读取的显示帧")
        if stop is None:
            last = rows[-1]["t"]
            if tail > 0:
                duration = last + tail
            elif not duration or duration <= last:
                if len(rows) == 1 and not rate:
                    raise ValueError("缺少末帧持续时间")
                duration = last + (last - rows[-2]["t"] if len(rows) > 1 else 1 / rate)
            stop = min(duration, end) if end is not None else duration
    gaps = [b["t"] - a["t"] for a, b in zip(rows, rows[1:])]
    vfr = max(gaps) - min(gaps) > tick + _EPS if len(gaps) > 1 else None
    if not rate and gaps:
        rate = 1 / median(gaps)
    cuts, flashes = _boundaries(rows)
    # Assign flash spans to both neighbors of a structural cut, retaining
    # inclusive global frame IDs for the complete effect.
    pulses = [(rows[i]["index"], rows[j - 1]["index"], kind) for i, j, kind in flashes]
    shots = []
    for lo, hi in zip([0, *cuts], [*cuts, len(rows)]):
        t1 = rows[hi]["t"] if hi < len(rows) else stop
        overlap = [p for p in pulses if p[0] <= rows[hi - 1]["index"] and p[1] >= rows[lo]["index"]]
        shots.append(_shot(rows[lo:hi], t1, len(shots) + 1, overlap))
    return dict(
        duration=duration or stop,
        fps=rate,
        width=width,
        height=height,
        shots=shots,
        frame_count=len(rows),
        vfr=vfr,
        time_base=tick,
        start=rows[0]["t"],
        end=stop,
        hash_algorithm="dhash64-luma-v1",
        algorithm_sha=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    )
