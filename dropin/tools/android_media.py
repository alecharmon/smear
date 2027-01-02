#!/usr/bin/env python3
"""Make small films laid out as Android writes them: android_media.py FOLDER

FFmpeg with libx264, libx265 and AAC encodes the streams. The headers are then written anew, because FFmpeg's own muxer never writes

* a box `meta` in `moov` without version and flags, with a list of names and one of values (QuickTime File Format, "Metadata atoms and types"),
* the place of recording as an atom of user data, `\\xa9xyz`,
* pictures and sound at uneven times, and sound that begins behind the pictures,
* a track header that turns the pictures,
* a sample entry with spaces in place of a name and without the boxes `fiel` and `pasp`,
* boxes in the user data that only a maker knows.

Every value is invented. The films show how such boxes are read; they do not stand for what a given device writes. Compare both programs with

    python3 dropin/tools/compare.py SMEAR FOLDER dropin/tools/lists/android.txt
"""
import random
import struct
import subprocess
import sys
from pathlib import Path

PLACE = "+10.0000-020.0000/"
WHEN = 3_000_000_000  # Seconds since 1904.
TURNS = {0: (1, 0, 0, 1), 90: (0, 1, -1, 0), 180: (-1, 0, 0, -1), 270: (0, -1, 1, 0)}


def box(name, *parts):
    data = b"".join(parts)
    return struct.pack(">I4s", len(data) + 8, name) + data


def full(name, flags, *parts):
    return box(name, struct.pack(">I", flags), *parts)


def atoms(d, at, end):
    while at + 8 <= end:
        n, name = struct.unpack_from(">I4s", d, at)
        yield name, at + 8, at + n
        at += n


def find(d, path, at=0, end=None):
    """The contents of every box under a path such as moov/trak."""
    head, _, rest = path.partition("/")
    for name, a, b in atoms(d, at, len(d) if end is None else end):
        if name == head.encode():
            yield from find(d, rest, a, b) if rest else [(a, b)]


def read(d, a, b):
    """Packets, key pictures and sample entry of a track in a plain file by FFmpeg."""
    def one(path):
        x, y = next(find(d, path, a, b))
        return d[x:y]
    table = {name: d[x:y] for x0, y0 in find(d, "mdia/minf/stbl", a, b) for name, x, y in atoms(d, x0, y0)}
    words = lambda name, at: struct.unpack_from(f">{(len(table[name]) - at) // 4}I", table[name], at)
    groups, packets = list(zip(*[iter(words(b"stsc", 8))] * 3)), []
    sizes = iter(words(b"stsz", 12))
    for chunk, at in enumerate(words(b"stco", 8), 1):
        for _ in range([many for first, many, _ in groups if first <= chunk][-1]):
            n = next(sizes)
            packets.append(d[at:at + n])
            at += n
    return dict(kind=one("mdia/hdlr")[8:12], scale=struct.unpack_from(">I", one("mdia/mdhd"), 12)[0], packets=packets,
                keys=words(b"stss", 8) if b"stss" in table else None, entry=table[b"stsd"][8:])


def encode(folder, size, rate, codec):
    path = folder / "encoded.mp4"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s={size[0]}x{size[1]}:r={rate}:d=4", "-f", "lavfi", "-i", "sine=f=330:b=3:r=48000:d=4",
                    "-ac", "2", "-pix_fmt", "yuv420p", *codec.split(), "-c:a", "aac", "-b:a", "96k", "-bitexact", str(path)], check=True, timeout=120)
    d = path.read_bytes()
    path.unlink()
    return [read(d, a, b) for a, b in find(d, "moov/trak")]


def matrix(turn):
    a, b, c, d = (v * 65536 for v in TURNS[turn])
    return struct.pack(">9i", a, b, 0, c, d, 0, 0, 0, 1 << 30)


def notes(values):
    """A box `meta` whose values have names in a list: (name, type of the value, its bytes)."""
    items = [box(struct.pack(">I", i), box(b"data", struct.pack(">II", kind, 0), value)) for i, (_, kind, value) in enumerate(values, 1)]
    return box(b"meta", full(b"hdlr", 0, bytes(4), b"mdta", bytes(13)),
               full(b"keys", 0, struct.pack(">I", len(values)), *(box(b"mdta", name.encode()) for name, _, _ in values)), box(b"ilst", *items))


def place(text=PLACE):
    """A length, English as the language, and the text."""
    return box(b"udta", box(b"\xa9xyz", struct.pack(">HH", len(text), 0x15C7), text.encode()))


def usual(rate=30.0):
    return notes([("com.android.version", 1, b"10"), ("com.android.capture.fps", 23, struct.pack(">f", rate))])


def uneven(n, step, most, seed=1):
    """The distances between `n` pictures, each taken up to `most` units early or late; the errors do not add up."""
    r = random.Random(seed)
    at = [0] + [round(k * step) + r.randint(-most, most) for k in range(1, n + 1)]
    return [y - x for x, y in zip(at, at[1:])]


def bare(track):
    """The track with a sample entry as Android's own writer makes it, MPEG4Writer.cpp: 31 spaces behind an empty name, and only the settings behind it."""
    e = track["entry"]
    kept = b"".join(e[a - 8:b] for name, a, b in atoms(e, 86, len(e)) if name == b"hvcC")
    return dict(track, entry=box(e[4:8], e[8:50], b"\0" + b" " * 31, e[82:86], kept))


def runs(values):
    out = []
    for v in values:
        if out and out[-1][1] == v:
            out[-1][0] += 1
        else:
            out.append([1, v])
    return struct.pack(">I", len(out)) + b"".join(struct.pack(">II", *x) for x in out)


def write(path, streams, size, turn, steps, sound=None, pause=0, scale=1000, language=0x15C7, tail=b""):
    """`steps` and `sound` are the lengths of the packets, `pause` is how much later the sound begins, in units of `scale`, and `tail` are the boxes behind the movie header."""
    front = box(b"ftyp", b"mp42", bytes(4), b"isommp42")
    tracks = [dict(t, long=long) for t, long in zip(streams, (steps, sound or [1024] * len(streams[1]["packets"])))]
    # In the file the packets of both tracks stand in the order of their times.
    order = sorted((sum(t["long"][:k]) / t["scale"], i, k) for i, t in enumerate(tracks) for k in range(len(t["packets"])))
    at, places = len(front) + 8, [[], []]
    for _, i, k in order:
        places[i].append(at)
        at += len(tracks[i]["packets"][k])
    media = b"".join(tracks[i]["packets"][k] for _, i, k in order)
    boxes, longest = [], 0
    for i, t in enumerate(tracks):
        video, n, total = t["kind"] == b"vide", len(t["packets"]), sum(t["long"])
        shown = total * scale // t["scale"]
        edits = [(pause, -1), (shown, 0)] if pause and not video else []
        longest = max(longest, sum(x for x, _ in edits) or shown)
        table = [full(b"stsd", 0, struct.pack(">I", 1), t["entry"]), full(b"stts", 0, runs(t["long"]))]
        if t["keys"]:
            table.append(full(b"stss", 0, struct.pack(f">{len(t['keys']) + 1}I", len(t["keys"]), *t["keys"])))
        table += [full(b"stsc", 0, struct.pack(">IIII", 1, 1, 1, 1)), full(b"stsz", 0, struct.pack(f">{n + 2}I", 0, n, *map(len, t["packets"]))),
                  full(b"stco", 0, struct.pack(f">{n + 1}I", n, *places[i]))]
        header = struct.pack(">IIIII8xHHHH", WHEN, WHEN, i + 1, 0, sum(x for x, _ in edits) or shown, 0, 0, 0 if video else 256, 0)
        w, h = size if video else (0, 0)
        boxes.append(box(b"trak", full(b"tkhd", 7, header, matrix(turn if video else 0), struct.pack(">II", w << 16, h << 16)),
                         box(b"edts", full(b"elst", 0, struct.pack(">I", len(edits)), *(struct.pack(">IiI", *e, 65536) for e in edits))) if edits else b"",
                         box(b"mdia", full(b"mdhd", 0, struct.pack(">IIIIHH", WHEN, WHEN, t["scale"], total, language, 0)),
                             full(b"hdlr", 0, bytes(4), t["kind"], bytes(12), b"VideoHandle\0" if video else b"SoundHandle\0"),
                             box(b"minf", full(b"vmhd", 1, bytes(8)) if video else full(b"smhd", 0, bytes(4)),
                                 box(b"dinf", full(b"dref", 0, struct.pack(">I", 1), full(b"url ", 1))), box(b"stbl", *table)))))
    head = full(b"mvhd", 0, struct.pack(">IIIIIH10x", WHEN, WHEN, scale, longest, 65536, 256), matrix(0), bytes(24), struct.pack(">I", 3))
    path.write_bytes(front + box(b"mdat", media) + box(b"moov", head, tail, *boxes))


def main(folder):
    folder.mkdir(parents=True, exist_ok=True)
    size = (320, 180)
    h264 = encode(folder, size, 30, "-c:v libx264 -preset veryfast -bf 0 -g 30")
    hevc = encode(folder, size, 30, "-c:v libx265 -preset veryfast -tag:v hvc1 -x265-params log-level=error:bframes=0:keyint=30:open-gop=0")
    fast = encode(folder, size, 60, "-c:v libx264 -preset veryfast -bf 0 -g 60")
    for t in (h264, hevc, fast):
        t[0]["scale"] = 90000
    n, m = len(h264[0]["packets"]), len(h264[1]["packets"])
    write(folder / "steady.mp4", h264, size, 0, [3000] * n, tail=place())
    write(folder / "turned.mp4", hevc, size, 90, uneven(n, 3000, 12), tail=place() + usual())
    write(folder / "fast.mp4", fast, size, 270, uneven(2 * n, 1500, 7), tail=usual(60.0) + place(), language=0x55C4)
    # Sound that begins 40 ms late, with packets that are told shorter now and then.
    write(folder / "late.mp4", hevc, size, 180, uneven(n, 3000, 20), sound=[1020 if k % 25 == 7 else 1024 for k in range(m)], pause=80, scale=2000, tail=usual())
    # A clock that runs a little slow, and a box with an invented name.
    write(folder / "slow_clock.mp4", [bare(hevc[0]), hevc[1]], size, 270, uneven(n, 3000.5, 16), pause=90, scale=3000,
          tail=box(b"udta", box(b"\xa9xyz", struct.pack(">HH", len(PLACE), 0x15C7), PLACE.encode()), box(b"zzzA", b"invented")) + usual())
    write(folder / "untagged.mp4", h264, size, 90, uneven(n, 3000, 9))
    # Names of another maker and a value of a rare type are left to FFmpeg.
    write(folder / "other_maker.mp4", h264, size, 0, [3000] * n, tail=notes([("com.example.model", 1, b"none")]))
    write(folder / "rare_value.mp4", h264, size, 0, [3000] * n, tail=notes([("com.android.version", 13, b"\xff\xd8")]))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(Path(sys.argv[1]))
