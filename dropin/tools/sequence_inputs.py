#!/usr/bin/env python3
"""Compare numbered PNG/JPEG encodes to FFmpeg. Run sequence_inputs.py SMEAR."""
from fractions import Fraction
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def ff(*args, data=None):
    return subprocess.run(["ffmpeg", "-v", "error", "-xerror", "-y", *args], input=data,
                          stdout=subprocess.PIPE, check=True, timeout=30).stdout


def pictures(pattern, fmt, start, width=96, count=13):
    # Moving blocks with varying colour even under fully transparent pixels.
    raw = bytearray()
    for i in range(count):
        for y in range(64):
            for x in range(width):
                raw.extend(((x // 16 * 45 + i * 19) % 256, (y // 16 * 64 + i * 9) % 256,
                            (i * 31 + 40) % 256, 255 if i == 0 else (0, 60, 170, 255)[(x + y + i) % 4]))
    ff("-f", "rawvideo", "-s", f"{width}x64", "-pix_fmt", "rgba", "-i", "-",
       "-vf", "setsar=1", "-pix_fmt", fmt, "-threads", "1", "-start_number", str(start), pattern, data=raw)


def decoded(movie, rate, count, jpeg):
    probe = subprocess.check_output(["ffprobe", "-v", "error", "-of", "json",
        "-show_streams", "-show_format", "-show_entries", "frame=pts", movie], timeout=20)
    info = json.loads(probe)
    stream, = info["streams"]
    assert (stream["codec_name"], stream["codec_tag_string"]) == ("h264", "avc1")
    colour = None
    assert (stream["width"], stream["height"], stream["field_order"]) == (96, 64, "progressive")
    assert stream["disposition"]["default"] and not stream["disposition"]["attached_pic"]
    if jpeg:
        colour = (stream["pix_fmt"], stream["color_range"], stream["chroma_location"])
        assert stream["color_space"] == "bt470bg"
        assert colour[:2] in (("yuvj420p", "pc"), ("yuv420p", "tv")), colour
    else:
        assert stream["pix_fmt"] == "yuv420p"
    assert Fraction(stream["avg_frame_rate"]) == rate and stream["start_pts"] == 0
    assert int(stream["nb_frames"]) == count
    tick = Fraction(stream["time_base"])
    assert [f["pts"] * tick for f in info["frames"]] == [i / rate for i in range(count)]
    # FFmpeg may round the final edit to milliseconds. Smear must
    # preserve the exact duration of the numbered frames.
    error = abs(stream["duration_ts"] * tick - count / rate)
    assert error <= (Fraction(1, 1000) if movie == "reference.mp4" else 0), (movie, error)
    assert abs(Fraction(info["format"]["duration"]) - count / rate) <= Fraction(1, 1000)
    return colour, ff("-i", movie, "-fps_mode", "passthrough", "-f", "rawvideo", "-")


def check(tool):
    fake = Path("ffmpeg").resolve()
    fake.write_text('#!/bin/sh\n# --enable-libx264\nprintf "%s\\0" "$@" >> argv\nexit 73\n')
    fake.chmod(0o755)
    env = {k: v for k, v in os.environ.items() if not k.startswith("SMEAR_") and k != "FFREPORT"}
    env.update(SMEAR_SAY="1")
    refusal = dict(env, PATH=str(fake.parent), SMEAR_FFMPEG=str(fake))
    movie, argv = Path("result file.mp4"), Path("argv")
    png, rgb, jpg = "alpha %03d.png", "rgb%03d.png", "photo%03d.jpg"
    pictures(png, "rgba", 1)
    pictures(rgb, "rgb24", 1)
    pictures(jpg, "yuvj420p", 8)
    pictures("wide%d.JPEG", "yuvj422p", 1)
    pictures("full%d.jpeg", "yuvj444p", 0)

    def run(pattern, before=(), after=(), *, rate=None, count=13, fmt=None, use="ours"):
        args = ["-y", *before, "-i", pattern, "-c:v", "libx264", "-pix_fmt", "yuv420p", *after, str(movie)]
        prior = movie.read_bytes() if movie.exists() else None
        p = subprocess.run([tool, *args], capture_output=True, timeout=30, env=dict(refusal if rate is None else env, SMEAR_USE=use))
        assert not list(Path(".").glob(".*smear*")) and b"unexpectedly" not in p.stderr, p.stderr
        if rate is None:
            assert p.returncode == 73 and b"smear: ffmpeg does it" in p.stderr, (args, p.stderr)
            assert b"done by smear" not in p.stderr and argv.read_bytes().split(b"\0") == [*map(os.fsencode, args), b""]
            argv.unlink()
            assert (movie.read_bytes() if movie.exists() else None) == prior
            return
        jpeg = fmt.startswith("yuvj")
        kind, codec = ("JPEG", "mjpeg") if jpeg else ("PNG", "png")
        assert p.returncode == 0 and not argv.exists(), (args, p.stderr)
        assert f"smear: done by smear: {kind} sequence to h264".encode() in p.stderr, p.stderr
        assert f"Video: {codec}".encode() in p.stderr and f"{fmt}(pc".encode() in p.stderr, p.stderr
        if "-movflags" in args:
            data = movie.read_bytes()
            assert data.index(b"moov") < data.index(b"mdat")
        if rate == 25 and not jpeg:
            # Adding soundtrack support must not change the movie clock
            # for ordinary video-only PNG sequences.
            data = movie.read_bytes()
            mvhd = data.index(b"mvhd")
            clock = mvhd + (24 if data[mvhd + 4] == 1 else 16)
            assert int.from_bytes(data[clock:clock+4], "big") == 1000
        ff(*args[:-1], "reference.mp4")
        (a, ours), (b, ref) = [decoded(m, Fraction(rate), count, jpeg) for m in (movie, "reference.mp4")]
        assert a == b, (args, a, b)
        size = 96 * 64 * 3 // 2
        assert len(ours) == len(ref) == size * count
        for i in range(0, len(ours), size):
            error = sum(abs(a - b) for a, b in zip(ours[i:i+size], ref[i:i+size])) / size
            assert error < 5, (args, i // size, error)
        return ours

    opaque = run(rgb, ["-r", "25"], rate=25, fmt="rgb24")
    transparent = run(png, ["-framerate", "25"], ["-r", "25"], rate=25, fmt="rgba")
    assert transparent == opaque
    run(png, ["-r", "30000/1001", "-start_number", "4"], ["-r", "60000/2002"],
        rate="30000/1001", count=10, fmt="rgba")
    start = ["-start_number", "8"]
    run(jpg, ["-start_number", "4", "-framerate", "25"], ["-crf", "20", "-preset", "medium", "-movflags", "+faststart"],
        rate=25, fmt="yuvj420p", use="best")
    run(jpg, ["-start_number", "11", "-r", "24"], ["-r", "24.0"], rate=24, count=10, fmt="yuvj420p")
    run("wide%d.JPEG", after=["-r", "25"], rate=25, fmt="yuvj422p")
    run("full%d.jpeg", ["-framerate", "30", "-r", "30"], rate=30, fmt="yuvj444p")

    run(png, ["-framerate", "25", "-r", "30"])
    run(png, ["-r", "25"], ["-r", "24"])
    run(png, after=["-r", "30"])
    run(png, ["-r", "0"])
    run(png, ["-r", "24"], ["-r", "24/0"])
    run(png, ["-r", "25", "-r", "24"])
    run(png, ["-r", "25"], ["-r:v:1", "25"])
    run(png, ["-r", "25"], ["-vf", "hflip"])
    run(jpg)  # No file in the default start window.
    run(jpg, ["-start_number", "3"])  # First file just outside the five-number search.
    run(jpg, start, ["-preset", "slow"], use="best")
    run(jpg, start, ["-g", "12"])
    run(jpg, start, ["-movflags", "frag_keyframe"])
    run(jpg, start, ["-r", "30"])
    run("photo008.jpg", ["-r", "25"])
    run(png, ["-r", "25", "-i", "sound.wav"])

    # Fail late in the sequence. Neither the old movie nor an absent output may change.
    for pattern, before, number, wrong in [(png, [], 11, [rgb % 11, jpg % 11]),
                                           (jpg, start, 18, [png % 11, "full9.jpeg"])]:
        bad = Path(pattern % number)
        good = bad.read_bytes()
        bad.unlink()
        run(pattern, before)
        damaged = [good[:-1], good + good, b"not a picture", good[:len(good)//2] + good[-2:]]
        if pattern == jpg:
            # Put a comment before a non-square JFIF marker.
            marker = b"\xff\xe0\x00\x10JFIF\0\x01\x02\0\0\2\0\1\0\0"
            damaged.append(good[:2] + b"\xff\xfe\x00\x03!" + marker + good[2:])
        for data in damaged + [Path(x).read_bytes() for x in wrong]:
            bad.write_bytes(data)
            run(pattern, before)
        pictures(pattern, "rgba" if pattern == png else "yuvj420p", number, width=98, count=1)
        run(pattern, before)
        bad.write_bytes(good)
        movie.unlink(missing_ok=True)


if __name__ == "__main__":
    binary = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory() as root:
        os.chdir(root)
        check(binary)
    print("Sequence input checks passed")
