#!/usr/bin/env python3
"""Check RGB still filters and JPEG-to-PNG. Run stills.py SMEAR with ffmpeg, ffprobe and cjpeg."""
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def ffmpeg(*args):
    return subprocess.check_output(["ffmpeg", "-v", "error", "-xerror", "-y", *args])


def stream(path):
    data = subprocess.check_output([
        "ffprobe", "-v", "error", "-count_frames", "-show_entries",
        "stream=codec_name,pix_fmt,width,height,sample_aspect_ratio,nb_read_frames,"
        "color_range,color_space,avg_frame_rate,duration:stream_tags:stream_disposition",
        "-of", "json", path])
    only, = json.loads(data)["streams"]
    return only


def raw(path, fmt):
    return ffmpeg("-i", path, "-pix_fmt", fmt, "-f", "rawvideo", "-")


def check(tool):
    fake = Path("ffmpeg").resolve()
    fake.write_text('#!/bin/sh\nprintf "%s\\0" "$@" > argv\nexit 42\n')
    fake.chmod(0o755)
    env = {k: v for k, v in os.environ.items() if not k.startswith("SMEAR_") and k != "FFREPORT"}
    env.update(PATH=str(fake.parent), SMEAR_FFMPEG=str(fake), SMEAR_USE="ours", SMEAR_SAY="1")

    def run(*args, fallback=False):
        record = Path("argv")
        record.unlink(missing_ok=True)
        p = subprocess.run([tool, *args], env=env, capture_output=True, timeout=30)
        err = p.stderr.decode()
        assert "unexpectedly" not in err and not list(Path().glob(".*smear*")), (args, err)
        if fallback:
            assert p.returncode == 42 and "ffmpeg does it" in err and "done by smear" not in err, (args, err)
            assert record.read_bytes() == b"".join(os.fsencode(a) + b"\0" for a in args)
            assert not Path(args[-1]).exists() and not Path("bad01.png").exists()
            assert "Output #0" not in err, err
        else:
            assert p.returncode == 0 and not record.exists(), (args, err)
            assert "done by smear: picture to png" in err and "ffmpeg does it" not in err, (args, err)
        return err

    def compare(src, vf="", fmt="rgb24", minimum=None):
        opts = ["-vf", vf] if vf else []
        args = ["-y", "-i", src, *opts]
        err = run(*args, "ours.png")
        ffmpeg(*args, "-update", "1", "ref.png")
        a, b = stream("ours.png"), stream("ref.png")
        assert a == b and a["pix_fmt"] == fmt and a["nb_read_frames"] == "1", (src, vf, a, b)
        before, after = err.split("Output #0")
        original = stream(src)
        if src.endswith(".jpg"):
            assert "Duration: 00:00:00.04" in before
            assert ("mjpeg (Progressive)" if src == "progressive.jpg" else "mjpeg (Baseline)") in before
        for info, report in [(original, before), (a, after)]:
            assert info["pix_fmt"] in report and f'{info["width"]}x{info["height"]}' in report, err
            if "sample_aspect_ratio" in info:
                assert "SAR " + info["sample_aspect_ratio"] + " " in report, err
        ours, ref = raw("ours.png", fmt), raw("ref.png", fmt)
        assert len(ours) == len(ref) > 0
        if minimum is None:
            assert ours == ref, (src, vf)
        else:
            mse = sum((x - y)**2 for x, y in zip(ours, ref)) / len(ref)
            psnr = 10 * math.log10(255**2 / mse) if mse else math.inf
            assert psnr >= minimum, (src, vf, psnr)

    # Uneven dimensions, non-symmetric colours and distinct corners.
    w, h = 319, 183
    pixels = bytes(v for y in range(h) for x in range(w)
                   for v in ((x + 2*y) % 256, (3*x + y) % 256, (x ^ y) % 256))
    Path("sample.ppm").write_bytes(f"P6\n{w} {h}\n255\n".encode() + pixels)
    ffmpeg("-i", "sample.ppm", "-vf", "setsar=1", "-update", "1", "a.png")
    for vf in ["crop=101:53:0:0", "crop=101:53:218:130", "crop=1:1:318:182",
               "crop=w=213:h=92:x=7:y=5", "crop=312:180", "hflip",
               "transpose=0", "transpose=1", "transpose=2", "transpose=3",
               "transpose=clock", "transpose=dir=cclock", "pad=341:201:5:13:white",
               "pad=320:195:1:12:0x1273af", "pad=329:195:0:0:red", "pad=324:188",
               "pad=width=325:height=203:color=green"]:
        compare("a.png", vf)
    compare("a.png", "scale=iw:ih")

    for name, options in [("gray", ["-grayscale"]), ("full", ["-sample", "1x1"]),
                          ("progressive", ["-progressive", "-sample", "1x1"]),
                          ("half", ["-sample", "2x1"])]:
        subprocess.run(["cjpeg", *options, "-outfile", name + ".jpg", "sample.ppm"], check=True)
    # Asking FFmpeg's MJPEG encoder for gray can produce three components instead.
    assert stream("gray.jpg")["pix_fmt"] == "gray"
    ffmpeg("-f", "lavfi", "-i", "testsrc2=s=640x360", "-frames:v", "1",
           "-pix_fmt", "yuvj444p", "-update", "1", "ff.jpg")
    ffmpeg("-f", "lavfi", "-i", "testsrc2=s=640x360", "-frames:v", "1",
           "-pix_fmt", "gray", "-update", "1", "ffgray.jpg")
    compare("ffgray.jpg", fmt="gray" if stream("ffgray.jpg")["pix_fmt"] == "gray" else "rgb24", minimum=60)
    compare("ff.jpg", "scale=trunc(iw/4)*2:ih/2", minimum=40)
    for name in ["ff.jpg", "full.jpg", "progressive.jpg", "gray.jpg"]:
        gray = name == "gray.jpg"
        assert stream(name)["pix_fmt"] == ("gray" if gray else "yuvj444p")
        fmt = "gray" if gray else "rgb24"
        compare(name, fmt=fmt, minimum=60)
        compare(name, "scale=iw/2:-1", fmt, minimum=40)
        compare(name, "scale=355:213:flags=lanczos", fmt, minimum=40)

    ffmpeg("-f", "lavfi", "-i", "testsrc2=s=320x180", "-frames:v", "1",
           "-pix_fmt", "yuvj420p", "-update", "1", "usual.jpg")
    compare("usual.jpg", minimum=50)
    for fmt in ["rgba", "gray"]:
        ffmpeg("-i", "a.png", "-pix_fmt", fmt, "-update", "1", fmt + ".png")
        run("-i", fmt + ".png", "-vf", "hflip", "bad.png", fallback=True)
    for vf in ["hflip,transpose=1", "crop=10:10,scale=5:5", "scale=50:50,pad=60:60",
               "hflip=1", "transpose=4", "transpose=1:portrait", "pad=300:200",
               "pad=350:200:0:0:0XFa5A51", "pad=350:200:32:0", "pad=350:200:0:0:random", "pad=999999:100",
               "crop=0:15", "crop=320:100", "crop=10:10:310:0", "crop=10:10:-1:0",
               "crop=10:10:0:0:1", "crop=15:15:x=1:x=2", "crop=iw/2:10"]:
        run("-i", "a.png", "-vf", vf, "not written.png", fallback=True)
    run("-i", "a.png", "-vf", "hflip", "-filter:v:0", "scale=32:32", "bad.png", fallback=True)
    run("-i", "a.png", "-vf", "hflip", "-frames:v", "2", "bad.png", fallback=True)
    run("-i", "a.png", "-vf", "hflip", "bad.jpg", fallback=True)
    run("-i", "a.png", "-vf", "hflip", "bad%02d.png", fallback=True)
    full = Path("full.jpg").read_bytes()
    Path("broken.jpg").write_bytes(full[:-20])
    Path("two.jpg").write_bytes(full * 2)
    Path("extra.jpg").write_bytes(full[:20] + b"\xff\xe1\x00\x08Exif\0\0" + full[20:])
    for name in ["half.jpg", "broken.jpg", "two.jpg", "extra.jpg"]:
        run("-i", name, "bad.png", fallback=True)
    for name in ["gray.jpg", "full.jpg"]:
        run("-i", name, "-vf", "hflip", "bad.png", fallback=True)
        for vf in ["scale=32:32,scale=20:20", "scale=w=32:16:8", "scale=32=:16",
                   "scale=32:16:w=20", "scale=32:16:flags=lanczos:flags=bicubic"]:
            run("-i", name, "-vf", vf, "bad.png", fallback=True)
        run("-i", name, "bad%02d.png", fallback=True)
        run("-i", name, "-pix_fmt", "rgba", "bad.png", fallback=True)
        run("-i", name, "bad.webp", fallback=True)
        run("-i", name, "bad.jpg", fallback=True)


if __name__ == "__main__":
    binary = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory() as directory:
        os.chdir(directory)
        check(binary)
    print("Still picture checks passed")
