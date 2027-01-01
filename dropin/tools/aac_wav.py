#!/usr/bin/env python3
"""AAC-LC 5.1 downmix and explicit MP4 audio selection (#32, #34)."""
import argparse
from array import array
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import wave


def ff(*args):
    subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-y', *args], check=True)


def probe(path, *args):
    return json.loads(subprocess.check_output(['ffprobe', '-v', 'error', '-of', 'json', *args, path]))


def samples(path, rate, channels):
    with wave.open(str(path)) as f:
        assert (f.getframerate(), f.getnchannels(), f.getsampwidth()) == (rate, channels, 2)
        data = array('h', f.readframes(f.getnframes()))
        assert len(data) == channels * f.getnframes() > 0
    if sys.byteorder == 'big':
        data.byteswap()
    return data


def check(binary, root):
    other = root / 'other'
    other.write_text('#!/bin/sh\nprintf "%s\\0" "$@"\nexit 73\n')
    other.chmod(0o700)
    env = dict(os.environ, SMEAR_USE='ours', SMEAR_SAY='1', SMEAR_FFMPEG=str(other))
    env.pop('FFREPORT', None)
    out, ref = root / 'sound.wav', root / 'ref.wav'

    def native(src, args, rate, channels, stream=0, language=None, partial=False):
        cmd = ['-hide_banner', '-nostdin', '-y', '-i', src, *args]
        # For a partial last packet, let smear identify the installed FFmpeg's end convention.
        run_env = dict(env, SMEAR_FFMPEG=shutil.which('ffmpeg')) if partial else env
        run = subprocess.run([binary, *cmd, out], env=run_env, capture_output=True, text=True)
        assert run.returncode == 0 and 'done by smear: AAC to WAV' in run.stderr, run.stderr
        assert f'Stream #0:{stream} -> #0:0 (aac ' in run.stderr and not run.stdout, run.stderr
        if language:
            line, = [s for s in run.stderr.splitlines() if 'Audio: pcm_s16le' in s]
            assert f'#0:0({language})' in line and ('(default)' in line) == (language == 'eng'), line
        ff(*cmd, ref)
        got, want = [samples(p, rate, channels) for p in (out, ref)]
        assert len(got) == len(want), (src, args, len(got), len(want))
        power = sum(x*x for x in want)
        error = sum((x-y)**2 for x, y in zip(got, want))
        snr = 10 * math.log10(power / max(1, error))
        assert snr > 45, (src, args, snr)
        print(src.name, *args, len(got)//channels, 'frames, SNR %.1f dB' % snr)
        return got

    def handoff(src, *args, target='not made.wav'):
        dest = root / target
        before = set(root.iterdir())
        cmd = ['-nostdin', '-y', '-i', src, *args, dest]
        run = subprocess.run([binary, *cmd], env=env, capture_output=True)
        assert run.returncode == 73 and b'ffmpeg does it' in run.stderr, run.stderr
        assert b'done by smear' not in run.stderr and b'Stream mapping:' not in run.stderr, run.stderr
        assert run.stdout == b''.join(os.fsencode(x) + b'\0' for x in cmd)
        assert not dest.exists() and set(root.iterdir()) == before

    # FL FR FC LFE BL BR: each alone for half a second, then all together across
    # a decoder work boundary. 6.4 s is exactly 300 AAC frames at 48 kHz.
    six = root / 'six.m4a'
    tones = '|'.join(f'0.25*sin(2*PI*{hz}*t)*(between(t,{i/2},{(i+1)/2})+gte(t,3.2))'
                     for i, hz in enumerate((400, 600, 800, 80, 1000, 1200)))
    ff('-f', 'lavfi', '-i', f"aevalsrc='{tones}':s=48000:d=6.4:c=5.1", '-c:a', 'aac', '-b:a', '448k',
       '-metadata', 'title=Six speakers', six)
    # BS.775 gains normalized for integer output; no bass channel in the mix.
    mono = [[.2071, .2071, .2929, 0, .1464, .1464]]
    stereo = [[.4142, 0, .2929, 0, .2929, 0], [0, .4142, .2929, 0, 0, .2929]]
    down = ['-ac', '1', '-ar', '16000']
    for matrix, rate in [(stereo, 48000), (mono, 48000), (mono, 16000), (stereo, 16000)]:
        n = len(matrix)
        args = ['-ac', str(n)] + (['-ar', str(rate)] if rate != 48000 else [])
        data = native(six, args, rate, n)
        if args == down:
            speech = data
        assert len(data) == rate * n * 64 // 10
        for c, row in enumerate(matrix):
            for i, gain in enumerate(row):
                start = rate * i // 2 + rate // 10
                window = data[start*n+c:(start + rate*3//10)*n:n]
                level = math.sqrt(2 * sum(x*x for x in window) / len(window)) / 8192
                assert abs(level - gain) < .015, (rate, n, c, i, level, gain)
        for path in (out, ref):
            assert probe(path, '-show_format')['format']['tags']['title'] == 'Six speakers'

    # Keep both the packet bytes and edits of the single-track controls.
    a, b, two, video = [root / name for name in ('a.m4a', 'b.m4a', 'two.m4a', 'video.mp4')]
    for path, spec in [(a, '440:r=32000:d=2.56'), (b, '880:r=48000:d=3.2')]:
        ff('-f', 'lavfi', '-i', 'sine=' + spec, '-c:a', 'aac', path)
    ff('-i', a, '-i', b, '-map', '0:a', '-map', '1:a', '-c', 'copy',
       '-metadata:s:a:0', 'language=eng', '-metadata:s:a:1', 'language=fra',
       '-disposition:a:0', 'default', '-disposition:a:1', '0', two)
    ff('-f', 'lavfi', '-i', 'testsrc2=s=128x72:r=15:d=3.2', '-i', two, '-i', six,
       '-map', '0:v', '-map', '1:a', '-map', '2:a', '-c:v', 'libx264', '-c:a', 'copy', video)
    controls = [native(src, down, 16000, 1) for src in (a, b)]
    assert controls[0] != controls[1][:len(controls[0])]
    for src, offset in [(two, 0), (video, 1)]:
        for i, lang in enumerate(('eng', 'fra')):
            got = native(src, ['-map', f'0:a:{i}', *down], 16000, 1, i + offset, lang)
            assert got == controls[i]
        handoff(src)
        handoff(src, '-map', '0:a')
        handoff(src, '-map', '0:a:3')
        handoff(src, '-map', '0:a:0', '-map', '0:a:1')
    assert native(two, ['-map', '0:a:1'], 48000, 1, 1, 'fra') == native(b, [], 48000, 1)
    assert native(video, ['-map', '0:a:2', *down], 16000, 1, 3) == speech
    handoff(video, '-map', '0:v')
    handoff(two, '-map', '0:a:1', '-an')
    handoff(two, '-map', '0:a:1', '-map', '0:a:1')
    handoff(two, '-map', '0:a:1', '-c:a', 'pcm_s24le')
    handoff(six)
    handoff(six, '-ac', '3')
    handoff(six, '-ac', '2', '-c:a', 'pcm_f32le')
    handoff(six, '-ac', '1', target='out.mp3')

    partial = root / 'partial.m4a'
    ff('-f', 'lavfi', '-i', 'sine=440:r=48000:d=3', '-ac', '6', '-c:a', 'aac', partial)
    native(partial, down, 16000, 1, partial=True)
    # A broken first track is irrelevant when the second was selected.
    packet = probe(two, '-select_streams', 'a:0', '-show_entries', 'packet=pos')['packets'][1]
    broken = bytearray(two.read_bytes())
    broken[int(packet['pos'])] = 0xe0
    two.write_bytes(broken)
    assert native(two, ['-map', '0:a:1', *down], 16000, 1, 1, 'fra') == controls[1]
    handoff(two, '-map', '0:a:0', *down)
    # End the last packet before any element. A complete earlier stretch must not escape.
    packets = probe(six, '-show_entries', 'packet=pos')['packets']
    broken = bytearray(six.read_bytes())
    broken[int(packets[-1]['pos'])] = 0xe0
    six.write_bytes(broken)
    handoff(six, *down)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('binary', type=Path)
    with tempfile.TemporaryDirectory() as temp:
        check(parser.parse_args().binary.resolve(), Path(temp))
