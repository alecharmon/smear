#!/usr/bin/env python3
"""Compare chains with colour filters with FFmpeg, sample for sample.

colour_chains.py SMEAR [SEED] [COUNT]    chains made by chance, on films that are made here
colour_chains.py --sums                  FFmpeg's sums for tones_tests.blood

Needs NumPy and ffmpeg with libx264; FFMPEG names another one than that in PATH. Each chain becomes plain samples or a PNG
file. Commands that smear hands over are counted by themselves, with the reasons: with an ffmpeg other than
6 these are all chains with colorbalance, curves or lut3d. At the end a few films are encoded, and
their stream headers must say the same as FFmpeg's.
"""
import collections
import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile
import zlib
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "libs/colour/bench"))
import check
import numpy as np

FFMPEG = shutil.which(check.FFMPEG) or sys.exit("there is no ffmpeg")
W, H = 640, 360
MOVES = ["hflip", "vflip", "transpose=1", "transpose=2", "crop=320:240", "crop=400:200:20:40", "pad=800:600:-1:-1", "pad=700:500:20:30:white",
         "setsar=1", "null", "format=yuv420p", "fps=5", "fps=50", "fps=30"]
LOOK = "eq=saturation=1.2:contrast=1.05,colorbalance=rs=.05:bs=-.05,unsharp=5:5:0.5,vignette=PI/5"


def ffmpeg(*args, **more):
    return subprocess.run([FFMPEG, "-v", "error", "-y", *args], capture_output=True, encoding="utf-8", errors="replace", **more)


def smear(binary, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SMEAR_")}
    return subprocess.run([binary, "-v", "error", "-y", *args], capture_output=True, encoding="utf-8", errors="replace", env=dict(env, SMEAR_USE="ours", SMEAR_SAY="1", SMEAR_FFMPEG=FFMPEG))


def films(root):
    """Two seconds with moving shapes and noise under two matrices, and one of them turned as phones do it."""
    for space in ("bt709", "smpte170m"):
        r = ffmpeg("-f", "lavfi", "-i", f"testsrc2=s={W}x{H}:r=25:d=2,noise=alls=40:allf=t", "-vf", f"setparams=colorspace={space}:color_primaries={space}:color_trc={space}:range=tv",
                   "-pix_fmt", "yuv420p", "-c:v", "libx264", "-crf", "12", "-g", "12", str(root / f"{space}.mp4"))
        assert r.returncode == 0, r.stderr
    r = ffmpeg("-display_rotation", "90", "-i", str(root / "bt709.mp4"), "-c", "copy", str(root / "turned.mp4"))
    assert r.returncode == 0, r.stderr


def chain_of(c):
    parts, rate = [], False
    for _ in range(c.randint(1, 5)):
        if c.random() < 0.65:
            make = c.choice((check.levels, check.balance, check.sharpen, check.curves, check.veil, check.cube))
            one = make(c, W, H)[1] if make is not check.veil or c.random() < 0.3 else c.choice(("vignette", "vignette=PI/5", "vignette=angle=0.7:dither=0"))
        else:
            one = c.choice(MOVES)
        if one.startswith("fps"):
            if rate:
                continue
            rate = True
        parts.append(one)
    return ",".join(parts)


def compare(binary, root, seed):
    c = random.Random(seed)
    chain, film = chain_of(c), root / c.choice(("bt709.mp4", "smpte170m.mp4"))
    part = c.choice(([], [], ["-ss", "0.52"], ["-t", "0.9"], ["-ss", "0.52", "-to", "1.3"]))
    kind = c.choice(("yuv420p", "rgb24", "png"))
    if kind == "png" and c.random() < 0.4:
        film = root / "turned.mp4"
    args = [*part, "-i", str(film), "-vf", chain, *(["-frames:v", "1"] if kind == "png" else ["-frames:v", "12", "-pix_fmt", kind, "-f", "rawvideo"])]
    got = []
    for who in range(2):
        out = root / (f"{seed}.{who}" + (".png" if kind == "png" else ".raw"))
        r = ffmpeg(*args, str(out)) if who else smear(binary, *args, str(out))
        if not who and "done by smear" not in r.stderr:
            out.unlink(missing_ok=True)
            return "handed over", r.stderr.split("): ", 1)[-1].split("\n")[0]
        assert r.returncode == 0 and out.exists(), (args, check.hidden(r.stderr)[-800:])
        if kind == "png":
            plain = out.with_suffix(".rgb")
            ffmpeg("-i", str(out), "-pix_fmt", "rgb24", "-f", "rawvideo", str(plain))
            out.unlink()
            out = plain
        got.append(np.fromfile(out, np.uint8).astype(int))
        out.unlink()
    if got[0].size != got[1].size:
        return "different", f"{got[0].size} and {got[1].size} samples: {args}"
    away = np.abs(got[0] - got[1])
    return ("different", f"{np.count_nonzero(away)} samples by {away.max()} at most: {args}") if away.any() else ("alike", "")


def headers(path):
    probe = os.path.join(os.path.dirname(FFMPEG), "ffprobe")
    keys = "codec_name,pix_fmt,width,height,sample_aspect_ratio,color_range,color_space,color_transfer,color_primaries,nb_frames,r_frame_rate"
    return json.loads(subprocess.run([probe, "-v", "error", "-show_entries", f"stream={keys}", "-of", "json", str(path)], capture_output=True, encoding="utf-8", errors="replace", check=True).stdout)["streams"]


def encodes(binary, root):
    wrong = 0
    for film, chain, more in (("bt709.mp4", LOOK, ["-pix_fmt", "yuv420p"]), ("bt709.mp4", "eq=contrast=1.1", []), ("smpte170m.mp4", "scale=480:-2,fps=30," + LOOK + ",format=yuv420p", []),
                              ("smpte170m.mp4", "scale=480:-2,curves=lighter", ["-pix_fmt", "yuv420p"]), ("turned.mp4", "fps=30," + LOOK, ["-pix_fmt", "yuv420p"])):
        both = []
        for who in range(2):
            out = root / f"film{who}.mp4"
            args = ["-i", str(root / film), "-vf", chain, *more, "-c:v", "libx264", "-crf", "20", str(out)]
            r = ffmpeg(*args) if who else smear(binary, *args)
            assert r.returncode == 0, r.stderr
            if not who and "done by smear" not in r.stderr:
                print("film handed over:", r.stderr.split("): ", 1)[-1].split("\n")[0])
                break
            both.append(headers(out))
        if both and both[0] != both[1]:
            wrong += 1
            print("other headers:", chain, *both, sep="\n  ")
    return wrong


def sums():
    w, h = 48, 36
    for end, chain in (("halved", LOOK), ("halved", "hflip,colorbalance=rs=.05,eq=contrast=1.1,curves=vintage,crop=32:24:8:6,vignette"), ("rgb", "transpose=1,curves=cross_process,pad=48:60:6:4:white,unsharp")):
        i = np.arange(2 * check.size(w, h, "halved"), dtype=np.uint64)
        d = ((i * i * 7 + i // 48 * 13 + i * 31) >> 3).astype(np.uint8)
        out = subprocess.run([FFMPEG, "-v", "error", "-f", "rawvideo", "-pix_fmt", "yuv420p", "-s", f"{w}x{h}", "-i", "-", "-vf", "setparams=range=tv:colorspace=bt709," + chain,
                              "-pix_fmt", check.NAMES[end], "-f", "rawvideo", "-"], input=d.tobytes(), capture_output=True, check=True).stdout
        print(f"{zlib.crc32(out):08X}  {end}  {chain}")


def main():
    if sys.argv[1:] == ["--sums"]:
        sums()
        return 0
    binary = os.path.abspath(sys.argv[1])
    first, count = int(sys.argv[2]) if len(sys.argv) > 2 else 1, int(sys.argv[3]) if len(sys.argv) > 3 else 150
    for n in (2, 17, 33, 48):
        for wild in (0, 1):
            check.write_cube(f"{check.TMP}/{n}{wild}.cube", n, n, wild)
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        films(root)
        with ThreadPoolExecutor(os.cpu_count()) as crew:
            done = list(crew.map(lambda s: compare(binary, root, s), range(first, first + count)))
        wrong = encodes(binary, root)
    total = collections.Counter(kind for kind, _ in done)
    for kind, what in done:
        if kind == "different":
            print("FAIL", what)
    print(", ".join(f"{n} {kind}" for kind, n in total.items()))
    for what, n in collections.Counter(w for k, w in done if k == "handed over").most_common():
        print("  handed over:", n, what)
    return 1 if wrong or total["different"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
