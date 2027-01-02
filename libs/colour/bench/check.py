"""Compares the colour filters with FFmpeg, sample for sample, on pictures made by chance.

check.py TOOL [SEED] [COUNT]    TOOL is colour.raw.main as a program (docs/colour.md)
check.py --sums                 prints the sums of FFmpeg's results that colour_tests.blood holds

FFMPEG names another ffmpeg than the one in PATH. Settings that the tool refuses are counted by themselves."""
import os, random, re, subprocess, sys, tempfile, zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

FFMPEG = os.environ.get("FFMPEG", "ffmpeg")
NAMES = {"halved": "yuv420p", "full": "yuv444p", "rgb": "rgb24"}
TMP = tempfile.mkdtemp()


def spelled(path):
    """A folder in the ways that programs print it: with either slash, one or more of them, and with backslashes in front of the colon. Letters outside of
    ASCII can be escaped or lost."""
    drive, rest = re.fullmatch(r"(?:([A-Za-z]):)?(.*)", str(path), re.S).groups()
    other = r"(?:[^\x00-\x7f]|\\+[xuU][0-9a-f]+|\?)+"
    parts = [re.sub(r"[^\x00-\x7f]+", lambda _: other, re.escape(x)) for x in re.split(r"[\\/]+", rest) if x]
    return (rf"(?<!\w){drive}\\*:" if drive else "") + "".join(r"[\\/]+" + x for x in parts) + r"(?![\w-])" if parts else "(?!)"


# What these scripts print can end up in an issue. So the folder for passing files, this checkout and the home folder get short names in it.
HIDDEN = [(re.compile("|".join(spelled(f(x)) for f in (str, os.path.realpath)), re.I), name) for x, name in (
    (tempfile.gettempdir(), "TMP"), (Path(__file__).resolve().parents[3], "SMEAR"), (os.path.expanduser("~"), "HOME"))]


def hidden(text):
    for found, name in HIDDEN:
        text = found.sub(name, text)
    return text


class Hiding:
    """An output that hides folders. Letters that it cannot hold are printed escaped."""
    def __init__(self, to):
        to.reconfigure(errors="backslashreplace")
        self.to = to

    def write(self, text):
        return self.to.write(hidden(text))

    def __getattr__(self, name):
        return getattr(self.to, name)


# For the scripts that import this one too.
sys.stdout, sys.stderr = Hiding(sys.stdout), Hiding(sys.stderr)

import numpy as np  # after that, because the message for a missing one names this file


def size(w, h, form):
    return w * h * 3 // 2 if form == "halved" else w * h * 3


def packed(d, w, h, form):
    """FFmpeg has the three bytes of a pixel side by side; the tool has three planes."""
    return d.reshape(-1, 3, w * h).transpose(0, 2, 1).reshape(-1) if form == "rgb" else d


def planar(d, w, h, form):
    return d.reshape(-1, w * h, 3).transpose(0, 2, 1).reshape(-1) if form == "rgb" else d


def theirs(d, w, h, a, b, space, span, chain):
    told = "" if a == "rgb" else f"setparams=range={span}:colorspace={space},"
    p = subprocess.run([FFMPEG, "-v", "error", "-f", "rawvideo", "-pix_fmt", NAMES[a], "-s", f"{w}x{h}", "-i", "-", "-vf", told + chain,
                        "-pix_fmt", NAMES[b], "-f", "rawvideo", "-"], input=packed(d, w, h, a).tobytes(), capture_output=True)
    if p.returncode:
        raise SystemExit(hidden(p.stderr.decode("utf-8", "replace"))[-500:])
    return planar(np.frombuffer(p.stdout, np.uint8), w, h, b)


def ours(tool, name, d, w, h, a, b, space, span, filters):
    """The result, or why there is none."""
    i, o = f"{TMP}/{name}.in", f"{TMP}/{name}.out"
    d.tofile(i)
    p = subprocess.run([tool, i, o, str(w), str(h), a, b, space, span, "1", *filters], capture_output=True, encoding="utf-8", errors="replace")
    out = p.stderr.strip() if p.returncode else np.fromfile(o, np.uint8)
    for x in (i, o):
        if os.path.exists(x):
            os.remove(x)
    return out


def write_cube(path, n, seed, wild):
    """A table of `n` steps, blue slowest as the format wants it: near to no change, or without any order."""
    r = np.random.default_rng(seed)
    g = np.linspace(0, 1, n)
    b, gr, rd = np.meshgrid(g, g, g, indexing="ij")
    t = np.stack([rd, gr, b], -1)
    t = r.random(t.shape) * 1.2 - 0.1 if wild else np.clip(t ** np.array([0.9, 1, 1.15]) * 0.95 + 0.02, 0, 1)
    with open(path, "w") as f:
        f.write(f'TITLE "made by chance"\nLUT_3D_SIZE {n}\n')
        for x in t.reshape(-1, 3):
            f.write("%.6f %.6f %.6f\n" % tuple(x))


def quoted(path):
    """A file as an option of a filter. The colon behind a drive needs a backslash, and the quotes keep it for the second reading."""
    return "'" + str(path).replace("\\", "/").replace(":", "\\:") + "'"


# Each gives the words for the tool, the filter for FFmpeg, and what it works on.

def levels(c, w, h):
    def one(low, high, usual):
        return c.choice((usual, round(c.uniform(low, high), 2)))
    v = [one(0.3, 2.5, 1), one(-0.4, 0.4, 0), one(0, 3, 1)] + [one(0.4, 3, 1) for _ in range(4)] + [one(0, 1, 1)]
    names = "contrast brightness saturation gamma gamma_r gamma_g gamma_b gamma_weight".split()
    return "levels=" + ",".join(map(str, v)), "eq=" + ":".join(f"{n}={x}" for n, x in zip(names, v)), "light"


def balance(c, w, h):
    v = [c.choice((0, round(c.uniform(-1, 1), 2))) for _ in range(9)]
    return "balance=" + ",".join(map(str, v)), "colorbalance=" + ":".join(f"{n}={x}" for n, x in zip("rs gs bs rm gm bm rh gh bh".split(), v)), "points"


def sharpen(c, w, h):
    v = [c.choice((3, 5, 7, 9)), c.choice((3, 5, 7, 9)), round(c.uniform(-1.5, 4), 2), c.choice((3, 5, 13)), c.choice((3, 5, 11)), c.choice((0, round(c.uniform(-1.5, 3), 2)))]
    return "sharpen=" + ",".join(map(str, v)), "unsharp=" + ":".join(map(str, v)), "light"


def veil(c, w, h):
    angle = round(c.uniform(0.1, 1.5), 3)
    x, y = c.choice(((w / 2, h / 2), (round(c.uniform(0, w), 1), round(c.uniform(0, h), 1))))
    back, grain = c.choice((0, 0, 1)), c.choice((1, 1, 0))
    if back:
        angle = min(angle, 1)
    return f"veil={angle},{x},{y},{back},{grain}", f"vignette=a={angle}:x0={x}:y0={y}:mode={'backward' if back else 'forward'}:dither={grain}", "any"


def curves(c, w, h):
    def one():
        xs = sorted(c.sample(range(0, 1001, 10), c.choice((0, 1, 2, 3, 5))))
        return " ".join(f"{x / 1000}/{c.randint(0, 1000) / 1000}" for x in xs)
    p = [one() for _ in range(4)]
    return "curves=" + ";".join(p), "curves=" + (":".join(f"{n}='{t}'" for n, t in zip("rgbm", p) if t) or "r=0/0 1/1"), "points"


def cube(c, w, h):
    n, wild, how = c.choice((2, 17, 33, 48)), c.choice((0, 1)), c.choice(("cube", "cube", "trilinear", "nearest"))
    path = f"{TMP}/{n}{wild}.cube"
    return f"{how}={path}", f"lut3d={quoted(path)}" + ("" if how == "cube" else f":interp={how}"), "points"


def picture(r, n, kind):
    return r.integers(0, 256, n, np.uint8) if kind else r.integers(0, 2, n, np.uint8) * 255


def job(seed):
    """One filter or several, from one form to another. A filter for light between two for points would work on full colours, which the tool does not choose by itself."""
    c, r = random.Random(seed), np.random.default_rng(seed)
    w, h = c.choice((640, 642, 130, 1280)), c.choice((360, 48, 62))
    space, span = c.choice(("bt709", "smpte170m", "bt2020nc", "unknown")), "tv"
    filters, chain, points, over = [], [], False, False
    for _ in range(c.randint(1, 5)):
        a, b, kind = c.choice((levels, balance, sharpen, veil, curves, cube))(c, w, h)
        if kind == "points" and over:
            continue
        over = over or (kind == "light" and points)
        points = points or kind == "points"
        filters.append(a)
        chain.append(b)
    d = picture(r, 3 * size(w, h, "halved"), c.random() < 0.8)
    return (d, w, h, "halved", "halved", space, span), filters, ",".join(chain)


SMALL = """TITLE "two steps"
LUT_3D_SIZE 2
0.05 0 0.1
0.9 0.1 0
0 1 0.2
1 0.8 0
0.1 0 0.7
0.8 0 1
0 0.9 1
1 1 0.95
"""


def sums():
    """Two small pictures without chance, so that the tests can make the same."""
    w, h = 48, 36
    with open(f"{TMP}/small.cube", "w") as f:
        f.write(SMALL)
    for a, b, chain in (
            ("halved", "rgb", "null"), ("full", "rgb", "null"), ("rgb", "full", "null"), ("rgb", "halved", "null"),
            ("halved", "halved", "eq=contrast=1.1:brightness=0.05:saturation=1.3"), ("halved", "halved", "eq=gamma=1.4:gamma_r=0.8"),
            ("halved", "halved", "unsharp=5:5:0.5"), ("halved", "halved", "unsharp=7:3:-0.8:5:5:1.2"), ("halved", "halved", "unsharp=13:9:1.5"),
            ("halved", "halved", "vignette=PI/5"), ("full", "full", "vignette=a=0.9:dither=0"), ("rgb", "rgb", "vignette=PI/5"),
            ("rgb", "rgb", "colorbalance=rs=0.05:bs=-0.05"), ("rgb", "rgb", "colorbalance=rm=0.3:gh=-0.2:bs=0.4"),
            ("rgb", "rgb", "curves=r='0/0.1 0.4/0.5 1/0.9':m='0/0 0.5/0.6 1/1'"), ("rgb", "rgb", "curves=m='0.3/0.2'"),
            ("rgb", "rgb", f"lut3d={quoted(TMP)}/small.cube"), ("rgb", "rgb", f"lut3d={quoted(TMP)}/small.cube:interp=trilinear"), ("rgb", "rgb", f"lut3d={quoted(TMP)}/small.cube:interp=nearest"),
            ("halved", "halved", "eq=saturation=1.2:contrast=1.05,colorbalance=rs=.05:bs=-.05,unsharp=5:5:0.5,vignette=PI/5")):
        i = np.arange(2 * size(w, h, a), dtype=np.uint64)
        d = ((i * i * 7 + i // 48 * 13 + i * 31) >> 3).astype(np.uint8)
        print(f"{zlib.crc32(theirs(d, w, h, a, b, 'bt709', 'tv', chain).tobytes()):08X}  {a} {b}  {chain.replace(TMP + '/', '')}")


if __name__ == "__main__":
    if sys.argv[1:] == ["--sums"]:
        sums()
        raise SystemExit
    tool, first, count = os.path.abspath(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 1, int(sys.argv[3]) if len(sys.argv) > 3 else 200
    for n in (2, 17, 33, 48):
        for wild in (0, 1):
            write_cube(f"{TMP}/{n}{wild}.cube", n, n, wild)

    def one(seed):
        about, filters, chain = job(seed)
        out = ours(tool, seed, *about, filters)
        if isinstance(out, str):
            return None, chain, out
        away = np.abs(out.astype(int) - theirs(*about, chain))
        return (int(np.count_nonzero(away)), int(away.max())), chain, ""
    with ThreadPoolExecutor(os.cpu_count()) as crew:
        done = list(crew.map(one, range(first, first + count)))
    for r, chain, _ in done:
        if r and r[0]:
            print("FAIL", r[0], "samples differ, by", r[1], "at most:", chain)
    refused = sum(r is None for r, _, _ in done)
    wrong = sum(bool(r and r[0]) for r, _, _ in done)
    print(f"{len(done) - refused - wrong} alike, {wrong} different, {refused} refused")
    for why in sorted({x for r, _, x in done if r is None}):
        print("  refused:", why)
    raise SystemExit(wrong > 0)
