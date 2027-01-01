#!/usr/bin/env python3
"""Synthetic native silent-concat and mixed AAC mux test: packaging_check.py SMEAR.
Uses FFmpeg and ffprobe only as external fixture generators and validators.
No installed FFmpeg is made available to the tested program.
"""
import json
import math
import os
from fractions import Fraction
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

smear = str(Path(sys.argv[1]).resolve())
ffmpeg = os.environ.get("FFMPEG", "ffmpeg")
ffprobe = os.environ.get("FFPROBE", "ffprobe")
env = {**os.environ, "SMEAR_USE": "ours", "SMEAR_SAY": "1", "SMEAR_FFMPEG": "/nonexistent/smear-reference-ffmpeg"}


def ff(*args):
    return subprocess.check_output([ffmpeg, "-v", "error", "-nostdin", "-y", *args])


def native(*args):
    r = subprocess.run([smear, "-v", "error", "-nostdin", "-y", *args], env=env, capture_output=True, text=True)
    assert r.returncode == 0 and "done by smear" in r.stderr, (args, r.stderr)


def refused(*args):
    r = subprocess.run([smear, "-v", "error", "-nostdin", "-y", *args], env=env, capture_output=True, text=True)
    assert r.returncode != 0 and "done by smear" not in r.stderr and not Path(args[-1]).exists(), (args, r.stderr)


def stream(path, kind):
    d = json.loads(subprocess.check_output([ffprobe, "-v", "error", "-show_streams", "-show_packets", "-show_data_hash", "sha256", "-of", "json", path]))
    s = next(t for t in d["streams"] if t["codec_type"] == kind)
    unit = Fraction(s["time_base"])
    times = [(int(p["pts"]) * unit, int(p["dts"]) * unit, int(p["duration"]) * unit, p["data_hash"])
             for p in d["packets"] if p["stream_index"] == s["index"]]
    return s, times


def decoded_frames(path):
    raw = ff("-i", path, "-map", "0:v:0", "-f", "framemd5", "-")
    return [line.rsplit(b",", 1)[-1].strip() for line in raw.splitlines() if not line.startswith(b"#")]


def audio(path):
    raw = ff("-i", path, "-map", "0:a:0", "-f", "s16le", "-")
    return struct.unpack("<%dh" % (len(raw) // 2), raw)


def check_audio(src, out):
    a, b = audio(src), audio(out)
    assert len(a) == len(b), (len(a), len(b))
    aa = sum(x*x for x in a)
    bb = sum(x*x for x in b)
    corr = sum(x*y for x, y in zip(a, b)) / math.sqrt(aa*bb)
    assert corr > 0.99 and 0.98 < math.sqrt(bb/aa) < 1.02, corr


with tempfile.TemporaryDirectory() as tmp:
    os.chdir(tmp)
    for name, seconds, hue in (("a.mp4", "1.2", "0"), ("b.mp4", "0.8", "90")):
        ff("-f", "lavfi", "-i", f"testsrc2=s=320x180:r=30:d={seconds}", "-vf", f"hue=h={hue}",
           "-c:v", "libx264", "-g", "30", "-bf", "2", "-pix_fmt", "yuv420p", "-an", name)
    Path("list.ffconcat").write_text("ffconcat version 1.0\nfile a.mp4\nfile b.mp4\n")
    native("-f", "concat", "-safe", "1", "-i", "list.ffconcat", "-c:v", "copy", "-an", "joined.mp4")
    _, a = stream("a.mp4", "video")
    _, b = stream("b.mp4", "video")
    _, joined = stream("joined.mp4", "video")
    assert joined == a + [(p+Fraction("1.2"), d+Fraction("1.2"), t, h) for p,d,t,h in b]
    assert decoded_frames("joined.mp4") == decoded_frames("a.mp4") + decoded_frames("b.mp4")
    native("-f", "concat", "-safe", "1", "-i", "list.ffconcat", "-c:v", "copy", "-map", "0:v:0", "mapped.mp4")
    assert stream("mapped.mp4", "video")[1] == joined
    # The non-integer millisecond length detects accidental rounding to a millisecond edit list.
    ff("-f", "lavfi", "-i", "sine=frequency=173:sample_rate=48000:duration=2.12347916667", "-ac", "2", "-c:a", "pcm_s16le", "tone.wav")
    ff("-i", "tone.wav", "-c:a", "libmp3lame", "-b:a", "192k", "tone.mp3")
    for src in ("tone.wav", "tone.mp3"):
        out = f"{src}.mp4"
        native("-i", "joined.mp4", "-i", src, "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", out)
        assert stream(out, "video")[1] == joined
        assert decoded_frames(out) == decoded_frames("joined.mp4")
        s, packets = stream(out, "audio")
        assert s["codec_name"] == "aac" and s["sample_rate"] == "48000" and s["channels"] == 2
        assert all(packets[i][1] < packets[i+1][1] for i in range(len(packets)-1))
        assert int(s["duration_ts"]) * Fraction(s["time_base"]) == Fraction(len(audio(src)), 2*48000)
        check_audio(src, out)
    Path("mixed.ffconcat").write_text("file tone.mp3.mp4\nfile tone.mp3.mp4\n")
    Path("unsafe.ffconcat").write_text("file dir/../a.mp4\n")
    Path("duration.ffconcat").write_text("file a.mp4\nduration 0.5\nfile b.mp4\n")
    Path("invalid.mp3").write_bytes(b"invalid")
    refused("-f", "concat", "-safe", "0", "-i", "mixed.ffconcat", "-c:v", "copy", "-an", "bad.mp4")
    refused("-f", "concat", "-safe", "1", "-i", "unsafe.ffconcat", "-c:v", "copy", "-an", "bad.mp4")
    refused("-f", "concat", "-safe", "0", "-i", "duration.ffconcat", "-c:v", "copy", "-an", "bad.mp4")
    refused("-i", "joined.mp4", "-i", "tone.mp3", "-map", "1:a:0", "-map", "0:v:0", "-c:v", "copy", "-c:a", "aac", "bad.mp4")
    refused("-i", "tone.mp3.mp4", "-i", "tone.mp3", "-c:v", "copy", "-c:a", "aac", "bad.mp4")
    refused("-i", "joined.mp4", "-i", "invalid.mp3", "-c:v", "copy", "-c:a", "aac", "bad.mp4")
    refused("-i", "joined.mp4", "-i", "tone.mp3", "-c:v", "copy", "-c:a", "aac", "-ar", "44100", "bad.mp4")
    assert not list(Path(".").glob(".*smear*")), "a reserved output directory leaked"
print("passed: native concat, MP3/WAV AAC mux, exact fractional audio length, packet/timestamp/frame/PCM checks, seven refusal cases")
