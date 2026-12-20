"""Read mixed audio in zero-based [start, end) video windows. Requires PyAV and NumPy.

One CFR video (one packet per displayed frame) and one audio stream, exact PTS.
RMS is untapered. Bands use Hann-weighted one-sided power, averaged over channels.
Zero power is JSON null. These relative measurements do not identify stems.
"""
import argparse
from fractions import Fraction
import json
import math
from pathlib import Path
import sys

import av
import numpy as np


def require(ok, message):
    if not ok:
        raise ValueError(message)


def pcm(frame):
    raw = frame.to_ndarray()
    samples = raw.T if frame.format.is_planar else raw.reshape(frame.samples, -1)
    x = samples.astype(np.float64)
    if raw.dtype.kind in "iu":
        scale = 1 << (8 * raw.itemsize - 1)
        if raw.dtype.kind == "u":
            x -= scale
        x /= scale
    require(np.isfinite(x).all(), "Non-finite PCM")
    return x


def levels(x, rate):
    def db(power):
        return None if power == 0 else round(10 * math.log10(power), 3)

    n = len(x)
    taper = np.hanning(n)
    hz = np.fft.rfftfreq(n, 1 / rate)
    spectrum = np.abs(np.fft.rfft(x * taper[:, None], axis=0)) ** 2
    spectrum[1:(n + 1) // 2] *= 2  # Keep DC and an even-length Nyquist bin single.
    power = spectrum.mean(axis=1) / (n * np.sum(taper ** 2))

    def band(lo, hi):
        bins = (hz >= lo) & (hz < hi)
        require(bins.any(), f"Window too short for [{lo}, {hi}) Hz")
        return db(power[bins].sum())

    return {"rms_dbfs": db(np.mean(x ** 2)), "hz_20_120_dbfs": band(20, 120),
            "hz_2000_8000_dbfs": band(2000, 8000)}


def measure(media, fps, starts, length):
    require(len(media.streams.video) == len(media.streams.audio) == 1,
            "Expected exactly one video and one audio stream")
    video, audio = media.streams.video[0], media.streams.audio[0]
    require(fps > 0 and video.average_rate == fps, "Incorrect fps (use an exact fraction)")
    require(video.start_time is not None and video.time_base, "Missing video origin")
    require(starts and min(starts) >= 0 and length > 0, "Expected nonnegative starts and positive length")
    end = max(starts) + length
    require(end <= 10_000_000 and (not video.frames or end <= video.frames),
            "Window exceeds video length or 10M-frame scan limit")
    v0 = video.start_time * video.time_base
    if video.duration is not None:
        require(end / fps <= video.duration * video.time_base, "Window exceeds video duration")

    seen = bytearray(end)  # Presentation order can differ from packet order.
    pending = end
    a0 = None
    cursor = 0
    needed = 1
    for packet in media.demux(video, audio):
        if packet.stream.index == video.index:
            if packet.size:
                require(packet.pts is not None and packet.time_base, "Missing video PTS")
                pos = (packet.pts * packet.time_base - v0) * fps
                require(pos >= 0 and pos.denominator == 1, "Off-grid video PTS")
                if pos < end:
                    i = int(pos)
                    require(not seen[i] and not packet.is_corrupt, f"Duplicate or corrupt video packet at F{i}")
                    seen[i] = 1
                    pending -= 1
        elif cursor < needed:
            for frame in packet.decode():
                require(frame.pts is not None and frame.time_base and not frame.is_corrupt,
                        "Missing audio PTS or corrupt frame")
                pts = frame.pts * frame.time_base
                if a0 is None:
                    a0, rate, layout = pts, frame.sample_rate, frame.layout.name
                    channels = len(frame.layout.channels)
                    require(rate >= 16000 and channels, "Need audio covering 8 kHz")

                    def boundary(i):
                        # Round each absolute boundary once, including the stream offset.
                        return round((v0 - a0 + i / fps) * rate)

                    ranges = [(boundary(i), boundary(i + length)) for i in starts]
                    require(min(lo for lo, _ in ranges) >= 0, "Window precedes decoded audio")
                    require(all(hi - lo >= 3 for lo, hi in ranges), "Window too short")
                    require(sum(hi - lo for lo, hi in ranges) * channels <= 2_000_000,
                            "Over 2M requested channel samples. Split the request")
                    needed = max(hi for _, hi in ranges)
                    if audio.duration is not None and audio.start_time is not None:
                        origin = audio.start_time * audio.time_base
                        stop = origin + audio.duration * audio.time_base
                        require(min(starts) / fps + v0 >= origin and end / fps + v0 <= stop,
                                "Window outside declared audio interval")
                    buffers = [np.empty((hi - lo, channels)) for lo, hi in ranges]
                require(frame.sample_rate == rate and frame.layout.name == layout,
                        "Audio rate or layout changed")
                require((pts - a0) * rate == cursor, f"Audio PTS discontinuity at sample {cursor}")
                tail = cursor + frame.samples
                chunk = None
                for (lo, hi), out in zip(ranges, buffers):
                    left, right = max(cursor, lo), min(tail, hi)
                    if left < right:
                        if chunk is None:
                            chunk = pcm(frame)
                        out[left - lo:right - lo] = chunk[left - cursor:right - cursor]
                cursor = tail
                if cursor >= needed:
                    break
        if not pending and cursor >= needed:
            break

    require(not pending, "Incomplete video grid through requested windows")
    require(cursor >= needed, "Incomplete audio through requested windows")
    rows = [{"start_frame": i, "end_frame": i + length, "start_sample": lo,
             "end_sample": hi, **levels(x, rate)}
            for i, (lo, hi), x in zip(starts, ranges, buffers)]
    return {"fps": str(fps), "sample_rate": rate, "channels": channels,
            "video_origin_s": str(v0), "decoded_audio_origin_s": str(a0),
            "intervals": "[start,end)", "zero_power_dbfs": None, "windows": rows}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("file", type=Path)
    p.add_argument("--fps", type=Fraction, required=True, help="e.g. 120 or 30000/1001")
    p.add_argument("--starts", type=int, nargs="+", required=True)
    p.add_argument("--length", type=int, required=True, help="frames per window")
    args = p.parse_args()
    try:
        require(args.file.is_file(), "Expected a local media file")
        with av.open(str(args.file.resolve()), mode="r", options={"protocol_whitelist": "file"}) as media:
            result = measure(media, args.fps, args.starts, args.length)
        print(json.dumps(result, allow_nan=False, indent=2))
    except (ValueError, OSError, av.error.FFmpegError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
