#!/usr/bin/env python3
"""Compare MP4, MOV and M4A probe queries with a separate ffprobe.

Use Python 3.10+ and ffmpeg with libx264, libx265, AAC and libmp3lame. Each check
requires both byte-for-byte output and the expected SMEAR_SAY route.
"""

import argparse
import difflib
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "dropin" / "tools"))
import android_media
import ffmpeg_reference

DURATION = "-show_entries format=duration -of csv=p=0"
SELECTED = (
    DURATION,
    "-show_entries format=duration -of default=noprint_wrappers=1:nokey=1",
    "-show_entries format=duration,size,bit_rate -of csv=p=0",
    "-show_entries format=nb_streams,format_name,duration -of json",
    "-show_entries stream=codec_name,width,height",
    "-show_entries stream=codec_name,width,height -of csv",
    "-show_entries stream=index,codec_name,codec_type,width,height:format=duration -of csv=p=0",
    "-select_streams v:0 -show_entries stream=width,height -of csv=s=x:p=0",
    "-select_streams a -show_entries stream=codec_name,sample_rate,channels -of csv=p=0",
    "-select_streams a:0 -show_entries stream=index,codec_name,channel_layout -of default=nw=1",
    "-show_entries stream=pix_fmt,avg_frame_rate,nb_frames,r_frame_rate,time_base -of default=nw=1",
)

FULL = (
    "-show_entries stream=index,codec_name,codec_type,width,height:format=duration -of json",
    "-show_entries stream=width,height -of csv",
    "-show_entries stream_disposition=nosuch:stream_tags=language -of csv=p=0",
    "-select_streams v:0 -show_entries stream=codec_name,width,height -of json",
    "-select_streams a:0 -show_entries stream=index,codec_name,channel_layout -of json=c=1",
    "-select_streams s -show_entries stream=codec_name -of json",
    "-show_format -show_streams",
    "-show_streams -of csv=p=0",
    "-show_entries stream=index,level,codec_type,initial_padding,seek_preroll -of csv=p=0",
    "-show_entries stream=index,level,codec_type,initial_padding,seek_preroll -of json",
    "-show_entries disposition=default -of json",
    "-show_format -show_streams -of json",
    "-show_streams -of json=c=1",
    "-show_entries format=nb_streams,nb_stream_groups,duration -of default=noprint_wrappers=1",
    "-show_entries stream=index,mime_codec_string,initial_padding,refs,film_grain,closed_captions -of json",
    "-show_entries stream_disposition=default,multilayer:stream_tags=vendor_id,language -of json",
    "-show_entries format_tags=major_brand,encoder -of json",
    "-select_streams v:0 -show_entries packet=pts_time,duration_time -of csv=p=0",
    "-select_streams v:0 -show_entries stream_side_data=rotation -of default=nw=1:nk=1",
    "-select_streams v:0 -show_entries stream=width,height:stream_side_data=rotation -of csv=p=0",
    "-show_entries format_tags -of json",
)


def tool(name):
    found = shutil.which(name)
    if not found:
        raise SystemExit(f"Missing executable {name}")
    return Path(found).absolute()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("smear", help="the executable being tested")
    p.add_argument("--reference", help="explicit compatibility check against another ffprobe release")
    p.add_argument("--generator")
    args = p.parse_args()
    if args.reference:
        # Keep the explicit compatibility checks below for users of older releases.
        args.generator = args.generator or "ffmpeg"
    else:
        args.generator, args.reference = ffmpeg_reference.pair(args.generator)
    smear, ref, gen = map(tool, (args.smear, args.reference, args.generator))
    clean = {k: v for k, v in os.environ.items() if not k.startswith(("SMEAR_", "BBMPEG_", "FFREPORT"))}
    version = subprocess.check_output([ref, "-version"], env=clean, text=True).splitlines()[0]
    print(version)
    six = bool(re.match(r"ffprobe version 6\.1\b", version))
    nine = bool(re.match(r"ffprobe version 9\.(?:0\.\d+|1(?:\.0)?|1-(?:full|essentials)_build-www\.gyan\.dev) ", version))
    full = six or nine

    with tempfile.TemporaryDirectory() as work:
        source = Path(work) / "smear-probe"
        source.symlink_to(smear)
        empty = Path(work) / "empty"
        empty.mkdir()
        env = dict(clean, SMEAR_SAY="1", SMEAR_FFPROBE=str(ref), PATH=str(empty))

        def make(name, flags):
            subprocess.run(
                [
                    gen,
                    "-v",
                    "error",
                    "-nostdin",
                    "-f",
                    "lavfi",
                    "-i",
                    "testsrc2=s=320x240:r=25:d=1",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=f=730:r=48000:d=1",
                    "-c:v",
                    "libx264",
                    "-threads:v",
                    "2",
                    "-c:a",
                    "libmp3lame" if name.endswith(".mp3") else "aac",
                    *shlex.split(flags),
                    name,
                ],
                env=clean,
                cwd=work,
                check=True,
                timeout=45,
            )

        def run(cmd, options=clean):
            return subprocess.run(
                cmd, capture_output=True, stdin=subprocess.DEVNULL, cwd=work, env=options, timeout=30
            )

        def check(name, flags, native=True, options=env):
            cmd = ["-v", "error", *shlex.split(flags), name]
            want = run([ref, *cmd])
            want.check_returncode()
            got = run([source, *cmd], options)
            route, _, err = got.stderr.partition(b"\n")
            expected = (
                route == b"smear: done by smear" if native
                else route.startswith(b"smear: ffprobe does it (")
            )
            if got.returncode or not expected or err != want.stderr:
                who = "native answer" if native else "handoff"
                raise RuntimeError(f"Expected {who} for {name} {flags}, got {got.returncode}: {got.stderr!r}")
            if got.stdout != want.stdout:
                diff = difflib.unified_diff(
                    want.stdout.decode().splitlines(True),
                    got.stdout.decode().splitlines(True),
                    "ffprobe",
                    "smear-probe",
                    n=1,
                )
                raise RuntimeError(f"Output differs for {name} {flags}\n{''.join(diff)[:1200]}")

        native = 0
        for name, flags in [
            ("high.mp4", "-ac 2 -profile:v high"),
            ("main.mov", "-ac 1 -profile:v main"),
            ("baseline.mp4", "-profile:v baseline -bf 0 -an"),
            ("sound.m4a", "-vn -ac 1"),
            ("untrimmed.m4a", "-vn -ac 2 -use_editlist 0"),
        ]:
            make(name, flags)
            for query in SELECTED + (FULL if full else ()):
                if name.endswith(".m4a") and "packet=" in query:
                    continue
                check(name, query)
                native += 1

        # HEVC, turned or not, and films laid out as Android writes them.
        hevc = "-c:v libx265 -tag:v hvc1 -x265-params log-level=error"
        make("hevc.mp4", hevc)
        make("ten.mov", f"{hevc} -pix_fmt yuv420p10le -an")
        subprocess.run([gen, "-v", "error", "-nostdin", "-display_rotation", "90", "-i", "hevc.mp4", "-c", "copy", "-tag:v", "hvc1", "turned.mp4"],
                       env=clean, cwd=work, check=True, timeout=45)
        android_media.main(Path(work) / "android")
        films = ["steady", "turned", "fast", "late", "slow_clock", "untagged"]
        for name in ["hevc.mp4", "ten.mov", "turned.mp4", *(f"android/{x}.mp4" for x in films)]:
            for query in SELECTED + (FULL if full else ()):
                check(name, query)
                native += 1
        checks = [("high.mp4", "-count_frames -show_entries stream=nb_read_frames -of csv=p=0")]
        # Names of another maker, values of a rare type and other samples go to ffprobe.
        make("wide.mp4", f"{hevc} -pix_fmt yuv422p10le")
        checks += [(f"android/{x}.mp4", DURATION) for x in ("other_maker", "rare_value")]
        checks += [("wide.mp4", DURATION)] if not six else []
        make("sound.mp3", "-vn -ac 1")
        if six:
            check("sound.mp3", DURATION)
            native += 1
        else:
            make("other.mp4", "-pix_fmt yuv444p -profile:v high444")
            # Decide by the file, not the extension.
            shutil.copyfile(Path(work) / "sound.mp3", Path(work) / "not-a-movie.mp4")
            checks.extend([("sound.mp3", DURATION), ("not-a-movie.mp4", DURATION)])
            checks.extend(
                [
                    ("high.mp4", "-show_packets -of json"),
                    ("high.mp4", "-show_streams -of xml"),
                    ("other.mp4", DURATION),
                    ("high.mp4", "-count_packets -show_entries stream=nb_read_packets"),
                    ("high.mp4", "-show_entries format=duration -sexagesimal"),
                ]
            )
        if not full:
            checks.extend([
                ("high.mp4", "-show_format -show_streams -of json"),
                ("high.mp4", "-show_entries stream=codec_name,width,height -of json"),
                ("high.mp4", "-show_entries stream=codec_name,initial_padding -of csv=p=0"),
                ("high.mp4", "-show_entries format=duration:stream_tags=language -of json"),
                ("high.mp4", "-show_entries format=duration:format=nb_stream_groups"),
                ("high.mp4", "-select_streams v -show_entries packet=pts_time -of csv=p=0"),
            ])
        for name, query in checks:
            check(name, query, False)
        print(f"Matched {native} native answers and {len(checks)} delegated queries.")

        # Exercise PATH lookup as well as the explicitly named reference.
        # Both layout discovery and actual handoff must skip Smear copies.
        first = Path(work) / "first"
        last = Path(work) / "last"
        first.mkdir()
        last.mkdir()
        (last / "ffprobe").symlink_to(ref)
        search = dict(clean, SMEAR_SAY="1", PATH=os.pathsep.join(map(str, (first, last))))
        shadow = first / "ffprobe"
        for kind in ("symlink", "copy", "wrapper"):
            if kind == "symlink":
                shadow.symlink_to(smear)
            elif kind == "copy":
                shutil.copy2(smear, shadow)
            else:
                shadow.write_text('#!/bin/sh\nexec smear-probe "$@"\n')
                shadow.chmod(0o755)
            check("high.mp4", DURATION, options=search)
            check(*checks[0], native=False, options=search)
            shadow.unlink()
        # A valid script has no known output layout. Let it answer even
        # the simplest query, and check that the arguments reach ffprobe.
        # Keep the checkout name out of the script. A script containing
        # the word "smear" is conservatively treated as a possible loop.
        shadow.write_text('#!/bin/sh\nexec ./last/ffprobe "$@"\n')
        shadow.chmod(0o755)
        check("high.mp4", DURATION, native=False, options=search)
        print("Matched seven PATH and wrapper checks.")


if __name__ == "__main__":
    main()
