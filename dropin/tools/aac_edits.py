#!/usr/bin/env python3
"""MP4 to MKV copy with AAC ending inside a packet (RazorCMV, #19)."""
import argparse
import json
import os
from pathlib import Path
import struct
import subprocess
import tempfile


def ff(*args):
    return subprocess.check_output(['ffmpeg', '-nostdin', '-v', 'error', '-y', *args])


def packets(path):
    data = subprocess.check_output(['ffprobe', '-v', 'error', '-show_packets', '-show_data_hash', 'sha256',
                                    '-show_entries', 'packet=stream_index,data_hash', '-of', 'json', path])
    rows = json.loads(data)['packets']
    return [[p['data_hash'] for p in rows if p['stream_index'] == i] for i in (0, 1)]


def video(path):
    return ff('-i', path, '-map', '0:v', '-fps_mode', 'passthrough', '-f', 'hash', '-')


def audio(path):
    # Older FFmpeg decodes the priming packet even with MKV CodecDelay.
    # Decode it for the overlap, but measure only frames at or after PTS 0.
    return ff('-copyts', '-i', path, '-map', '0:a', '-af', r'aselect=gte(pts\,0)', '-f', 'f32le', '-')


def check(binary, root, rate, samples, scale, exact_header):
    src, out, ref = (root / name for name in ('in.mp4', 'out.mkv', 'ref.mkv'))
    ff('-f', 'lavfi', '-i', 'testsrc2=s=160x96:r=30:d=2', '-f', 'lavfi', '-i', f'sine=440:r={rate}:d=3',
       '-af', f'atrim=end_sample={samples}', '-c:v', 'libx264', '-c:a', 'aac', '-movie_timescale', str(scale), src)
    data = bytearray(src.read_bytes())
    # In this generated file audio is the last trak, moov follows mdat,
    # and elst/mdhd use version 0. Keep offsets, packet counts and bytes.
    stts, mdhd, elst = (data.rindex(k) for k in (b'stts', b'mdhd', b'elst'))
    count = 1 + (samples + 1023) // 1024
    runs, n, step = struct.unpack_from('>III', data, stts + 8)
    assert struct.unpack_from('>I', data, data.rindex(b'mvhd') + 16) == (scale,)
    assert struct.unpack_from('>I', data, elst + 16) == (1024,)
    assert step == 1024 and struct.unpack_from('>I', data, mdhd + 16) == (rate,)
    assert struct.unpack_from('>II', data, elst + 4) == (0, 1)
    if runs == 2:  # FFmpeg 6.1 shortens the last stts entry.
        assert n == count - 1 and struct.unpack_from('>I', data, stts + 20) == (1,)
        struct.pack_into('>I', data, stts + 24, 1024)
    else:
        assert runs == 1 and n == count
    struct.pack_into('>I', data, mdhd + 20, samples + 1024 if exact_header else count * 1024)
    struct.pack_into('>I', data, elst + 12, samples * scale // rate)
    src.write_bytes(data)

    args = ['-nostdin', '-v', 'error', '-y', '-i', src, '-c', 'copy', out]
    other = root / 'other'
    other.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\nexit 73\n')
    other.chmod(0o700)
    env = dict(os.environ, SMEAR_SAY='1', SMEAR_USE='best', SMEAR_FFMPEG=str(other))
    env.pop('FFREPORT', None)

    def copy():
        return subprocess.run([binary, *args], env=env, capture_output=True)

    result = copy()
    assert result.returncode == 0 and b'done by smear: copied' in result.stderr, result.stderr
    ff('-i', src, '-c', 'copy', ref)
    streams = packets(src)
    assert len(streams[1]) == count and streams == packets(out) == packets(ref)
    # Every stts entry in this fixture is 1024 samples. The edit trims
    # playback through DiscardPadding. It must leave BlockDuration intact.
    timing = json.loads(subprocess.check_output([
        'ffprobe', '-v', 'error', '-select_streams', 'a', '-show_entries',
        'packet=pts,duration:stream=time_base', '-of', 'json', out]))
    assert timing['streams'][0]['time_base'] == '1/1000'
    assert timing['packets'][-1]['duration'] == (1024 * 1000 + rate // 2) // rate
    assert [row['pts'] for row in timing['packets']] == [
        round((i - 1) * 1024 * 1000 / rate) for i in range(count)]
    assert video(src) == video(out) == video(ref)
    pcm = audio(out)
    assert len(pcm) == samples * 4, (rate, scale, samples, len(pcm)//4)
    # Compare against the actual encoded samples, even if a demuxer
    # applies the rounded movie edit instead of the exact media duration.
    raw = ff('-ignore_editlist', '1', '-i', src, '-map', '0:a', '-f', 'f32le', '-')
    assert pcm == raw[1024 * 4:1024 * 4 + len(pcm)]
    if scale == rate:
        assert pcm == audio(src)[:len(pcm)]
        # Legacy muxers keep whole packets including priming; modern
        # muxers apply CodecDelay and DiscardPadding.
        assert audio(ref) in (raw, pcm)
    out.unlink()

    # Dropping a whole packet, a non-priming start, a rate change,
    # missing timestamps and an irregular interior packet all need handoff.
    for offset, value in [(elst + 12, (count - 2) * 1024 * scale // rate),
                          (elst + 16, 512), (elst + 20, 0), (stts + 12, n - 1), (stts + 16, 1023)]:
        bad = data.copy()
        struct.pack_into('>I', bad, offset, value)
        src.write_bytes(bad)
        result = copy()
        assert result.returncode == 73 and b'ffmpeg does it' in result.stderr and not out.exists()
        assert result.stdout.splitlines() == [os.fsencode(arg) for arg in args]


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('binary', type=Path)
    binary = parser.parse_args().binary.resolve()
    with tempfile.TemporaryDirectory() as temp:
        for case in [(48000, 96000, 48000, False), (44100, 88200, 44100, False),
                     (48000, 96000, 1000, False), (44100, 88226, 1000, True)]:
            check(binary, Path(temp), *case)
            print('passed:', *case)
