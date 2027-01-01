#!/usr/bin/env python3
"""Check rotated MP4 stills against FFmpeg 6+ with libx264 and libx265. Run rotation.py SMEAR."""
import json
import math
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile


def check(tool, root):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SMEAR_") and k != "FFREPORT"}
    fake = root / "ffmpeg"
    trap = b'#!/bin/sh\nprintf "%s\\0" "$@" >>args\nexit 73\n'
    record = root / "args"
    native = dict(env, PATH=str(root), SMEAR_FFMPEG=str(fake), SMEAR_SAY="1")

    def run(*args):
        return subprocess.check_output(args, cwd=root, env=env, timeout=30)

    def smear(*args, fallback=False):
        output = root / args[-1]
        original = output.read_bytes() if fallback and output.exists() else None
        p = subprocess.run([tool, *args], cwd=root, env=native, capture_output=True, timeout=30)
        assert p.returncode == (73 if fallback else 0), (args, p.stderr)
        assert (b"done by smear" in p.stderr) != fallback, p.stderr
        assert (b"ffmpeg does it" in p.stderr) == fallback, p.stderr
        assert b"unexpectedly" not in p.stderr and not list(root.glob(".*smear*")), p.stderr
        if fallback:
            assert record.read_bytes() == b"".join(os.fsencode(x) + b"\0" for x in args)
            record.unlink()
            assert not p.stdout
            assert (output.read_bytes() if output.exists() else None) == original
        else:
            assert not record.exists()
        return p.stderr

    def pixels(name, size):
        info = run("ffprobe", "-v", "error", "-of", "json", "-show_streams", name)
        stream, = json.loads(info)["streams"]
        assert (stream["width"], stream["height"]) == size, (name, stream)
        assert stream["codec_type"] == "video" and "rotate" not in stream.get("tags", {})
        assert not any("rotation" in item for item in stream.get("side_data_list", []))
        raw = run("ffmpeg", "-v", "error", "-xerror", "-i", name, "-pix_fmt", "rgb24", "-f", "rawvideo", "-")
        assert len(raw) == 3 * size[0] * size[1]
        return raw, (stream["codec_name"], stream["pix_fmt"], stream.get("sample_aspect_ratio"))

    def compare(source, size, *extra, ext="png", minimum=None, seek="1", info=False):
        args = ["-nostdin", "-v", "info" if info else "error", "-ss", seek, "-i", source,
                "-frames:v", "1", *extra]
        ours, ref = "out." + ext, "ref." + ext
        trace = smear(*args, ours)
        if info:
            before, after = trace.split(b"Output #0")
            assert b"displaymatrix: rotation of 90.00" in before and b"640x360" in before
            assert b"Duration: 00:00:02.00" in before
            assert b"360x640" in after and b"displaymatrix" not in after
        run("ffmpeg", "-nostdin", "-v", "error", *args[3:], ref)
        a, meta = pixels(ours, size)
        b, expected = pixels(ref, size)
        assert meta == expected, (args, meta, expected)
        if minimum is None:
            assert a == b, args
        else:
            mse = sum((x - y) ** 2 for x, y in zip(a, b)) / len(a)
            db = 10 * math.log10(255 ** 2 / mse) if mse else math.inf
            assert db >= minimum, (args, db)
        (root / ours).unlink()
        (root / ref).unlink()
        return a, meta

    def rotate(angle, source="a.mp4", dest=None):
        run("ffmpeg", "-v", "error", "-display_rotation:v", str(angle), "-i", source,
            "-map", "0", "-c", "copy", dest or f"r{angle}.mp4")

    # Let Smear recognise the reference release without letting it run the reference.
    version = run("ffmpeg", "-version").split()[2]
    fake.write_bytes(trap + b"# FFmpeg version " + version + b"\0\n")
    fake.chmod(0o755)

    run("ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=2",
        "-pix_fmt", "yuv420p", "-c:v", "libx264", "a.mp4")
    compare("a.mp4", (640, 360))
    for angle in (90, 180, 270):
        rotate(angle)
        compare(f"r{angle}.mp4", (640, 360) if angle == 180 else (360, 640), info=angle == 90)
    compare("r90.mp4", (180, 320), "-vf", "scale=iw/2:ih/2", minimum=35)
    compare("r90.mp4", (200, 160), "-vf", "scale=200:160", minimum=40)
    compare("r90.mp4", (201, 157), "-vf", "scale=201:157", minimum=40)
    compare("r270.mp4", (391, 711), "-vf", "scale=391:711", minimum=40)
    compare("r270.mp4", (144, 256), "-vf", "scale=144:-2", "-q:v", "2", ext="jpg", minimum=30)
    compare("r180.mp4", (640, 360), "-q:v", "3", ext="jpg", minimum=35)

    # Check sample pairs, with the video track after an audio track.
    run("ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=8:d=1",
        "-f", "lavfi", "-i", "sine=d=1", "-map", "1:a", "-map", "0:v", "-c:a", "aac",
        "-c:v", "libx265", "-x265-params", "pools=2:log-level=error", "-pix_fmt", "yuv420p10le",
        "-tag:v", "hvc1", "deep.mp4")
    rotate(270, "deep.mp4", "deep270.mp4")
    compare("deep270.mp4", (180, 320), "-map", "0:v:0", "-an", seek="0.5", minimum=40)
    compare("deep.mp4", (320, 180), seek="0.5", minimum=40)
    compare("deep270.mp4", (144, 256), "-vf", "scale=144:256", seek="0.5", minimum=40)

    # Same samples, but explicitly centred. An unidentified installation must
    # still use the old centred conversion for the original left-sited stream.
    run("ffmpeg", "-v", "error", "-i", "deep.mp4", "-map", "0", "-c", "copy",
        "-bsf:v", "hevc_metadata=chroma_sample_loc_type=1", "center.mp4")
    centered = compare("center.mp4", (320, 180), seek="0.5", minimum=40)
    fake.write_bytes(trap)
    smear("-v", "error", "-ss", "0.5", "-i", "deep.mp4", "-frames:v", "1", "unknown.png")
    assert pixels("unknown.png", (320, 180)) == centered

    # Copy is not extraction: the orientation must stay in the track.
    smear("-v", "error", "-i", "r90.mp4", "-c", "copy", "copy.mp4")
    probe = ["ffprobe", "-v", "error", "-of", "json", "-show_entries",
             "stream=codec_name,width,height,nb_frames,duration:stream_side_data=rotation:stream_disposition"]
    assert json.loads(run(*probe, "copy.mp4")) == json.loads(run(*probe, "r90.mp4"))

    # High timescale forces 64-bit duration fields (version 1) in both headers.
    run("ffmpeg", "-v", "error", "-i", "r90.mp4", "-c", "copy",
        "-movie_timescale", "2000000000", "long.mp4")
    long = (root / "long.mp4").read_bytes()
    assert all(long[long.index(key) + 4] == 1 for key in (b"tkhd", b"mvhd"))
    compare("long.mp4", (360, 640))

    args = ["-v", "error", "-i", "r270.mp4", "-vf", "fps=2", "-frames:v", "3"]
    smear(*args, "out%d.png")
    run("ffmpeg", *args, "ref%d.png")
    assert len(list(root.glob("out*.png"))) == 3
    for n in (1, 2, 3):
        assert pixels(f"out{n}.png", (360, 640)) == pixels(f"ref{n}.png", (360, 640))

    # ISO/IEC 14496-12: version 0 tkhd and mvhd matrices, in our single-track fixture.
    data = (root / "r90.mp4").read_bytes()
    track, movie = data.index(b"tkhd") + 4, data.index(b"mvhd") + 4
    assert data[track] == data[movie] == 0

    def patch(offset, value):
        changed = bytearray(data)
        struct.pack_into(">I", changed, offset, value)
        (root / "edited.mp4").write_bytes(changed)

    patch(track + 40 + 7 * 4, 640 << 16)
    compare("edited.mp4", (360, 640))

    def refuse(*args):
        smear("-nostdin", "-v", "error", "-y", *args, fallback=True)

    for index, value in [(0, 1), (1, 65536), (2, 1), (3, 32768), (5, 1), (6, 42), (8, 0)]:
        patch(track + 40 + index * 4, value)
        refuse("-i", "edited.mp4", "-frames:v", "1", "not here.png")
    patch(movie + 36, 0)
    refuse("-i", "edited.mp4", "-frames:v", "1", "bad.png")
    patch(track, 2 << 24)
    refuse("-i", "edited.mp4", "-frames:v", "1", "version.png")
    run("ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=8:d=1",
        "-pix_fmt", "yuv422p", "-c:v", "libx264", "422.mp4")
    rotate(90, "422.mp4", "turned422.mp4")
    refuse("-i", "turned422.mp4", "-frames:v", "1", "unsupported.png")
    (root / "original.png").write_bytes(b"keep me")
    refuse("-noautorotate", "-i", "r90.mp4", "-frames:v", "1", "original.png")
    refuse("-i", "r90.mp4", "-frames:v", "1", "-vf", "transpose=clock", "other.png")
    refuse("-i", "r90.mp4", "-frames:v", "1", "-f", "rawvideo", "-")
    refuse("-i", "r180.mp4", "-t", "1", "other.gif")
    refuse("-i", "r270.mp4", "-c:v", "libx264", "other.mp4")
    refuse("-i", "r90.mp4", "-c:v", "prores_ks", "-profile:v", "3", "other.mov")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        check(Path(sys.argv[1]).resolve(), Path(directory))
    print("MP4 rotation checks passed")
