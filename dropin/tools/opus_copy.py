#!/usr/bin/env python3
"""Check Ogg Opus and WebM extraction with local FFmpeg-generated packets."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


def run(*args, env=None, status=0):
    p = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, env=env, timeout=30)
    if p.returncode != status:
        raise RuntimeError(f'{args}: exit {p.returncode}: {p.stderr[-800:]!r}')
    return p


def ff(*args):
    return run('ffmpeg', '-y', '-v', 'error', *args).stdout


def probe(path):
    fields = ('stream=codec_name,channels,channel_layout,time_base,start_pts,duration_ts,extradata_hash'
              ':packet=pts,dts,duration,data_hash,pos,size:packet_side_data=skip_samples,discard_padding')
    return json.loads(run('ffprobe', '-v', 'error', '-show_data_hash', 'sha256', '-show_entries',
                          fields, '-of', 'json', path).stdout)


def packets(data):
    return [(p['pts'], p['dts'], p['duration'], p['data_hash'], p.get('side_data_list'))
            for p in data['packets']]


def check(binary, name, count, channels, frame, video, gain=0):
    # Tee gives us the same packets on both clocks. FFmpeg 6.1 stream copy
    # from WebM can lose DiscardPadding and shift PTS; its direct Ogg mux
    # still has the exact encoder sample counts, including for one packet.
    movie, ogg = name + '.webm', name + '.opus'
    picture = ('-f', 'lavfi', '-i', 'testsrc2=s=96x64:r=10:d=2.2', '-map', '1:v',
               '-c:v', 'libvpx-vp9', '-threads', '2', '-deadline', 'realtime') if video else ()
    mapping = ('-mapping_family', '1', '-bsf:a', f'opus_metadata=gain={gain}') if gain else ()
    ff('-f', 'lavfi', '-i', 'sine=r=48000:d=3', *picture, '-map', '0:a', '-af', f'atrim=end_sample={count}',
       '-ac', str(channels), '-c:a', 'libopus', '-frame_duration', str(frame), *mapping,
       '-f', 'tee', f'[f=webm]{movie}|[select=a:f=opus]{ogg}')
    exact = probe(ogg)
    stream, = exact['streams']
    assert stream['codec_name'] == 'opus' and stream['channel_layout'] == ('mono' if channels == 1 else 'stereo')
    assert stream['time_base'] == '1/48000' and stream['extradata_hash']
    assert stream['duration_ts'] + exact['packets'][0]['pts'] == count
    pcm = ff('-i', ogg, '-f', 's16le', '-')
    assert len(pcm) == count * channels * 2
    for src, opts, mode in [(movie, ['-vn', '-acodec', 'copy'], 'ours'),
                            (movie, ['-c:a', 'copy', '-movflags', '+faststart'], 'best'),
                            (ogg, ['-acodec', 'copy'], 'best')]:
        args = ['-y', '-i', 'file:' + src, *opts, 'file:out.opus']
        result = run(binary, *args, env=dict(os.environ, SMEAR_USE=mode, SMEAR_SAY='1'))
        assert b'smear: done by smear: copied' in result.stderr, (src, result.stderr[-500:])
        actual = probe('out.opus')
        assert actual['streams'] == exact['streams'] and packets(actual) == packets(exact), src
        assert ff('-i', 'out.opus', '-f', 's16le', '-') == pcm, src
    ff('-i', movie, '-vn', '-acodec', 'copy', 'ref.opus')
    reference = probe('ref.opus')
    assert [p['data_hash'] for p in reference['packets']] == [p['data_hash'] for p in exact['packets']]
    if packets(reference) != packets(exact):
        print(f'{name}: FFmpeg WebM stream-copy timing differs from sample-exact direct Ogg mux')
    ff('-i', ogg, '-acodec', 'copy', 'ref.opus')
    assert packets(probe('ref.opus')) == packets(exact)


def extract(binary):
    # The issue's ordinary (non-tee) WebM muxes from AAC in MP4 and the
    # yt-dlp ExtractAudio argv, including its non-MOV faststart option.
    ff('-f', 'lavfi', '-i', 'testsrc2=s=160x90:r=30:d=1.6',
       '-f', 'lavfi', '-i', 'sine=r=48000:d=1.6', '-c:v', 'mpeg4', '-ac', '2',
       '-c:a', 'aac', '-b:a', '160k', 'short.mp4')
    sound = ['-c:a', 'libopus', '-b:a', '96k']
    ff('-i', 'short.mp4', '-vn', *sound, 'direct.opus')
    exact = probe('direct.opus')
    for video in (False, True):
        opts = ['-c:v', 'libvpx-vp9', '-crf', '30', '-b:v', '0'] if video else ['-vn']
        ff('-i', 'short.mp4', *opts, *sound, 'clip.webm')
        p = run(binary, '-y', '-loglevel', 'repeat+info', '-i', 'file:clip.webm', '-vn',
                '-acodec', 'copy', '-movflags', '+faststart', 'file:clip.opus',
                env=dict(os.environ, SMEAR_USE='best', SMEAR_SAY='1'))
        assert b'smear: done by smear: copied' in p.stderr, p.stderr[-500:]
        actual = probe('clip.opus')
        assert actual['streams'] == exact['streams'] and packets(actual) == packets(exact)
        assert ff('-i', 'direct.opus', '-f', 's16le', '-') == ff('-i', 'clip.opus', '-f', 's16le', '-')


def tags(binary):
    texts = {'title': 'Morning', 'artist': 'Someone', 'album': 'Grüße', 'date': '2026', 'mood': 'calm'}
    meta = [x for k, v in texts.items() for x in ('-metadata', f'{k}={v}')]
    ff('-f', 'lavfi', '-i', 'sine=r=48000:d=1', '-c:a', 'libopus', *meta, 'tags.webm')
    args = ['-i', 'tags.webm', '-vn', '-acodec', 'copy']
    p = run(binary, '-y', *args, 'tags.opus', env=dict(os.environ, SMEAR_USE='ours', SMEAR_SAY='1'))
    assert b'smear: done by smear: copied' in p.stderr, p.stderr[-500:]
    ff(*args, 'ref.opus')
    for name in ('tags.opus', 'ref.opus'):
        found = json.loads(run('ffprobe', '-v', 'error', '-show_entries', 'stream_tags', '-of', 'json', name).stdout)
        found = {k.lower(): v for k, v in found['streams'][0]['tags'].items()}
        assert {k: found.get(k) for k in texts} == texts, (name, found)


def boundaries(binary):
    ff('-i', 'audio.webm', '-map', '0:a', '-map', '0:a', '-c', 'copy', 'two.webm')
    ff('-i', 'audio.webm', '-ac', '2', '-c:a', 'vorbis', '-strict', 'experimental', 'vorbis.webm')
    # Mutations of an ordinary one-track SimpleBlock (RFC 9559 section 10).
    web = Path('audio.webm').read_bytes()
    block = probe('audio.webm')['packets'][2]
    near, size = int(block['pos']), int(block['size'])
    # Different demuxers can point pos at the element or its body.
    pos, = [i for i in range(near - 12, near + 13) if web[i] == 0x81 and web[i+3] == 0x80
            and hashlib.sha256(web[i+4:i+4+size]).hexdigest() == block['data_hash'].split(':')[1]]
    for name, offset, change in [('gap', 2, b'\x70'), ('lace', 3, b'\x84'), ('bad-frame', 4, b'\xff\x00')]:
        at = pos + offset
        Path(name + '.webm').write_bytes(web[:at] + change + web[at+len(change):])
    # A missing Opus block must not be silently skipped as unknown metadata.
    element = web.rindex(b'\xa3', pos - 9, pos)
    Path('block.webm').write_bytes(web[:element] + b'\xa1' + web[element+1:])
    Path('tail.webm').write_bytes(web + b'junk')
    Path('short.webm').write_bytes(web[:-21])
    head = web.index(b'OpusHead')
    Path('delay.webm').write_bytes(web[:head+10] + b'\0\0' + web[head+12:])
    Path('mapping.webm').write_bytes(web[:head+18] + b'\xff' + web[head+19:])
    voice = Path('audio.opus').read_bytes()
    Path('bad.opus').write_bytes(voice[:-1] + bytes([voice[-1] ^ 1]))
    Path('cut.opus').write_bytes(voice[:-1])
    Path('chain.opus').write_bytes(voice + voice)
    # A stand-in verifies exact argv, no publication and ordinary (not crash) handoff.
    other = Path('other').resolve()
    other.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\nexit 73\n')
    other.chmod(0o700)
    env = dict(os.environ, SMEAR_USE='ours', SMEAR_SAY='1', SMEAR_FFMPEG=str(other))
    jobs = [['-i', src, '-vn', '-acodec', 'copy'] for src in (
        'two.webm', 'vorbis.webm', 'gap.webm', 'lace.webm', 'bad-frame.webm', 'mapping.webm',
        'short.webm', 'tail.webm', 'block.webm', 'delay.webm', 'bad.opus', 'cut.opus', 'chain.opus')]
    jobs += [['-i', 'audio.webm', '-c:a', 'copy', *extra] for extra in (
        ['-t', '1'], ['-map', '0:v'], ['-af', 'volume=0.5'])]
    jobs.append(['-ss', '0.1', '-i', 'audio.opus', '-acodec', 'copy'])
    out = Path('existing.opus')
    out.write_bytes(b'unchanged')
    before = set(Path.cwd().iterdir())
    for job in jobs:
        args = ['-y', *job, str(out)]
        p = run(binary, *args, env=env, status=73)
        assert p.stdout.decode().splitlines() == args and b'ffmpeg does it' in p.stderr, args
        assert b'unexpectedly' not in p.stderr and out.read_bytes() == b'unchanged', args
        assert set(Path.cwd().iterdir()) == before, args
    # A real system fallback should finish the requested stream copy.
    p = run(binary, '-y', '-i', 'two.webm', '-vn', '-acodec', 'copy', 'fallback.opus',
            env=dict(env, SMEAR_FFMPEG=shutil.which('ffmpeg')))
    assert b'ffmpeg does it' in p.stderr and probe('fallback.opus')['packets']
    print(f'{len(jobs)} unchanged handoffs and system fallback passed')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('binary', type=Path)
    binary = parser.parse_args().binary.resolve()
    os.environ.pop('FFREPORT', None)
    with tempfile.TemporaryDirectory(prefix='smear-opus-') as folder:
        os.chdir(folder)
        check(binary, 'video', 96527, 2, 20, True, -301)
        check(binary, 'audio', 76801, 1, 20, False)
        check(binary, 'tiny', 145, 1, 20, True)
        check(binary, 'aligned', 5448, 2, 20, False)
        check(binary, 'many', 53761, 2, 2.5, False, 256)
        extract(binary)
        tags(binary)
        print('17 native copies passed: headers, ordered packets, timestamps and decoded PCM')
        boundaries(binary)
