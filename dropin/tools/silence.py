"""Compare silence events with FFmpeg. Run silence.py ./build/smear."""
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile
import wave


def events(stderr):
    lines = []
    for line in stderr.splitlines():
        match = re.search(r"(?:channel: (\d+) \| )?silence_(start|end): (\S+)(?: \| silence_duration: (\S+))?", line)
        if match:
            channel, edge, at, duration = match.groups()
            lines.append((channel, edge, float(at), float(duration or 0)))
    return lines


def check(program, root):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SMEAR_") and k != "FFREPORT"}

    def run(tool, *args, **extra):
        return subprocess.run([tool, "-nostdin", "-nostats", "-hide_banner", *args],
                              cwd=root, env=dict(env, **extra), text=True, capture_output=True,
                              check=True, timeout=30).stderr

    # Different channels enter silence at different times. The last silence
    # spans a read boundary and ends at EOF.
    with wave.open(str(root / "talk.wav"), "wb") as output:
        output.setparams((2, 2, 48000, 0, "NONE", ""))
        for n, left, right in [(16000, 1400, 0), (8000, 0, -1400), (24000, 0, 0),
                               (1, -33, 32), (6857, 0, 45), (96001, 0, 0),
                               (30, 1200, 1000), (300000, 0, 0)]:
            output.writeframes(struct.pack("<hh", left, right) * n)
    run("ffmpeg", "-i", "talk.wav", "-c:a", "pcm_f32le", "float.wav")
    run("ffmpeg", "-i", "talk.wav", "-c:a", "vorbis", "-strict", "experimental", "talk.ogg")

    def compare(source, settings, native):
        args = ["-i", source, "-af", "silencedetect=" + settings, "-f", "null", "-"]
        reference = events(run("ffmpeg", *args))
        actual = run(program, *args, SMEAR_SAY="1")
        assert ("done by smear" if native else "ffmpeg does it") in actual, actual
        observed = events(actual)
        assert reference and len(observed) == len(reference), (observed, reference)
        for got, expected in zip(observed, reference):
            assert got[:2] == expected[:2], (got, expected)
            # Some versions print six significant digits. Others print six decimals.
            for a, b in zip(got[2:], expected[2:]):
                assert abs(a - b) <= 0.000006, (a, b)

    for settings in ["noise=-36dB:d=0.1", "0.001:0.02:1", "duration=0.5:mono=1"]:
        for source in ["talk.wav", "float.wav"]:
            compare(source, settings, True)
        compare("talk.ogg", settings, False)
    log = run(program, "-i", "talk.ogg", "-af", "silencedetect=d=0.1", "-f", "null", "-",
              SMEAR_USE="ours", SMEAR_SAY="1")
    assert "done by smear" in log and events(log), log


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        check(Path(sys.argv[1]).resolve(strict=True), Path(folder))
    print("Silence event and Vorbis routing checks passed")
