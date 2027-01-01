"""Check yt-dlp output options and exact handoff: python3 dropin/tools/output_options.py build/smear"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import ytdlp as bench


def check(binary, root):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SMEAR_") and k != "FFREPORT"}
    # Preserve argument boundaries, including spaces, aliases and file: prefixes.
    other = root / "other"
    other.write_text("#!/bin/sh\nprintf '%s\\0' \"$@\"\nexit 73\n")
    other.chmod(0o755)
    env.update(SMEAR_SAY="1", SMEAR_FFMPEG=str(other))

    def run(args, fallback=False, use="ours"):
        p = subprocess.run([binary, *args], cwd=root, env=dict(env, SMEAR_USE=use),
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
        if fallback:
            assert p.returncode == 73 and b"ffmpeg does it" in p.stderr, (args, p.stderr)
            assert b"unexpectedly" not in p.stderr and b"Trailing option(s)" not in p.stderr
            assert p.stdout == b"".join(os.fsencode(a) + b"\0" for a in args), p.stdout
        else:
            assert p.returncode == 0 and b"done by smear" in p.stderr, (args, p.stderr)
        return p.stderr

    def packets(name):
        return bench.media(root / name)[0]["packet_hash"]

    bench.run([bench.FF, "-v", "error", "-f", "lavfi", "-i", "sine=r=48000:d=1",
               "-ac", "2", "-c:a", "aac", "-b:a", "160k", "song.m4a"], root)
    start = ["-y", "-loglevel", "repeat+info", "-i", "file:song.m4a"]
    fast = ["-movflags", "+faststart"]
    opus = [*start, "-vn", "-acodec", "libopus", *fast, "file:out.opus"]
    log = run(opus)
    assert b"moov" not in log and b"Trailing" not in log
    audio, = bench.media(root / "out.opus")
    assert (audio["codec_name"], audio["sample_rate"], audio["channels"]) == ("opus", "48000", 2)
    assert (root / "out.opus").read_bytes().startswith(b"OggS")
    run([*start, "-vn", "-acodec", "libopus", "plain.opus"])
    assert packets("out.opus") == packets("plain.opus")
    late = run([*start, "late.opus", "-vn", "-c:a", "libopus", *fast])
    assert b"Trailing option(s)" in late and packets("late.opus") == packets("plain.opus")
    default = run(opus, fallback=True, use="best")
    assert b"opus write" in default
    for ext in ("m4a", "mov", "mp4"):
        name = "out." + ext
        log = run([*start, "-vn", "-acodec", "copy", *fast, "file:" + name])
        assert b"moov" in log and bench.faststart(root / name), log

    # FFmpeg warns and ignores the trailing group. Moving it before the name
    # would copy packets instead of performing the default AAC encode.
    tail = ["-vn", "-acodec", "copy"]
    bench.run([bench.FF, *start, "ff-plain.m4a"], root)
    bench.run([bench.FF, *start, "ff-after.m4a", *tail], root)
    assert packets("ff-after.m4a") == packets("ff-plain.m4a")
    run([*start, "plain.m4a"])
    log = run([*start, "after.m4a", *tail])
    assert b"Trailing option(s)" in log
    assert packets("after.m4a") == packets("plain.m4a") != packets("out.m4a")
    run(["-i", "file:song.m4a", "-y", *fast, "file:out.wav", "-loglevel", "error"])
    log = run(["-i", "file:song.m4a", "file:out.wav", "-vn", "-y", *fast, "-loglevel", "error"])
    assert b"Trailing" not in log

    for rest in [
        ["-movflags", "+frag_keyframe", "out.opus"],
        ["-vn", "-acodec", "copy", "-movflags", "+frag_keyframe", "out.m4a"],
        ["-movflags:a", "+faststart", "out.opus"],
        [*fast, *fast, "out.opus"],
        [*fast, "-shortest", "file:two words.opus"],
        [*fast, "-acodec", "unsupported", "file:two words.opus"],
        ["file:out.mp4", "-vn"],
        ["file:out.m4a", "-acodec", "libopus"],
        ["file:out.m4a", "-not_an_option", "123"],
        ["file:out.m4a", *fast],
        ["file:out.m4a", *tail, "-t", "1"],
        ["file:out.m4a", *tail, "two words.m4a"],
        ["-i", "file:song.m4a", "out.m4a", *tail],
    ]:
        run([*start, *rest], fallback=True)
    run(["-y", *fast, "-i", "file:song.m4a", "out.opus"], fallback=True)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        check(Path(sys.argv[1]).resolve(strict=True), Path(folder))
    print("Output option and argument handoff checks passed")
