#!/usr/bin/env python3
"""Compare end-relative seeks with FFmpeg and native input -ss. Run sseof.py SMEAR."""
from array import array
from decimal import Decimal
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import wave


def run(*cmd, env=None, status=0):
    p = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, env=env, timeout=30)
    assert p.returncode == status, (cmd, p.returncode, p.stderr[-800:])
    return p


def ff(*args):
    return run("ffmpeg", "-v", "error", "-y", *args).stdout


def probe(path):
    fields = ("format=duration:format_tags=title:stream=codec_name,codec_type,sample_rate,channels,"
              "duration_ts,width,height,pix_fmt:stream_disposition=default,attached_pic")
    data = json.loads(run("ffprobe", "-v", "error", "-show_entries", fields, "-of", "json", path).stdout)
    data["format"].setdefault("tags", {})
    return data


def samples(path):
    with wave.open(path) as f:
        assert f.getsampwidth() == 2 and f.getnchannels() == 1
        data = array("h", f.readframes(f.getnframes()))
        if sys.byteorder == "big":
            data.byteswap()
        return data


def check(binary):
    # Match the installed decoder's whole-final-AAC-packet convention, but
    # never let a successful comparison come from an unnoticed handoff.
    fake = Path("other").resolve()
    legacy = re.search(rb"libavformat\s+(60|61)\.", run("ffmpeg", "-version").stdout)
    banner = "# libavformat.so.60" if legacy else ""
    fake.write_text(f'#!/bin/sh\n{banner}\nprintf "%s\\0" "$@" > argv\nexit 73\n')
    fake.chmod(0o700)
    env = dict(os.environ, SMEAR_SAY="1", SMEAR_USE="ours", SMEAR_FFMPEG=str(fake))
    env.pop("FFREPORT", None)
    argv = Path("argv")

    def native(*args, job):
        p = run(binary, "-y", *args, env=env)
        assert f"smear: done by smear: {job}".encode() in p.stderr, (args, p.stderr)
        assert not argv.exists() and b"ffmpeg does it" not in p.stderr

    def compare(src, offset, back, *, picture=False, before=(), after=()):
        end = Decimal(probe(src)["format"]["duration"])
        start = format(end - Decimal(back), "f")
        opts = ["-frames:v", "1"] if picture else ["-vn"]
        tail = [*before, "-i", src, *after, *opts]
        job = "film to png" if picture else ("WAV to WAV" if src.endswith(".wav") else "AAC to WAV")
        ext = "png" if picture else "wav"
        out, absolute, ref = [f"{name}.{ext}" for name in ("out", "absolute", "ref")]
        for path in (out, absolute, ref):
            Path(path).unlink(missing_ok=True)
        native("-sseof", offset, *tail, out, job=job)
        native("-ss", start, *tail, absolute, job=job)
        assert Path(out).read_bytes() == Path(absolute).read_bytes(), (src, offset, start)
        ff("-sseof", offset, *tail, ref)
        if src.endswith(".m4a") and probe(out) != probe(ref):
            # Some MOV demuxers seek to the next AAC packet, dropping
            # the requested prefix. Verify the exact, decoded tail and
            # check that the input seek returned the same suffix.
            skipped = samples(ref)
            ff("-i", src, "-ss", start, "-vn", ref)
            exact = samples(ref)
            pos = int(Decimal(start) * int(probe(ref)["streams"][0]["sample_rate"]) + Decimal("0.5"))
            gap = -pos % 1024
            assert gap and len(skipped) + gap == len(exact)
            assert sum((x-y)**2 for x, y in zip(skipped[1024:], exact[gap+1024:])) < 16 * (len(skipped)-1024)
        assert probe(out) == probe(ref), (src, offset, probe(out), probe(ref))
        if picture:
            a, b = [ff("-i", name, "-pix_fmt", "rgb24", "-f", "rawvideo", "-") for name in (out, ref)]
            assert len(a) == len(b) > 0 and sum((x-y)**2 for x, y in zip(a, b)) < 4 * len(a)
        else:
            a, b = samples(out), samples(ref)
            assert len(a) == len(b) > 0, (src, offset, len(a), len(b))
            if src.endswith(".wav"):
                assert a == b
            else:
                # A demuxer seek can skip the previous AAC overlap window.
                # Compare the first packet too against a warmed-up decode.
                all_pcm = ff("-i", src, "-vn", "-f", "s16le", "-")
                assert len(a) > 1024
                assert sum((x-y)**2 for x, y in zip(a[1024:], b[1024:])) < 16 * (len(a)-1024)
                rate = int(probe(out)["streams"][0]["sample_rate"])
                pos = int(Decimal(start) * rate + Decimal("0.5"))
                warm = array("h", all_pcm[2*pos:2*(pos+len(a))])
                if sys.byteorder == "big":
                    warm.byteswap()
                assert len(warm) == len(a) and sum((x-y)**2 for x, y in zip(a, warm)) < 16 * len(a)

    def movie(name, video, audio):
        ff("-f", "lavfi", "-i", "testsrc2=" + video, "-f", "lavfi", "-i", "sine=440:" + audio,
           "-pix_fmt", "yuv420p", "-c:v", "libx264", "-c:a", "aac", name)

    movie("a.mp4", "s=640x360:r=30:d=3", "d=3:r=48000")
    compare("a.mp4", "-1", "1")
    compare("a.mp4", "-1", "1", picture=True)
    compare("a.mp4", "-00:00:00.033333", "0.033333", picture=True)
    compare("a.mp4", "-3", "3", picture=True)
    compare("a.mp4", "-0.825", "0.825", picture=True, after=("-t", "0.25"))
    compare("a.mp4", "-0.825", "0.825", after=("-t", "0.25"))
    # Neither the selected track alone nor the rounded movie header
    # determines the input duration.
    movie("long.mp4", "s=160x96:r=24:d=2.5", "d=3:r=48000")
    compare("long.mp4", "-1", "1", picture=True)
    movie("odd.mp4", "s=160x96:r=30000/1001:d=3.12", "d=2.8:r=44100")
    compare("odd.mp4", "-1", "1", before=("-v", "error"))
    ff("-f", "lavfi", "-i", "sine=437:d=3.13673:r=44100", "-metadata", "title=Song", "in.wav")
    ff("-i", "in.wav", "-c:a", "aac", "in.m4a")
    compare("in.m4a", "-00:00:01.25", "1.25")
    compare("in.wav", "-0.5123456", "0.512345", before=("-t", "0.2"))
    compare("in.wav", "-23us", "0.000023")
    env["SMEAR_USE"] = "best"
    compare("in.wav", "-1", "1")
    env["SMEAR_USE"] = "ours"

    def fallback(*args, name="keep.wav"):
        out = Path(name)
        out.write_bytes(b"untouched")
        words = ["-y", *args, name]
        p = run(binary, *words, env=env, status=73)
        assert b"ffmpeg does it" in p.stderr and b"done by smear" not in p.stderr
        assert b"unexpectedly" not in p.stderr and b"Output #0" not in p.stderr, p.stderr
        assert not list(Path(".").glob(".*smear*"))
        assert argv.read_bytes() == b"".join(os.fsencode(w) + b"\0" for w in words)
        assert out.read_bytes() == b"untouched"
        argv.unlink()

    for value in ("1", "0", "-0", "-3.000001", "-0.0000009", "-1e3", "--1", "-0:60", "-00:00:+1", "-00:00:01:00"):
        fallback("-sseof", value, "-i", "file:a.mp4", "-vn")
    for args in ("-i a.mp4 -sseof -1", "-sseof -1 -ss 1 -i a.mp4", "-sseof -1 -i a.mp4 -ss 1",
                 "-sseof -1 -sseof -2 -i a.mp4", "-sseof -1 -i a.mp4 -to 1", "-sseof -1 -to 2 -i a.mp4",
                 "-sseof -1 -t 1 -i a.mp4 -t 1", "-sseof -1 -i a.mp4 -t 0", "-sseof -1 -i -",
                 "-sseof -1 -i in.wav -i a.mp4", "-sseof -1us -i in.wav", "-sseof -1 -i in.wav -t 1us",
                 "-sseof -1 -i in.wav -ar 48000 -t 0.12345", "-sseof -1 -i in.wav -t 000:01"):
        fallback(*args.split())
    fallback("-sseof", "-0.01", "-i", "a.mp4", "-frames:v", "1", name="keep.png")
    fallback("-sseof", "-1", "-i", "a.mp4", "-vf", "fps=1", "-frames:v", "1", name="keep.png")
    fallback("-sseof", "-0.1", "-i", "odd.mp4", "-vn")
    Path("short file.mp4").write_bytes(Path("a.mp4").read_bytes()[:64])
    fallback("-sseof", "-1", "-i", "file:short file.mp4", "-vn")
    fallback("-sseof", "-1", "-i", "a.mp4", "-c", "copy", name="keep.mp4")


if __name__ == "__main__":
    tool = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory() as root:
        os.chdir(root)
        check(tool)
    print("sseof: ok")
