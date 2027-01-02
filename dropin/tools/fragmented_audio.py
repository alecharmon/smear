#!/usr/bin/env python3
"""Decode the sound of fragmented MP4 recordings and compare it with FFmpeg."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from packet_audio import ff, samples, snr_db


def check(tool, root):
    env = dict(os.environ, SMEAR_SAY='1', SMEAR_USE='best')
    env.pop('FFREPORT', None)
    out, ref = root / 'out.wav', root / 'ref.wav'
    flat = root / 'flat.mp4'
    ff('-f', 'lavfi', '-i', 'testsrc2=s=160x96:r=25:d=6', '-f', 'lavfi', '-i',
       'aevalsrc=0.1*sin(6.283*(203*t+57*t*t))|0.2*sin(6.283*(731*t-36*t*t)):s=48000:d=6.01',
       '-c:v', 'libx264', '-g', '25', '-c:a', 'aac', flat)

    def run(src, *opts, native=True):
        args = ['-nostdin', '-v', 'error', '-y', '-i', src, *opts, out]
        out.unlink(missing_ok=True)
        p = subprocess.run([tool, *args], env=env, capture_output=True, timeout=60)
        assert p.returncode == 0, (src, opts, p.stderr)
        assert (b'done by smear: AAC to WAV' in p.stderr) == native, (src, opts, p.stderr)
        ff('-i', src, *opts, ref)
        x, y = samples(out), samples(ref)
        assert abs(len(x) - len(y)) <= int('-ar' in opts), (src, opts, len(x), len(y))
        snr = snr_db(x, y)
        assert snr > 40, (src, opts, snr)
        print(src.name, *opts, len(x), 'samples', round(snr, 1), 'dB')

    speech = ('-vn', '-ac', '1', '-ar', '16000')
    for name, flags, opts in [
            ('empty.mp4', 'frag_keyframe+empty_moov+default_base_moof', ()),
            ('first.mp4', 'frag_keyframe', ()),
            ('delay.mp4', 'frag_keyframe+empty_moov+delay_moov', ()),
            ('sound.m4a', 'empty_moov+default_base_moof', ('-vn', '-frag_duration', '500000'))]:
        src = root / name
        ff('-i', flat, *opts, '-c', 'copy', '-movflags', flags, src)
        run(src, '-vn')
        run(src, *speech)
        # Beside film without a delayed header the first packet of sound is
        # long, and a part of such sound is left to FFmpeg.
        run(src, '-vn', '-ss', '1.3', '-t', '2', native=name in ('delay.mp4', 'sound.m4a'))
    # A recording that was cut off in the middle of a fragment.
    whole = (root / 'empty.mp4').read_bytes()
    src = root / 'cut.mp4'
    src.write_bytes(whole[:len(whole) * 2 // 3])
    run(src, '-vn', native=False)


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder:
        check(os.path.abspath(sys.argv[1]), Path(folder))
