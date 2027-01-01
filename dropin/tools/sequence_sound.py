#!/usr/bin/env python3
"""Compare numbered PNG + PCM WAV to FFmpeg, including handoff. Run sequence_sound.py SMEAR."""
from array import array
from fractions import Fraction
import json
import math
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile


def run(*args, env=None, status=0):
    p = subprocess.run(args, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
    assert p.returncode == status, (args, p.returncode, p.stderr[-1200:])
    return p


def ff(*args):
    return run('ffmpeg', '-v', 'error', '-xerror', '-y', *args).stdout


def probe(path):
    return json.loads(run('ffprobe', '-v', 'error', '-show_streams', '-show_format',
                          '-show_packets', '-of', 'json', path).stdout)


def check_movie(path, fps, frames, rate, channels, samples):
    data = probe(path)
    v, a = data['streams']
    assert (v['codec_name'], v['codec_tag_string'], v['pix_fmt']) == ('h264', 'avc1', 'yuv420p')
    assert (a['codec_name'], a['codec_tag_string'], a['profile']) == ('aac', 'mp4a', 'LC')
    assert (a['channels'], a['channel_layout']) == (channels, 'mono' if channels == 1 else 'stereo')
    assert int(a['sample_rate']) == rate and Fraction(a['time_base']) == Fraction(1, rate)
    assert v['start_pts'] == a['start_pts'] == 0 and Fraction(v['avg_frame_rate']) == fps
    assert all(s['disposition']['default'] and not s['disposition']['attached_pic'] for s in (v, a))
    assert 'title' not in data['format']['tags']
    video, audio = ([p for p in data['packets'] if p['stream_index'] == k] for k in (0, 1))
    assert len(video) == int(v['nb_frames']) == frames
    if frames > fps:
        assert int(audio[0]['pos']) < int(video[-1]['pos'])
    assert sorted(p['pts'] * Fraction(v['time_base']) for p in video) == [i / fps for i in range(frames)]
    assert len(audio) == int(a['nb_frames']) == 1 + (samples + 1023) // 1024
    assert [p['pts'] for p in audio] == list(range(-1024, samples, 1024))
    assert audio[0]['side_data_list'][0]['skip_samples'] == 1024
    assert a['duration_ts'] == samples
    assert v['duration_ts'] * Fraction(v['time_base']) == frames / fps
    assert abs(float(data['format']['duration']) - max(frames / fps, samples / rate)) <= 1e-6
    assert all(p['duration'] == 1024 for p in audio[:-1])
    # The last AAC packet may have a short duration or keep all 1024
    # samples and signal the unused suffix through Skip Samples side data.
    last = audio[-1]
    end = last['pts'] + last['duration']
    discard = sum(item.get('discard_padding', 0) for item in last.get('side_data_list', []))
    if end != samples:
        assert last['duration'] == 1024 and 0 < discard < 1024 and end - discard == samples, last
    elif discard:
        assert discard == 1024 - last['duration'], last


def pcm(path):
    return array('f', ff('-i', path, '-map', '0:a', '-f', 'f32le', '-'))


def quality(wav, channels, samples):
    original = pcm(wav)
    assert len(original) == samples * channels
    pictures = []
    for path in ('ref.mp4', 'out.mp4'):
        decoded = pcm(path)
        # Older decoders return a full final AAC frame even for a short packet.
        assert len(decoded) in (samples * channels, ((samples + 1023) // 1024) * 1024 * channels)
        for c in range(channels):
            signal = original[c::channels]
            error = sum((x - y)**2 for x, y in zip(signal, decoded[c::channels]))
            assert error < sum(x*x for x in signal) * 0.05, (path, c, error)
        pictures.append(ff('-i', path, '-map', '0:v', '-fps_mode', 'passthrough',
                           '-pix_fmt', 'yuv420p', '-f', 'rawvideo', '-'))
    assert len(pictures[0]) == len(pictures[1]) > 0
    mse = sum((a - b)**2 for a, b in zip(*(p[::17] for p in pictures))) / len(pictures[0][::17])
    assert mse < 255**2 / 1000, mse  # at least 30 dB relative to libx264


def check(binary):
    other = Path('fallback')
    other.write_text('#!/bin/sh\n# --enable-libx264\nprintf "%s\\0" "$@"\nexit 73\n')
    other.chmod(0o700)
    env = {k: v for k, v in os.environ.items() if not k.startswith('SMEAR_') and k != 'FFREPORT'}
    env.update(SMEAR_FFMPEG=str(other.resolve()), SMEAR_SAY='1', SMEAR_USE='ours')
    ff('-f', 'lavfi', '-i', 'testsrc2=s=640x360:r=25:d=1', 'q%03d.png')
    ff('-f', 'lavfi', '-i', 'sine=440:d=1:r=48000', 'w16.wav')
    ff('-f', 'lavfi', '-i', 'aevalsrc=0.1*sin(2*PI*440*t)|0.1*sin(2*PI*880*t):s=44100:d=2',
       '-af', 'atrim=end_sample=54273', '-c:a', 'pcm_s24le', '-metadata', 'title=track', 'two channels.wav')
    ff('-i', 'w16.wav', '-af', 'atrim=end_sample=16384', 'short.wav')
    ff('-f', 'lavfi', '-i', 'sine=330:d=2.2:r=48000', '-ac', '2', '-c:a', 'pcm_f32le', 'long.wav')
    video = ['-c:v', 'libx264', '-pix_fmt', 'yuv420p']
    codecs = [*video, '-c:a', 'aac']
    inputs = ['-framerate', '25', '-i', 'q%03d.png', '-i', 'w16.wav']
    movie = Path('out.mp4')
    for args, wav, fps, frames, rate, channels, samples, mode in [
        ([*inputs, *codecs], 'w16.wav', '25', 25, 48000, 1, 48000, 'ours'),
        (['-f', 'image2', '-framerate', '30000/1001', '-start_number', '7', '-i', 'q%03d.png',
          '-f', 'wav', '-i', 'two channels.wav', '-map', '0:v:0', '-map', '1:a', *codecs,
          '-b:a', '192k', '-crf', '20', '-preset', 'fast', '-movflags', '+faststart'],
         'two channels.wav', '30000/1001', 19, 44100, 2, 54273, 'best'),
        (['-i', 'q%03d.png', '-i', 'short.wav', *video, '-b:a', '64k', '-ac', '1', '-ar', '48000'],
         'short.wav', '25', 25, 48000, 1, 16384, 'best'),
        (['-framerate', '12', '-i', 'q%03d.png', '-i', 'long.wav', *codecs],
         'long.wav', '12', 25, 48000, 2, 105600, 'best'),
    ]:
        # FFmpeg's default millisecond edit can hide a one-sample final packet.
        clock = math.lcm(Fraction(fps).numerator, rate)
        ff(*args, '-movie_timescale', str(clock), 'ref.mp4')
        settings = dict(env, SMEAR_USE=mode)
        if wav == 'long.wav':
            settings.pop('SMEAR_FFMPEG')
            settings['PATH'] = str(Path('empty').resolve())
        progress = ['-progress', 'pipe:1'] if wav == 'long.wav' else []
        result = run(binary, '-y', *progress, *args, movie, env=settings)
        if progress:
            final = dict(x.split(b'=', 1) for x in result.stdout.splitlines())
            assert final[b'progress'] == b'end' and int(final[b'frame']) == frames
            assert int(final[b'out_time_us']) == 2200000 and int(final[b'total_size']) == movie.stat().st_size
        assert b'done by smear: PNG sequence and WAV to h264 and AAC' in result.stderr
        assert b'Input #1, wav' in result.stderr and b'#1:0 -> #0:1' in result.stderr
        for path in ('out.mp4', 'ref.mp4'):
            check_movie(path, Fraction(fps), frames, rate, channels, samples)
        quality(wav, channels, samples)
        data = movie.read_bytes()
        head = data[:data.index(b'mdat')]
        assert b'moov' in head and b'sgpd' in head and b'sbgp' in head
        assert not list(Path().glob('.*smear*'))

    def fallback(args, mode='ours', over='-y'):
        argv = [over, *args, movie.name]
        before = movie.read_bytes() if movie.exists() else None
        p = run(binary, *argv, env=dict(env, SMEAR_USE=mode), status=73)
        assert p.stdout == b''.join(os.fsencode(x) + b'\0' for x in argv), p.stdout
        assert b'ffmpeg does it' in p.stderr and b'done by smear' not in p.stderr
        assert b'unexpectedly' not in p.stderr and not list(Path().glob('.*smear*')), p.stderr
        assert (movie.read_bytes() if movie.exists() else None) == before

    fallback([*inputs, *codecs], over='-n')
    fallback([*inputs, *codecs], mode='ffmpeg')
    fallback([*inputs, *codecs], mode='best')  # default mono bitrate is opt-in
    for extra in [['-shortest'], ['-t', '0.2'], ['-map', '1:a', '-map', '0:v'], ['-map', '0'],
                  ['-an'], ['-af', 'volume=0.2'], ['-b:a', '320k'], ['-ac', '2'], ['-ar', '44100']]:
        fallback([*inputs, *codecs, *extra])
    fallback([*inputs, *video, '-c:a', 'copy'])
    fallback([*inputs[:-1], 'file:two channels.wav', *codecs, '-b:a', '128k', '-movflags', 'frag_keyframe'])
    fallback([*inputs[:-1], 'two channels.wav', *codecs, '-b:a', '160k'], mode='best')
    fallback([*inputs, '-i', 'short.wav', *codecs])
    fallback([*inputs[:-2], '-ss', '0.1', '-i', 'w16.wav', *codecs])
    ff('-i', 'w16.wav', '-ac', '6', 'surround.wav')
    ff('-i', 'w16.wav', '-ar', '32000', 'other.wav')
    ff('-i', 'w16.wav', '-c:a', 'pcm_mulaw', 'compressed.wav')
    wav = Path('w16.wav').read_bytes()
    Path('cut.wav').write_bytes(wav[:-16])
    two = bytearray(wav + b'data' + struct.pack('<Ih', 2, 0))
    struct.pack_into('<I', two, 4, len(two) - 8)
    Path('twice.wav').write_bytes(two)
    partial = bytearray(wav)
    struct.pack_into('<I', partial, wav.index(b'data') + 4, 48000 * 2 - 1)
    Path('partial.wav').write_bytes(partial)
    for name in ['surround.wav', 'other.wav', 'compressed.wav', 'cut.wav', 'missing.wav', 'twice.wav', 'partial.wav']:
        fallback([*inputs[:-1], name, *codecs])
    Path('q013.png').write_bytes(b'broken')
    fallback([*inputs, *codecs])
    movie.unlink()
    fallback([*inputs, *codecs])


if __name__ == '__main__':
    tool = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory() as root:
        os.chdir(root)
        check(tool)
    print('PNG sequence + WAV checks passed')
