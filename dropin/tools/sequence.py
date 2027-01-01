#!/usr/bin/env python3
"""Check timestamps, content and fallback for numbered PNG inputs. Run sequence.py SMEAR."""
from fractions import Fraction
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import zlib


def png(level, width=64):
    def chunk(name, data):
        return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))

    header = struct.pack(">IIBBBBB", width, 48, 8, 2, 0, 0, 0)
    rows = (b"\0" + bytes([level]) * (3 * width)) * 48
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) +
            chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def check(tool, root):
    levels = [20 + 12 * i for i in range(18)]
    for i, v in enumerate(levels, 1):
        (root / f"img{i:04d}.png").write_bytes(png(v))
    env = {k: v for k, v in os.environ.items() if not k.startswith("SMEAR_") and k != "FFREPORT"}
    (root / "empty").mkdir()
    env.update(PATH=str(root / "empty"), SMEAR_USE="ours", SMEAR_SAY="1")
    movie = root / "out.mp4"

    def run(*extra, start=0, rate="30", over="-y", succeeds=False):
        cmd = [tool, over, "-framerate", rate]
        if start:
            cmd += ["-start_number", str(start)]
        cmd += ["-i", "img%04d.png", "-c:v", "libx264", "-pix_fmt", "yuv420p", *extra, movie.name]
        p = subprocess.run(cmd, cwd=root, env=env, capture_output=True, timeout=20)
        assert p.returncode == (0 if succeeds else 127), (cmd, p.stderr)
        assert (b"done by smear" in p.stderr) == succeeds
        assert b"unexpectedly" not in p.stderr and not list(root.glob(".*smear*")), p.stderr

    for rate, start in [("30", 0), ("30000/1001", 7), ("24", 18)]:
        movie.unlink(missing_ok=True)
        run(start=start, rate=rate, succeeds=True)
        expected = levels[max(start - 1, 0):]
        data = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries",
            "stream=codec_name,pix_fmt,width,height,avg_frame_rate,time_base:frame=pts", "-of", "json", movie]))
        stream, = data["streams"]
        assert stream["codec_name"] == "h264" and stream["pix_fmt"] == "yuv420p"
        assert (stream["width"], stream["height"]) == (64, 48)
        assert Fraction(stream["avg_frame_rate"]) == Fraction(rate)
        assert [f["pts"] * Fraction(stream["time_base"]) for f in data["frames"]] == [
            i / Fraction(rate) for i in range(len(expected))]
        raw = subprocess.check_output(["ffmpeg", "-v", "error", "-xerror", "-i", movie,
                                       "-pix_fmt", "gray", "-f", "rawvideo", "-"])
        assert len(raw) == len(expected) * 64 * 48
        assert all(abs(a - b) <= 4 for a, b in zip(raw[::64 * 48], expected))

    for extra in [("-crf", "20"), ("-crf", "23", "-preset", "medium"), ("-crf", "30", "-movflags", "+faststart"), ("-crf", "14"), ("-preset", "slow")]:
        run(*extra, succeeds=True)
        data = movie.read_bytes()
        assert data.index(b"moov") < data.index(b"mdat")
    original = movie.read_bytes()
    run(over="-n")
    assert movie.read_bytes() == original
    movie.unlink()
    run(rate="0")
    run("-vf", "hflip")
    for extra in [("-crf", "x"), ("-crf", "60"), ("-preset", "nosuch"), ("-g", "10"), ("-b:v", "1M"), ("-movflags", "frag_keyframe")]:
        run(*extra)
    run(start=100)
    bad = root / "img0012.png"
    bad.unlink()
    run()
    bad.write_bytes(png(40, width=66))
    run()
    bad.write_bytes(png(40)[:-5])
    run()
    assert not movie.exists()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        check(Path(sys.argv[1]).resolve(), Path(directory))
    print("PNG sequence checks passed")
