"""Check nonseekable WAV headers and samples. Run with build/smear as argument."""
import array
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import wave

ff = os.getenv("SMEAR_FFMPEG", "ffmpeg")
smear = Path(sys.argv[1]).resolve()


def run(program, *args, data=None):
    env = dict(os.environ, SMEAR_SAY="1", SMEAR_USE="ours")
    p = subprocess.run([program, "-v", "error", *args], input=data,
                       env=env, capture_output=True, timeout=30)
    assert p.returncode == 0, p.stderr
    if program == smear:
        assert b"done by smear" in p.stderr, p.stderr
    return p.stdout


def chunks(blob):
    assert blob[:16] == b"RIFF\xff\xff\xff\xffWAVEfmt "
    end = 20 + int.from_bytes(blob[16:20], "little")
    header = blob[20:end]
    # FFmpeg 6 wraps even mono float samples in WAVEFORMATEXTENSIBLE.
    # Check its valid bits, speaker mask and IEEE float GUID before comparing.
    if header[:2] == b"\xfe\xff" and header[24:26] == b"\x03\x00":
        assert header[16:] == bytes.fromhex("16002000040000000300000000001000800000aa00389b71")
        header = b"\x03\x00" + header[2:16] + b"\x00\x00"
    tags = b""
    if blob[end:end + 4] == b"LIST":
        size = int.from_bytes(blob[end + 4:end + 8], "little")
        tags = blob[end + 8:end + 8 + size]
        end += 8 + size + size % 2
    assert blob[end:end + 8] == b"data\xff\xff\xff\xff"
    return header, tags, blob[end + 8:]


with tempfile.TemporaryDirectory() as work:
    root = Path(work)
    src = root / "talk.wav"
    run(ff, "-f", "lavfi", "-i", "sine=r=48000", "-af", "atrim=end_sample=999",
        "-metadata", "title=here data hello", src)
    # No trailing tags or padding, even with an odd number of 24-bit samples.
    for codec, dest in (("s16le", "-"), ("s24le", "pipe:"), ("f32le", "pipe:1")):
        args = ("-i", src, "-c:a", "pcm_" + codec, "-f", "wav", dest)
        header, tags, samples = chunks(run(smear, *args))
        ref, _, pcm = chunks(run(ff, *args))
        assert header == ref and b"here data hello" in tags
        assert samples == pcm, (codec, len(samples), len(pcm))
    args = ("-i", "-", "-fflags", "+bitexact", "-map_metadata", "-1", "-f", "wav", "-")
    assert run(smear, *args, data=src.read_bytes()) == run(ff, *args, data=src.read_bytes())

    memo = root / "memo.m4a"
    run(ff, "-f", "lavfi", "-i", "sine=r=48000:d=2", "-c:a", "aac", memo)
    args = ("-i", memo, "-vn", "-ar", "16000", "-ac", "1", "-f", "wav", "-")
    header, _, samples = chunks(run(smear, *args))
    ref, _, pcm = chunks(run(ff, *args))
    dest = root / "memo.wav"
    run(smear, *args[:-1], dest)
    with wave.open(str(dest)) as f:
        assert (f.getframerate(), f.getnchannels(), f.getsampwidth()) == (16000, 1, 2)
        assert samples == f.readframes(f.getnframes())
    assert header == ref and 64000 <= len(samples) < 65000
    # Older FFmpeg resamplers can end one sample earlier.
    assert abs(len(samples) - len(pcm)) <= 2
    pairs = list(zip(array.array("h", pcm), array.array("h", samples)))
    assert sum(a * a for a, b in pairs) > 100000 * sum((a - b) ** 2 for a, b in pairs)

    # The texts of a FLAC file stand in the WAV once.
    flac = root / "song.flac"
    run(ff, "-f", "lavfi", "-i", "sine=r=48000:d=0.1", "-metadata", "title=Morning", "-metadata", "artist=Someone", flac)
    for extra in (), ("-af", "volume=0.5"), ("-ss", "0.05"):
        for program in (smear, ff):
            dest = root / "song.wav"
            run(program, "-y", "-i", flac, *extra, dest)
            blob = dest.read_bytes()
            assert blob.count(b"Morning") == blob.count(b"Someone") == 1, (program, extra, blob.count(b"Morning"))

    if os.name == "posix":
        # Close the reader before launch, so the first write always gets EPIPE.
        r, w = os.pipe()
        os.close(r)
        with os.fdopen(w, "wb") as sink:
            p = subprocess.run([smear, "-v", "error", "-i", src, "-c:a", "pcm_s24le",
                                "-f", "wav", "-"], stdout=sink, stderr=subprocess.PIPE, timeout=15)
        assert p.returncode == 224 and b"Broken pipe" in p.stderr and b"pcm_s24le" in p.stderr, p

    # An unsupported command must reach ffmpeg without a stray header on stdout.
    args = ["-v", "error", "-i", str(src), "-c:a", "pcm_u8", "-f", "wav", "-"]
    env = dict(os.environ, SMEAR_FFMPEG="/bin/echo")
    env.pop("SMEAR_USE", None)
    if Path("/bin/echo").exists():
        assert subprocess.check_output([smear, *args], env=env) == (" ".join(args) + "\n").encode()

print("WAV stdout checks passed")
