#!/usr/bin/env python3
"""AAC tracks in MP4 and M4A encoded directly to FLAC (#1)."""
import argparse
import array
import json
import math
import os
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path


def ff(*args):
    subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-y', *args], check=True)


def probe(path, *args):
    return json.loads(subprocess.check_output(
        ['ffprobe', '-v', 'error', '-of', 'json', *args, str(path)]))


def shape(path):
    data = probe(path, '-show_entries',
                 'stream=codec_type,codec_name,sample_fmt,sample_rate,channels,channel_layout,'
                 'bits_per_raw_sample,time_base,start_time,duration_ts:format=duration,format_name')
    streams = data['streams']
    assert len(streams) == 1 and streams[0]['codec_type'] == 'audio', streams
    stream = streams[0]
    assert stream['codec_name'] == 'flac' and stream['sample_fmt'] == 's32'
    assert stream['bits_per_raw_sample'] == '24', stream
    fields = ('codec_name', 'codec_type', 'sample_fmt', 'sample_rate', 'channels',
              'channel_layout', 'bits_per_raw_sample', 'time_base', 'start_time', 'duration_ts')
    return {k: stream.get(k) for k in fields}, data['format']['format_name'], float(data['format']['duration'])


def decode24(path):
    raw = subprocess.check_output(
        ['ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-i', str(path),
         '-map', '0:a:0', '-f', 's24le', '-'])
    assert len(raw) % 3 == 0
    out = array.array('i')
    for at in range(0, len(raw), 3):
        out.append(int.from_bytes(raw[at:at + 3], 'little', signed=True))
    return out


def wav_float(path):
    data = Path(path).read_bytes()
    assert data[:4] == b'RIFF' and data[8:12] == b'WAVE'
    at, fmt, body = 12, None, None
    while at + 8 <= len(data):
        name = data[at:at + 4]
        size = struct.unpack_from('<I', data, at + 4)[0]
        start = at + 8
        if name == b'fmt ':
            tag, channels, rate, _, align, bits = struct.unpack_from('<HHIIHH', data, start)
            if tag == 0xFFFE:
                tag = struct.unpack_from('<H', data, start + 24)[0]
            assert tag == 3 and bits == 32, (tag, bits)
            fmt = (channels, rate, align)
        elif name == b'data':
            body = data[start:start + size]
            break
        at = start + size + (size & 1)
    assert fmt and body is not None
    channels, rate, align = fmt
    assert align == channels * 4 and len(body) % align == 0
    samples = array.array('f')
    samples.frombytes(body)
    if sys.byteorder == 'big':
        samples.byteswap()
    return samples, channels, rate


def quantize24(samples):
    out = array.array('i')
    for x in samples:
        v = math.floor(float(x) * 8388608.0 + 0.5)
        if v < -8388608:
            v = -8388608
        elif v > 8388607:
            v = 8388607
        out.append(v)
    return out


def compare_samples(got, want):
    assert len(got) == len(want), (len(got), len(want))
    power = error = peak = 0
    for x, y in zip(got, want):
        d = x - y
        power += y * y
        error += d * d
        peak = max(peak, abs(d))
    snr = math.inf if error == 0 else 10 * math.log10(power / error)
    return snr, peak


def check(tool, root):
    other = root / 'other'
    calls = root / 'calls'
    other.write_text('#!/bin/sh\nprintf "%s\\0" "$@" > "$CALLS"\nprintf "%s\\0" "$@"\nexit 73\n')
    other.chmod(0o700)
    env = dict(os.environ, SMEAR_USE='ours', SMEAR_SAY='1', SMEAR_FFMPEG=str(other), CALLS=str(calls))
    env.pop('FFREPORT', None)

    def run(args, run_env=env):
        return subprocess.run([tool, *args], env=run_env, capture_output=True, timeout=60)

    def native_file(name, src, opts):
        dest = root / f'{name}.flac'
        calls.unlink(missing_ok=True)
        dest.unlink(missing_ok=True)
        args = ['-hide_banner', '-nostdin', '-y', '-i', str(src), *opts, str(dest)]
        result = run(args)
        assert result.returncode == 0 and not result.stdout, (name, result.stderr)
        assert b'done by smear: AAC to FLAC' in result.stderr and b'ffmpeg does it' not in result.stderr, result.stderr
        assert not calls.exists(), name
        return dest, result.stderr

    def fallback(name, src, opts, target):
        dest = root / target
        calls.unlink(missing_ok=True)
        dest.unlink(missing_ok=True)
        args = ['-hide_banner', '-nostdin', '-y', '-i', str(src), *opts, str(dest)]
        result = run(args)
        assert result.returncode == 73, (name, result.returncode, result.stderr)
        assert b'ffmpeg does it' in result.stderr and b'done by smear' not in result.stderr, result.stderr
        expected = b''.join(os.fsencode(x) + b'\0' for x in args)
        assert result.stdout == expected and calls.read_bytes() == expected, name
        assert not dest.exists()
        print('fallback', name)

    def check_native(name, src, opts, stream_index):
        out, stderr = native_file(name, src, opts)
        ref = root / f'{name}-ff.flac'
        ff('-i', str(src), *opts, str(ref))
        got_shape, got_format, got_duration = shape(out)
        want_shape, want_format, want_duration = shape(ref)
        assert got_shape == want_shape and got_format == want_format, (got_shape, want_shape)
        assert abs(got_duration - want_duration) < 1e-6, (got_duration, want_duration)
        assert f'Stream #0:{stream_index} -> #0:0 (aac '.encode() in stderr, stderr
        got = decode24(out)
        want = decode24(ref)
        channels = int(got_shape['channels'])
        assert len(got) == len(want), (len(got), len(want))
        assert len(got) % channels == 0
        if got_shape['duration_ts'] is not None:
            assert len(got) // channels == int(got_shape['duration_ts']), (len(got), got_shape)
        snr, peak = compare_samples(got, want)
        # The native AAC decoder and FFmpeg's differ in their last floating point bits.
        assert snr > 90 and peak <= 4, (name, snr, peak)
        # Check the first and last packets too, where priming and padding are trimmed.
        edge = min(4096 * channels, len(got))
        for at in (0, len(got) - edge):
            edge_snr, edge_peak = compare_samples(got[at:at + edge], want[at:at + edge])
            assert edge_snr > 90 and edge_peak <= 4, (name, at, edge_snr, edge_peak)
        # Lossless: the FLAC samples are exactly one 24-bit rounding of smear's own float decode.
        reference = root / f'{name}-native.wav'
        calls.unlink(missing_ok=True)
        args = ['-hide_banner', '-nostdin', '-y', '-i', str(src), *opts, '-c:a', 'pcm_f32le', str(reference)]
        result = run(args)
        assert result.returncode == 0 and not result.stdout, (name, result.stderr)
        assert b'done by smear: AAC to WAV' in result.stderr and b'ffmpeg does it' not in result.stderr, result.stderr
        assert not calls.exists(), name
        floats, ref_channels, ref_rate = wav_float(reference)
        assert ref_channels == channels and ref_rate == int(got_shape['sample_rate']), (ref_channels, ref_rate)
        assert len(floats) == len(got)
        assert got == quantize24(floats), name
        print(name, *opts, len(got) // channels, 'frames,', got_shape['sample_rate'], 'Hz,',
              channels, 'channels, FFmpeg SNR %.1f dB, peak %d LSB24, exact native decode' % (snr, peak))
        return out

    # Stereo AAC-LC with priming and padding in an M4A and in a movie.
    song = root / 'song.m4a'
    ff('-f', 'lavfi', '-i',
       "aevalsrc='0.25*sin(2*PI*440*t)|0.2*sin(2*PI*660*t)':s=48000:d=2.617:c=stereo",
       '-c:a', 'aac', '-b:a', '128k', '-metadata', 'title=Direct FLAC', '-metadata', 'artist=Smear', song)
    film = root / 'film.mp4'
    ff('-f', 'lavfi', '-i', 'testsrc2=s=128x72:r=15:d=2.617', '-i', song,
       '-map', '0:v', '-map', '1:a', '-c:v', 'libx264', '-preset', 'veryfast',
       '-pix_fmt', 'yuv420p', '-c:a', 'copy', film)
    check_native('song', song, [], 0)
    check_native('film', film, ['-vn'], 1)
    # Without -vn the picture would be a stream in the output; it must stay with FFmpeg.
    fallback('film-no-vn', film, [], 'film-no-vn.flac')

    # Two sound tracks with different rates, layouts and lengths; select either one.
    a = root / 'a.m4a'
    b = root / 'b.m4a'
    ff('-f', 'lavfi', '-i', 'sine=330:r=44100:d=1.234', '-c:a', 'aac', '-b:a', '64k', a)
    ff('-f', 'lavfi', '-i',
       "aevalsrc='0.3*sin(2*PI*880*t)|0.1*sin(2*PI*1320*t)':s=48000:d=1.789:c=stereo",
       '-c:a', 'aac', '-b:a', '96k', b)
    two = root / 'two.m4a'
    ff('-i', str(a), '-i', str(b), '-map', '0:a', '-map', '1:a', '-c', 'copy', str(two))
    video = root / 'two.mp4'
    ff('-f', 'lavfi', '-i', 'testsrc2=s=128x72:r=15:d=1.9', '-i', str(two),
       '-map', '0:v', '-map', '1:a', '-c:v', 'libx264',
       '-preset', 'veryfast', '-pix_fmt', 'yuv420p', '-c:a', 'copy', str(video))
    first = check_native('map-first', two, ['-map', '0:a:0'], 0)
    second = check_native('map-second', two, ['-map', '0:a:1'], 1)
    assert shape(first)[0]['sample_rate'] == '44100' and shape(second)[0]['sample_rate'] == '48000'
    check_native('video-map-first', video, ['-vn', '-map', '0:a:0'], 1)
    check_native('video-map-second', video, ['-map', '0:a:1'], 2)
    fallback('two-no-map', two, [], 'two-no-map.flac')
    fallback('two-all-audio', two, ['-map', '0:a'], 'two-all.flac')
    fallback('video-map-picture', video, ['-map', '0:v'], 'video-picture.flac')
    fallback('ac3-24bit-wav', song, ['-c:a', 'pcm_s24le'], 'song-24.wav')
    fallback('audio-filter', song, ['-af', 'areverse'], 'song-filter.flac')

    # The first track is AC3 and the second AAC. Mapping the AAC track is native; mapping AC3 falls back.
    mixed = root / 'mixed.m4a'
    ff('-f', 'lavfi', '-i', 'sine=220:r=48000:d=1.2', '-f', 'lavfi', '-i', 'sine=550:r=44100:d=1.2',
       '-map', '0:a', '-map', '1:a', '-c:a:0', 'ac3', '-c:a:1', 'aac', str(mixed))
    check_native('mixed-aac', mixed, ['-map', '0:a:1'], 1)
    fallback('mixed-ac3', mixed, ['-map', '0:a:0'], 'mixed-ac3.flac')

    # Native work needs no FFmpeg on PATH, in either default mode or SMEAR_USE=ours.
    empty = root / 'empty'
    empty.mkdir()
    isolated = {k: v for k, v in env.items() if k != 'SMEAR_FFMPEG'}
    isolated.pop('CALLS', None)
    isolated['PATH'] = str(empty)
    for mode, src, opts in [('ours', song, []), ('best', film, ['-vn'])]:
        out = root / f'no-ffmpeg-{mode}.flac'
        out.unlink(missing_ok=True)
        args = ['-hide_banner', '-nostdin', '-y', '-i', str(src), *opts, str(out)]
        result = run(args, dict(isolated, SMEAR_USE=mode))
        assert result.returncode == 0 and not result.stdout, (mode, result.stderr)
        assert b'done by smear: AAC to FLAC' in result.stderr, result.stderr
        assert shape(out)[0]['codec_name'] == 'flac'
        print('no-ffmpeg', mode, src.name)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('binary', type=Path)
    with tempfile.TemporaryDirectory() as temp:
        check(parser.parse_args().binary.resolve(), Path(temp))
