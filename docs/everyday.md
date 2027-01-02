# Everyday commands

[Install smear](../README.md#install) and choose an output path that doesn’t
already exist. The examples assume an MP4 input with H.264 video and AAC audio.

## Extract audio for speech or editing

```sh
smear -i recording.webm -vn -ac 1 -ar 16000 speech.wav
smear -i meeting.mp4 -map 0:a:1 -ac 1 -ar 16000 microphone.wav
smear -i surround.m4a -ac 2 stereo.wav
smear -sseof -5 -i input.mp4 -vn tail.wav
smear -sseof -1 -i input.mp4 -frames:v 1 near-end.png
```

`0:a:1` selects the second audio stream of the first input. Check its
language and title with [smear-probe](ffprobe.md). For MP4 or M4A with 5.1
AAC-LC, request one or two channels for a 16-bit WAV downmix.

Put `-sseof` before `-i` to count back from the presentation end. The final
example takes the frame one second before the end. Whole-track WAV
extraction also supports AAC in MKV and MPEG-TS, and Opus in MKV and WebM.
Seeking in these containers goes to FFmpeg.

## Trim a clip

```sh
smear -ss 10 -i input.mp4 -t 10 -c copy clip.mp4
```

Stream copy preserves the compressed packets. Video can start at a nearby
keyframe. For a cut that needs to start on a specific frame, re-encode and
inspect the first frame.

## Change containers or select tracks

```sh
smear -i input.mp4 -c copy movie.mkv
smear -i input.mp4 -vn -c:a copy audio.m4a
smear -i input.mp4 -i soundtrack.m4a -map 0:v -map 1:a -c copy paired.mp4
```

Use [smear-probe](ffprobe.md) to identify the input streams. When copying,
make sure the output container supports the codecs you select.

## Encode picture sequences

```sh
smear -framerate 25 -i 'frame%04d.png' -c:v libx264 -pix_fmt yuv420p -crf 23 -movflags +faststart movie.mp4
smear -framerate 24 -pattern_type glob -i 'render/*.png' -c:v libx264 -pix_fmt yuv420p movie.mp4
smear -r 25 -i 'photo%03d.jpg' -c:v libx264 -pix_fmt yuv420p timelapse.mp4
smear -framerate 25 -i 'frame%04d.png' -i narration.wav -c:v libx264 -pix_fmt yuv420p -c:a aac -b:a 64k narrated.mp4
```

On macOS and Linux, quote a glob to read matching PNG or JPEG files in one
folder. Use `*` or `?` in the filename. Names sort by byte value, so `10.png` precedes `2.png`. Hidden files
need a leading dot in the pattern. Wildcard directories and brace expansion
go to FFmpeg.

Use continuous numbering for `%d` patterns. Keep the dimensions and pixel
format the same throughout the sequence. H.264 in this format drops the
alpha channel of RGBA PNG files. Use `-start_number` before `-i` to choose the first picture.
An output `-r` that changes the frame rate goes to FFmpeg.

The narration example uses mono PCM at 44.1 or 48 kHz. The two tracks keep
their own lengths. For stereo, use `-b:a 128k` or `-b:a 192k`. Smear leaves
`-shortest`, resampling and the default mono AAC bitrate to FFmpeg when
available. Use `SMEAR_SAY=1` to check which program ran.

## Save an image or resize a video

```sh
smear -ss 5 -i input.mp4 -frames:v 1 -q:v 2 frame.jpg
smear -i input.mp4 -vf scale=-2:480 -c:v libx264 -crf 28 -c:a copy small.mp4
```

`-2` lets the scaler choose an even width that preserves the aspect ratio.

Smear applies a phone clip’s quarter-turn rotation before evaluating the
scale expression. To save a half-size frame or transform a single RGB PNG
without a colour filter, use one filter per command.

```sh
smear -ss 1 -i phone.mp4 -frames:v 1 -vf 'scale=iw/2:-1' half.png
smear -i frame.png -vf crop=300:200:10:20 cropped.png
smear -i frame.png -vf transpose=1 turned.png
smear -i frame.png -vf hflip mirrored.png
smear -i frame.png -vf pad=800:600:20:20:white bordered.png
```

The crop and pad examples assume a 640×360 input. Plain grayscale and
4:4:4 JPEG files can also be converted to PNG, with optional scaling.

WebP stills can be saved from a film frame, a JPEG or a WebP image:

```sh
smear -ss 5 -i input.mp4 -frames:v 1 frame.webp
smear -i photo.jpg photo.webp
smear -i photo.webp copy.webp
```

A WebP input is encoded again unless stream copy is requested, which stays
with FFmpeg. Set `SMEAR_USE=ours` to prefer native lossy encoding when FFmpeg
is installed; lossless WebP runs natively by default. Unsupported combinations
such as gray or 4:4:4 JPEGs, rotated JPEGs and animated WebP files stay with
FFmpeg.

## Trim a clip from an Android phone

```sh
smear -ss 3 -i phone.mp4 -t 8 -c copy clip.mp4
smear -i phone.mp4 -map_metadata -1 -c copy shared.mp4
smear -i phone.mp4 -movflags use_metadata_tags -c copy archive.mp4
```

Copies keep the rotation flag and the original frame times. As with FFmpeg,
the output keeps the recording location and drops Android’s own tags.
`-map_metadata -1` also removes the location, track names and languages.
`-movflags use_metadata_tags` keeps every tag.

Clips with tags from other systems go to FFmpeg, and so do cuts of clips
with both B-frames and uneven frame times. To generate test clips, run
`python3 dropin/tools/android_media.py FOLDER`.

## Grade colours

```sh
smear -i input.mp4 -vf "eq=saturation=1.2:contrast=1.05,colorbalance=rs=.05:bs=-.05,unsharp=5:5:0.5,vignette=PI/5" -pix_fmt yuv420p -c:v libx264 -crf 20 -c:a copy graded.mp4
smear -i input.mp4 -vf "lut3d=look.cube,format=yuv420p" -c:v libx264 -crf 20 -c:a copy look.mp4
smear -ss 5 -i input.mp4 -frames:v 1 -vf curves=preset=lighter cover.png
```

These filters can stand in one chain with `scale`, `crop`, `pad`, `transpose`,
`hflip`, `vflip`, `setsar` and `fps`. [Colour filters](colour.md) lists the
options, why `yuv420p` is asked for, and which filters go to an FFmpeg newer than 6.1.

## Convert audio

```sh
smear -i song.wav song.flac
smear -i song.wav -c:a aac -b:a 128k song.m4a
smear -i song.wav -c:a libmp3lame -b:a 192k song.mp3
```

Add `SMEAR_SAY=1` to see [how smear chooses a backend](dropin.md).
Keep FFmpeg installed for commands the native implementation cannot handle.
