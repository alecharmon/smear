#!/usr/bin/env python3
"""WAV extraction from synthetic Matroska, WebM and transport streams (#22)."""
from array import array
import json
import math
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import wave


def ff(*args):
    subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-y', *args], check=True)


def probe(path, fields, *opts):
    return json.loads(subprocess.check_output(
        ['ffprobe', '-v', 'error', *opts, '-show_entries', fields, '-of', 'json', path]))


def packets(path):
    return probe(path, 'packet=pts,pos,size:packet_side_data=skip_samples,discard_padding',
                 '-select_streams', 'a:0')['packets']


def aac_samples(rows):
    # The demuxer's first-packet skip, not a negative PTS or the stream's
    # initial_padding, tells us whether this decoder drops AAC priming.
    skip = rows[0].get('side_data_list', [{}])[0].get('skip_samples', 0)
    cut = rows[-1].get('side_data_list', [{}])[0].get('discard_padding', 0)
    return len(rows)*1024 - skip - cut


def samples(path):
    with wave.open(str(path)) as w:
        assert w.getsampwidth() == 2
        data = array('h', w.readframes(w.getnframes()))
        if sys.byteorder != 'little':
            data.byteswap()
        return data


def snr_db(x, y):
    error = sum((i-j)**2 for i, j in zip(x, y))
    return 10 * math.log10(sum(i*i for i in y) / max(1, error))


def check(tool, root):
    other = root / 'other'
    calls = root / 'calls'
    # Give the stand-in the same AAC priming convention as the installation.
    # Without a version marker, it always selects the modern default.
    installed = shutil.which('ffmpeg')
    version = subprocess.check_output([installed, '-version'], text=True).split()[2]
    other.write_text(f'#!/bin/sh\n# FFmpeg version {version}\necho called >> "$CALLS"\nprintf "%s\\n" "$@"\nexit 73\n')
    other.chmod(0o700)
    env = dict(os.environ, SMEAR_SAY='1', SMEAR_USE='best', SMEAR_FFMPEG=str(other), CALLS=str(calls))
    env.pop('FFREPORT', None)
    out, ref = root / 'out.wav', root / 'ref.wav'

    def run(src, *opts, verbose=False, native=True, decoder=(), before=()):
        args = ['-nostdin', '-y', *(['-hide_banner'] if verbose else ['-v', 'error']),
                *before, '-i', src, *opts, out]
        calls.unlink(missing_ok=True)
        out.unlink(missing_ok=True)
        if not native and not verbose:
            out.write_bytes(b'original')
        p = subprocess.run([tool, *args], env=env, capture_output=True, timeout=30)
        assert not list(root.glob('.*smear*')), src
        if not native:
            assert p.returncode == 73 and b'ffmpeg does it' in p.stderr, (src, opts, p.stderr)
            assert b'unexpectedly' not in p.stderr and b'Stream mapping:' not in p.stderr, p.stderr
            assert p.stdout.splitlines() == list(map(os.fsencode, args))
            assert calls.read_text().splitlines() == ['called']
            if verbose:
                assert not out.exists()
            else:
                assert out.read_bytes() == b'original'
            return
        assert p.returncode == 0 and not p.stdout and not calls.exists(), (src, p.stderr)
        codec = 'Opus' if src.suffix == '.webm' or src.name.startswith(('libopus', 'again')) else 'AAC'
        done = f'done by smear: {codec} to WAV'.encode()
        assert done in p.stderr, p.stderr
        # Also check the actual executable's version detection.
        result = out.read_bytes()
        out.unlink()
        real = subprocess.run([tool, *args], env=dict(env, SMEAR_FFMPEG=installed),
                              capture_output=True, timeout=30)
        assert real.returncode == 0 and not real.stdout and b'ffmpeg does it' not in real.stderr, real.stderr
        assert done in real.stderr, real.stderr
        assert out.read_bytes() == result, (src, opts)
        ff(*decoder, '-i', src, *opts, ref)
        fields = 'stream=codec_name,channels,sample_rate,duration_ts,time_base:stream_disposition:format_tags'
        actual, expected = (probe(path, fields) for path in (out, ref))
        a, = actual['streams']
        b, = expected['streams']
        frames = a.pop('duration_ts')
        want = b.pop('duration_ts')
        assert a == b and a['codec_name'] == 'pcm_s16le', (a, b)
        for data in (actual, expected):
            data['format'].get('tags', {}).pop('encoder', None)
        assert actual['format'].get('tags', {}) == expected['format'].get('tags', {}), (actual, expected)
        speech = '-ar' in opts
        assert abs(frames - want) <= int(speech), (src, frames, want)
        if speech:
            assert (a['sample_rate'], a['channels']) == ('16000', 1)
        # Compare at zero lag, including the first and last packets. A shifted
        # channel or a one-sample slip in either chirp costs many dB.
        x, y = samples(out), samples(ref)
        assert len(x) == frames * a['channels'] and len(y) == want * b['channels']
        snr = snr_db(x, y)
        assert snr > 40, (src, opts, snr)
        # A long middle must not hide errors at either trim. Keep the same
        # sample offsets even if resampling produced one extra sample.
        edge = min(len(x), len(y), 8192 * a['channels'])
        for start in (0, min(len(x), len(y)) - edge):
            local = snr_db(x[start:start+edge], y[start:start+edge])
            assert local > 40, (src, opts, start, local)
        if verbose:
            start = probe(src, 'format=start_time')['format']['start_time']
            marker = f'start: {start},'.encode()
            assert marker in p.stderr and marker in real.stderr, (src, start, p.stderr, real.stderr)
            stream = 1 if 'video' in src.name else 0
            assert f'Stream #0:{stream} -> #0:0'.encode() in p.stderr, p.stderr
            output = p.stderr.split(b'Output #0, wav')[1]
            if src.suffix != '.ts':
                assert b'INAM' in output and b'IART' in output and b'Commentary' in output
                assert b'(fra)' in output and b'(default)' in output
        print(src.name, frames, 'samples', round(snr, 1), 'dB')
        return frames

    speech = ('-vn', '-ac', '1', '-ar', '16000')
    for codec, ext in [('aac', 'mkv'), ('libopus', 'mkv'), ('libopus', 'webm'), ('aac', 'ts')]:
        for video in (False, True):
            name = codec + ('-video' if video else '-mono')
            src = root / f'{name}.{ext}'
            rate = 48000 if video or codec == 'libopus' else 44100
            picture = ['-f', 'lavfi', '-i', 'testsrc2=s=160x96:r=25:d=2.04'] if video else []
            encoder = ['-c:v', 'libx264'] if ext != 'webm' else [
                '-c:v', 'libvpx-vp9', '-threads', '2', '-deadline', 'realtime']
            sound = '0.1*sin(6.283*(203*t+57*t*t))'
            if video:
                sound += '|0.2*sin(6.283*(731*t-66*t*t))'
            ff(*picture, '-f', 'lavfi', '-i', f'aevalsrc={sound}:s={rate}:d=2.017',
               *(encoder if video else []), '-metadata', 'title=Test', '-metadata', 'artist=Artist',
               '-metadata:s:a', 'language=fra', '-metadata:s:a', 'title=Commentary',
               '-disposition:a:0', 'default', '-c:a', codec, src)
            frames = run(src, verbose=True)
            run(src, *speech)
            run(src, '-map', '0:1' if video else '0:a:0', '-c:a', 'pcm_s16le')
            rows = packets(src)
            if codec == 'libopus':
                head = src.read_bytes().index(b'OpusHead')
                skip, = struct.unpack_from('<H', src.read_bytes(), head + 10)
                cut = rows[-1]['side_data_list'][0]['discard_padding']
                assert skip > 0 and cut > 0 and len(rows)*960 - skip - cut == frames == 96816
            else:
                assert frames == aac_samples(rows)
            bad = root / ('cut.' + ext)
            bad.write_bytes(src.read_bytes()[:-19])
            run(bad, *speech, native=False)
            if video:
                run(src, '-map', '0:0', native=False)
                run(src, '-ss', '0.1', native=False)
                bad = root / ('multiple.' + ext)
                ff('-i', src, '-map', '0', '-map', '0:a', '-c', 'copy', bad)
                run(bad, *speech, native=False)

    # An audio PID can precede the video PID in the program map. Check
    # both the verbose stream numbers and the output of an explicit map.
    first = root / 'audio-first.ts'
    ff('-i', root / 'aac-video.ts', '-map', '0:a', '-map', '0:v', '-c', 'copy', first)
    run(first, '-map', '0:0', *speech, verbose=True)
    run(first, '-map', '0:1', native=False)
    run(first, before=('-sseof', '-1'), native=False)

    # Exercise multiple decoder work units, and a final AAC packet with
    # explicit DiscardPadding even on legacy FFmpeg installations.
    movie, padded = root / 'av.mp4', root / 'padded.mkv'
    ff('-f', 'lavfi', '-i', 'testsrc2=s=160x96:r=25:d=6', '-f', 'lavfi', '-i', 'sine=r=48000:d=6.125',
       '-c:v', 'libx264', '-c:a', 'aac', movie)
    # Use the standalone muxer: legacy muxing omits both trims.
    subprocess.run([tool, '-v', 'error', '-i', movie, '-c', 'copy', padded], check=True,
                   env=dict(env, SMEAR_FFMPEG=str(root / 'absent')))
    rows = packets(padded)
    cut = rows[-1]['side_data_list'][0]['discard_padding']
    assert cut and run(padded) == aac_samples(rows)
    run(padded, *speech)

    # Change just the four-byte CodecDelay in this muxer's track entry.
    # Zero retains the priming packet but must still trim the last one.
    data = bytearray(padded.read_bytes())
    at = data.index(b'\x56\xaa\x84', data.index(b'A_AAC')) + 3
    plain = root / 'delay.mkv'
    struct.pack_into('>I', data, at, 0)
    plain.write_bytes(data)
    assert run(plain) == len(rows)*1024 - cut
    struct.pack_into('>I', data, at, round(512 * 1_000_000_000 / 48000))
    plain.write_bytes(data)
    run(plain, *speech, native=False)  # unsupported partial priming

    # A speech encoder may signal the original 16 kHz rate in both headers.
    # SILK synthesis differs between FFmpeg's decoder and the RFC reference;
    # use FFmpeg's libopus decoder as the PCM reference for this case.
    voice = root / 'voice.webm'
    ff('-f', 'lavfi', '-i', 'sine=r=16000:d=1.5', '-c:a', 'libopus', '-b:a', '16k',
       '-application', 'voip', voice)
    assert run(voice, decoder=('-c:a', 'libopus')) == 72000
    run(voice, *speech, decoder=('-c:a', 'libopus'))
    ff('-f', 'lavfi', '-i', 'sine=r=48000:d=0.005', '-c:a', 'libopus', voice)
    run(voice, *speech, native=False)  # pre-skip and padding in one packet

    # Re-encoding the issue's AAC produces Opus PTS that can wobble by 1 ms.
    src = root / 'aac-video.mkv'
    again = root / 'again.mkv'
    ff('-i', src, '-c:v', 'copy', '-c:a', 'libopus', again)
    run(again, *speech)
    bad = root / 'bad.mkv'
    data = bytearray(src.read_bytes())
    data[int(packets(src)[4]['pos']) + 8] ^= 0x80
    bad.write_bytes(data)
    run(bad, *speech, native=False, verbose=True)

    src = root / 'libopus-mono.webm'
    original = src.read_bytes()
    bad = root / 'bad.webm'
    pos = int(packets(src)[5]['pos'])  # Block starts with one-byte TrackNumber.
    for offset, value in [(pos+1, b'\x01\x00'), (pos+4, b'\xff\x00'),
                          (original.index(b'OpusHead')+10, b'\x00\x00'),
                          (original.rindex(b'\x75\xa2')+3, b'\xff')]:
        data = bytearray(original)
        data[offset:offset+len(value)] = value
        bad.write_bytes(data)
        run(bad, *speech, native=False)
    run(src, '-af', 'areverse', native=False)
    run(src, '-map', '0:a', '-map', '0:a', native=False)

    for ext in ('mkv', 'ts'):
        gap = root / ('gap.' + ext)
        ff('-f', 'lavfi', '-i', 'sine=r=48000:d=2', '-af', r'aselect=not(between(t\,0.5\,0.8))',
           '-c:a', 'aac', gap)
        run(gap, *speech, native=False)

    src = root / 'aac-mono.ts'
    bad = root / 'bad.ts'
    original = src.read_bytes()
    starts = [int(p['pos']) for p in packets(src) if 'pos' in p]
    at = starts[1]
    pes = at + (5 + original[at+4] if original[at+3] & 32 else 4)
    assert original[pes:pes+4] == b'\0\0\1\xc0'
    # Counter, transport error indicator, PTS, PES length, ADTS and payload.
    for offset, mask in [(at+3, 1), (at+1, 128), (pes+12, 64), (pes+5, 1), (pes+14, 1), (pes+21, 0xe0)]:
        data = bytearray(original)
        data[offset] ^= mask
        bad.write_bytes(data)
        run(bad, *speech, native=False, verbose=True)
    bad.write_bytes(original[:at] + original[at+188:])
    run(bad, *speech, native=False)


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder:
        check(Path(sys.argv[1]).resolve(), Path(folder))
