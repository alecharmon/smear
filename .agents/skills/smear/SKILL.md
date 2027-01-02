---
name: smear
description: Use the smear CLI to inspect, trim, remux, resize, or extract audio and thumbnails from media. Use when the user asks for smear, needs an FFmpeg-style command for this project, or wants to check whether smear handled a conversion natively.
---

# Use smear

Use `smear` on PATH or the checkout's `build/smear`. To build from the
repository root with Blood 0.0.25, run `mkdir -p build` and
`blood build dropin --release -o build/smear`. The commands below assume
the binary directory is on PATH.

## Choose the operation

Inspect the input first when stream selection or codec compatibility matters.
Use `smear-probe` if available, or `ffprobe`. For a local build,
`ln -s smear build/smear-probe` creates the probe command if missing.
The executable selects probe mode by its filename.

```sh
smear-probe -v error -show_entries stream=index,codec_type,codec_name,width,height:format=duration -of json "input.mp4"
```

Choose a fresh output path and keep the original. Quote paths. Set
`SMEAR_SAY=1` on the conversion to see which backend ran on stderr.

```sh
# Change containers without re-encoding the selected streams
SMEAR_SAY=1 smear -i "input.mp4" -c copy "output.mkv"

# Cut ten seconds starting near the ten-second mark
SMEAR_SAY=1 smear -ss 10 -i "input.mp4" -t 10 -c copy "clip.mp4"

# Extract the existing AAC track
SMEAR_SAY=1 smear -i "input.mp4" -vn -c:a copy "audio.m4a"

# Save a thumbnail at five seconds
SMEAR_SAY=1 smear -ss 5 -i "input.mp4" -frames:v 1 -q:v 2 "frame.jpg"

# Take a PNG from the second video stream in a movie with two HEVC tracks
SMEAR_SAY=1 smear -i "dual.mov" -map 0:v:1 -frames:v 1 "second.png"

# Resize to 480p, keep the aspect ratio and copy MP4-compatible audio
SMEAR_SAY=1 smear -i "input.mp4" -vf scale=-2:480 -c:v libx264 -crf 28 -c:a copy "small.mp4"

# Grade colours; keep yuv420p so that players can show the result
SMEAR_SAY=1 smear -i "input.mp4" -vf "eq=saturation=1.2,colorbalance=rs=.05:bs=-.05,vignette" -pix_fmt yuv420p -c:v libx264 -crf 20 -c:a copy "graded.mp4"
```

Stream copy can start at an earlier keyframe. For frame-accurate cuts,
re-encode and verify the first frame. For multiple tracks, select the
requested streams with `-map`. Use `-map 0` to retain all tracks only when
the destination container supports them. Check the target codec before
copying audio into M4A.

## Verify the output

Check the exit status and probe the output. Confirm the requested tracks,
duration, dimensions or image count. For a decode check, run
`ffmpeg -v error -xerror -i "output.mkv" -f null -` when available.

A trace containing `done by smear` confirms native handling. A trace
containing `ffmpeg does it` means the whole command went to FFmpeg.
Leave the default policy in place for ordinary conversions. `SMEAR_USE=ours`
requests native handling but can still fall back. If the user requires a
native run, check the trace and flag any fallback. Exclude delegated jobs
from speedup claims. Report the saved path and any relevant differences
from the requested result.
