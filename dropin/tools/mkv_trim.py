#!/usr/bin/env python3
"""Trim MKV recordings with -ss/-t/-to while copying streams (issue #58)."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")


def ff(*args, check=True):
    return subprocess.run([FFMPEG, "-v", "error", "-nostdin", "-y", *args], check=check,
                          capture_output=True, text=True)


def probe(path, entries, *opts):
    return json.loads(subprocess.check_output(
        [FFPROBE, "-v", "error", *opts, "-show_entries", entries, "-of", "json", path]))


def packet_count(path, select):
    p = probe(path, "packet=size", "-select_streams", select)
    return len(p.get("packets", []))


def stream_info(path):
    fields = "stream=codec_type,codec_name,width,height,pix_fmt,sample_rate,channels:format=duration"
    data = probe(path, fields)
    streams = []
    for s in data["streams"]:
        streams.append({k: s.get(k) for k in
                        ("codec_type", "codec_name", "width", "height", "pix_fmt", "sample_rate", "channels")})
    return streams, float(data["format"].get("duration", "nan"))


def decoded_hash(path, kind):
    cmd = [FFMPEG, "-v", "error", "-nostdin", "-i", path, "-map", f"0:{kind}"]
    if kind == "v":
        cmd += ["-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "yuv420p", "-"]
    else:
        cmd += ["-f", "s16le", "-"]
    return subprocess.check_output(cmd)


def check(path):
    r = subprocess.run([FFMPEG, "-v", "error", "-nostdin", "-xerror", "-i", path, "-f", "null", "-"],
                       capture_output=True, text=True)
    assert r.returncode == 0, (path, r.stderr.strip())


def main():
    if len(sys.argv) != 2:
        raise SystemExit("usage: mkv_trim.py SMEAR")
    tool = os.path.abspath(sys.argv[1])
    if not FFMPEG or not FFPROBE:
        raise SystemExit("ffmpeg and ffprobe are needed")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        calls = root / "calls"
        other = root / "other-ffmpeg"
        other.write_text('#!/bin/sh\n# FFmpeg version 9.1\necho called >> "$CALLS"\nfor a in "$@"; do printf "%s\\n" "$a"; done\nexit 73\n')
        other.chmod(0o700)
        env = dict(os.environ, SMEAR_SAY="1", SMEAR_USE="best", SMEAR_FFMPEG=str(other), CALLS=str(calls))
        env.pop("FFREPORT", None)

        screen = root / "screen.mkv"
        ff("-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=3",
           "-f", "lavfi", "-i", "sine=440:d=3:r=48000", "-pix_fmt", "yuv420p",
           "-c:v", "libx264", "-c:a", "aac", screen)
        keyed = root / "keyed.mkv"
        ff("-f", "lavfi", "-i", "testsrc2=s=160x96:r=30:d=4",
           "-f", "lavfi", "-i", "sine=440:d=4:r=48000", "-pix_fmt", "yuv420p",
           "-c:v", "libx264", "-g", "30", "-keyint_min", "30", "-sc_threshold", "0",
           "-c:a", "aac", keyed)
        opus = root / "opus.mkv"
        ff("-f", "lavfi", "-i", "testsrc2=s=160x96:r=30:d=3",
           "-f", "lavfi", "-i", "sine=440:d=3:r=48000", "-pix_fmt", "yuv420p",
           "-c:v", "libx264", "-g", "30", "-keyint_min", "30", "-sc_threshold", "0",
           "-c:a", "libopus", opus)

        cases = [
            (screen, ["-ss", "1"], ["-t", "1"], "mp4"),
            (screen, ["-ss", "1"], ["-t", "1"], "mkv"),
            (keyed, ["-ss", "1.5"], ["-t", "1"], "mp4"),
            (keyed, ["-ss", "1.5"], ["-t", "1"], "mkv"),
            (keyed, [], ["-ss", "1", "-t", "1"], "mp4"),
            (keyed, [], ["-ss", "1", "-t", "1"], "mkv"),
            (screen, [], ["-t", "1"], "mp4"),
            (screen, [], ["-t", "1"], "mkv"),
            (screen, ["-ss", "1"], ["-to", "2"], "mkv"),
            (opus, ["-ss", "1"], ["-t", "1"], "mp4"),
            (opus, ["-ss", "1"], ["-t", "1"], "mkv"),
            (keyed, ["-ss", "1.234"], ["-t", "0.789"], "mkv"),
            (keyed, ["-ss", "1.234"], ["-t", "0.789"], "mp4"),
            (screen, ["-ss", "1"], ["-t", "1", "-an"], "mkv"),
            (screen, [], ["-ss", "1", "-t", "1", "-vn"], "mkv"),
        ]
        for n, (src, before, after, ext) in enumerate(cases):
            out = root / f"native-{n}.{ext}"
            ref = root / f"ref-{n}.{ext}"
            args = [*before, "-i", str(src), *after, "-c", "copy", str(out)]
            calls.unlink(missing_ok=True)
            p = subprocess.run([tool, "-v", "error", "-y", *args], env=env, capture_output=True, text=True)
            assert p.returncode == 0 and not calls.exists(), (src.name, before, after, p.stderr)
            assert "done by smear" in p.stderr, (src.name, before, after, p.stderr)
            check(out)
            ff(*before, "-i", str(src), *after, "-c", "copy", str(ref))
            check(ref)
            a_streams, a_dur = stream_info(out)
            b_streams, b_dur = stream_info(ref)
            assert a_streams == b_streams, (src.name, before, after, a_streams, b_streams)
            assert abs(a_dur - b_dur) <= 0.05, (src.name, before, after, a_dur, b_dur)
            for kind in ("v", "a"):
                if not any(s["codec_type"] == ("video" if kind == "v" else "audio") for s in a_streams):
                    continue
                if kind == "v":
                    assert decoded_hash(out, kind) == decoded_hash(ref, kind), (src.name, before, after)
                else:
                    x, y = decoded_hash(out, kind), decoded_hash(ref, kind)
                    assert abs(len(x) - len(y)) <= 4 * 64, (src.name, before, after, len(x), len(y))
                ca, cb = packet_count(out, kind), packet_count(ref, kind)
                if ext == "mkv":
                    assert ca == cb, (src.name, before, after, kind, ca, cb)
                else:
                    # The MP4 sample table count is the number of copied packets, also when an edit hides one.
                    na = probe(out, "stream=nb_frames", "-select_streams", kind)["streams"][0].get("nb_frames")
                    nb = probe(ref, "stream=nb_frames", "-select_streams", kind)["streams"][0].get("nb_frames")
                    assert na == nb, (src.name, before, after, kind, na, nb)
            print(src.name, " ".join(before + after), f"-> {ext}: ok",
                  f"duration {a_dur:.3f} vs {b_dur:.3f}")

        # A trimmed Matroska recording with subtitles is still handed to FFmpeg whole.
        subs = root / "subs.mkv"
        srt = root / "sub.srt"
        srt.write_text("1\n00:00:01,000 --> 00:00:02,000\nHello\n")
        ff("-f", "lavfi", "-i", "testsrc2=s=160x96:r=25:d=2",
           "-i", str(srt), "-c:v", "libx264", "-c:s", "srt", subs)
        out = root / "fallback.mkv"
        calls.unlink(missing_ok=True)
        p = subprocess.run([tool, "-v", "error", "-y", "-ss", "0.5", "-i", str(subs), "-t", "1",
                            "-c", "copy", str(out)], env=env, capture_output=True, text=True)
        assert p.returncode == 73 and calls.exists() and "ffmpeg does it" in p.stderr, (p.returncode, p.stderr)
        print("subtitle boundary: delegated to ffmpeg")


if __name__ == "__main__":
    main()
