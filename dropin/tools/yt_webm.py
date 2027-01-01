#!/usr/bin/env python3
"""Verify WebM and Matroska stream copy used by yt-dlp using generated media only."""
import argparse
import itertools
import os
from pathlib import Path
import re
import subprocess
import tempfile

import ytdlp as bench


def generate(root, *args):
    bench.run([bench.FF, '-nostdin', '-v', 'error', '-y', *args], root)


def merger(video, audio, extra=(), ext='webm'):
    if audio is None:
        return ['-y', '-i', f'file:{video}', '-map', '0', '-c', 'copy', *extra, f'file:clip.temp.{ext}']
    return ['-y', '-loglevel', 'repeat+info', '-i', f'file:{video}', '-i', f'file:{audio}',
            '-c', 'copy', '-map', '0:v:0', '-map', '1:a:0', '-movflags', '+faststart',
            *extra, f'file:clip.temp.{ext}']


def seek(path, stream, at):
    return bench.run([bench.FF, '-nostdin', '-v', 'error', '-xerror', '-ss', str(at),
                      '-i', path, '-map', f'0:{stream}', '-t', '0.15', '-f', 'hash', '-'])[0].stdout


def compare(root, binary, video, audio, decode=False, positions=(), ext='webm'):
    reference, output = root / f'reference.{ext}', root / f'clip.temp.{ext}'
    args = merger(video, audio, ext=ext)
    stock, _ = bench.run([bench.FF, *args], root)
    output.replace(reference)
    run, _ = bench.run([binary, *args], root, say=True)
    if b'smear: done by smear: copied' not in run.stderr:
        raise ValueError(f'{video} + {audio} used fallback: {run.stderr[:350]!r}')
    if b'Video: hevc' in stock.stderr:
        def descriptions(log):
            return [re.split(rb', \d+x\d+\b', line.split(b'Video: ', 1)[1], maxsplit=1)[0]
                    for line in log.splitlines() if b'Video: hevc' in line]
        if descriptions(stock.stderr) != descriptions(run.stderr):
            raise ValueError(f'HEVC stream description differs for {video}')
    counts = bench.verify(reference, output, decode)
    if len(counts) != 2:
        raise ValueError('Expected a video and an audio stream')
    for at in positions:
        for stream in ('v', 'a'):
            if seek(reference, stream, at) != seek(output, stream, at):
                raise ValueError(f'{video} + {audio}: seek to {at}s changed {stream}')
    reference.unlink()
    output.unlink()
    return sum(counts)


def fallback(root, binary, hevc=False):
    # A stand-in makes the original argument vector and exit status observable.
    other = root / 'other'
    other.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\nexit 73\n')
    other.chmod(0o700)
    env = dict(os.environ, SMEAR_FFMPEG=str(other), SMEAR_SAY='1', SMEAR_USE='best')
    env.pop('FFREPORT', None)
    data = (root / 'v.webm').read_bytes()
    (root / 'short.webm').write_bytes(data[:len(data) // 2])
    generate(root, '-i', 'v.webm', '-i', 'a.webm', '-c', 'copy', 'both.webm')
    jobs = [merger('v.webm', 'a.webm', extra) for extra in (
        ('-t', '1'), ('-metadata', 'title=two words'), ('-map', '0:v:0'), ('-c:a', 'libopus'))]
    jobs += [merger(v, a) for v, a in [('short.webm', 'a.webm'), ('v.mp4', 'a.webm'),
                                      ('both.webm', 'a.webm'), ('v.webm', 'a.m4a')]]
    generate(root, '-i', 'both.mp4', '-i', 'a.m4a', '-map', '0', '-map', '1', '-c', 'copy', 'extra.mp4')
    jobs += [merger('extra.mp4', None, ext='mkv'), merger('both.mp4', 'a.m4a', ext='mkv'),
             merger('v.mp4', 'a.m4a', ('-shortest',), 'mkv'),
             merger('v.mp4', 'a.m4a', ('-metadata', 'title=more'), 'mkv'),
             merger('v.webm', 'a.webm', ('-c:v', 'libx264'), 'mkv')]
    if hevc:
        generate(root, '-i', 'hvc1.mp4', '-c', 'copy', '-field_order:v', 'tt', 'fields.mp4')
        jobs.extend(merger('fields.mp4', 'a.m4a', ext=ext) for ext in ('mp4', 'mkv'))
    before = set(root.iterdir())
    for args in jobs:
        result = subprocess.run([binary, *args], cwd=root, env=env, stdin=subprocess.DEVNULL,
                                capture_output=True, text=True, timeout=10)
        if (result.returncode != 73 or result.stdout.splitlines() != args or set(root.iterdir()) != before
                or 'ffmpeg does it' not in result.stderr or 'unexpectedly' in result.stderr):
            raise ValueError(f'Fallback failed for {args}: {result.stderr[-400:]}')
    return len(jobs)


def matrix(root, binary, decode):
    # Each rate crosses both a short whole-second and a partial final GOP.
    audio = []
    for duration, channels, frame in [(2, 1, 20), (2.137, 2, 20), (1.896, 2, 10),
                                      (2.142, 1, 40), (1.713, 1, 60), (1.117, 2, 5), (1.72, 1, 2.5)]:
        name = f'frame-{frame}-{channels}.webm'
        generate(root, '-f', 'lavfi', '-i', f'sine=frequency=731:sample_rate=48000:duration={duration}',
                 '-ac', str(channels), '-c:a', 'libopus', '-frame_duration', str(frame),
                 '-b:a', '96k', '-metadata:s:a', 'language=eng', name)
        audio.append(name)
    count, total = 0, 0
    rates = ['24', '25', '30', '30000/1001', '60', '24000/1001', '60000/1001']
    for rate, duration, codec in itertools.product(rates, (2, 2.137), ('vp9', 'av1')):
        opts = (['-c:v', 'libvpx-vp9', '-threads', '2', '-deadline', 'realtime', '-cpu-used', '7',
                 '-crf', '32', '-b:v', '0'] if codec == 'vp9' else
                ['-c:v', 'libsvtav1', '-svtav1-params', 'lp=2', '-preset', '12', '-crf', '36'])
        generate(root, '-f', 'lavfi', '-i', f'testsrc2=size=320x180:rate={rate}:duration={duration}',
                 '-g', '24', *opts, 'flat.mp4')
        generate(root, '-i', 'flat.mp4', '-c', 'copy', 'source.webm')
        generate(root, '-i', 'flat.mp4', '-c', 'copy', '-movflags', '+dash+frag_keyframe', 'dash.mp4')
        generate(root, '-i', 'source.webm', '-c', 'copy', 'rounded.mp4')
        for video in ('flat.mp4', 'source.webm', 'dash.mp4', 'rounded.mp4'):
            try:
                total += compare(root, binary, video, audio[count % len(audio)], decode)
            except (RuntimeError, ValueError) as exc:
                raise ValueError(f'{rate} fps, {duration}s, {codec}, {video}, {audio[count % len(audio)]}') from exc
            count += 1
    print(f'{count} native merges, {total} packets verified')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('binary', type=Path, help='release build of dropin')
    parser.add_argument('--hevc', action='store_true', help='also check HEVC field-order tags with libx265')
    parser.add_argument('--matrix', action='store_true', help='also run the 112 video/audio combinations')
    parser.add_argument('--decode', action='store_true', help='also decode all matrix outputs')
    args = parser.parse_args()
    if not (bench.FF and bench.PROBE and os.access(args.binary, os.X_OK)):
        parser.error('need ffmpeg, ffprobe and the dropin binary')
    with tempfile.TemporaryDirectory(prefix='smear-webm-') as temp:
        root, binary = Path(temp), args.binary.resolve()
        bench.generate(root, ['webm', 'mixed', 'vp9-10', 'av1-10'], 6)
        generate(root, '-i', 'v.mp4', '-i', 'a.m4a', '-c', 'copy', 'both.mp4')
        generate(root, '-i', 'a.m4a', '-c', 'copy', '-movflags', '+dash+frag_keyframe', 'audio-dash.m4a')
        generate(root, '-i', 'v.mp4', '-c', 'copy', '-movflags', '+dash+frag_keyframe', 'video-dash.mp4')
        generate(root, '-i', 'a.m4a', '-ar', '44100', '-ac', '1', '-t', '5.713', '-c:a', 'aac', 'mono.m4a')
        # The default siting varies by encoder and release. Exercise an
        # explicit horizontal and vertical position in each output muxer.
        generate(root, '-i', 'v.webm', '-c', 'copy', '-chroma_sample_location', 'center', 'center.webm')
        generate(root, '-i', 'v.webm', '-c', 'copy', '-chroma_sample_location', 'left', 'left.webm')
        tests = [('webm', v, 'a.webm') for v in ('v.webm', 'av1.mp4', 'vp9-10.webm', 'av1-10.mp4')]
        tests += [('webm', 'center.webm', 'a.webm'), ('mkv', 'left.webm', 'a.webm')]
        tests += [('mkv', v, a) for v, a in [('vp9-10.webm', 'a.webm'), ('av1-10.mp4', 'a.webm'),
                                            ('v.mp4', 'a.m4a'), ('v.mp4', 'a.webm'), ('vp9-10.webm', 'mono.m4a'),
                                            ('video-dash.mp4', 'audio-dash.m4a'), ('both.mp4', None)]]
        if args.hevc:
            for tag, samples in [('hvc1', 'yuv420p'), ('hev1', 'yuv420p10le')]:
                video = tag + '.mp4'
                generate(root, '-i', 'v.mp4', '-vf', 'scale=320:180', '-pix_fmt', samples, '-tag:v', tag,
                         '-c:v', 'libx265', '-preset', 'ultrafast', '-x265-params', 'pools=2:log-level=error',
                         '-field_order:v', 'progressive', '-g', '60', video)
                tests.extend((ext, video, 'a.m4a') for ext in ('mp4', 'mkv'))
            generate(root, '-i', 'hvc1.mp4', '-c', 'copy', '-field_order:v', '0', 'unspecified.mp4')
            tests.append(('mkv', 'unspecified.mp4', 'a.m4a'))
        for ext, video, audio in tests:
            compare(root, binary, video, audio, True, (0.3, 2.1, 4.3, 5.71), ext)
        print(f'{len(tests)} full decodes, {len(tests)*8} seek checks and {fallback(root, binary, args.hevc)} fallbacks passed', flush=True)
        if args.matrix:
            matrix(root, binary, args.decode)
