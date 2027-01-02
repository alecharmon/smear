# Use smear with yt-dlp

Install [smear](../README.md#install), yt-dlp, FFmpeg and ffprobe. Set `URL`
to the video you want to download. Give yt-dlp its own temporary tools
directory to leave the rest of your shell unchanged.

```sh
(
  set -eu
  tools=$(mktemp -d)
  trap 'rm -rf "$tools"' EXIT
  ln -s "$(command -v smear)" "$tools/ffmpeg"
  ln -s "$(command -v ffprobe)" "$tools/ffprobe"
  SMEAR_SAY=1 SMEAR_FFMPEG="$(command -v ffmpeg)" \
    yt-dlp --ffmpeg-location "$tools" "$URL"
)
```

To extract audio, add `-x --audio-format opus` before `"$URL"`. Keep
FFmpeg available for unsupported jobs and ffprobe for inspection.

## Extract an existing Opus track

When the input already contains Opus, yt-dlp can copy the audio packets
without re-encoding them. To run that step directly, put the options
before the output filename.

```sh
SMEAR_SAY=1 smear -i video.webm -vn -acodec copy -movflags +faststart audio.opus
SMEAR_SAY=1 smear -i voice.opus -acodec copy voice-copy.opus
```

The message `smear: done by smear: copied` confirms that smear did the
copy. The Opus container ignores the `+faststart` flag that yt-dlp adds.
Smear likewise ignores `-movflags` for outputs that are not MP4, MOV or M4A,
as FFmpeg does, and keeps honoring `+faststart` for those three.

Smear can copy a whole mono or stereo Opus track from WebM with optional
VP8, VP9 or AV1 video, or from a single Ogg Opus stream. It keeps the
Opus header, including gain and pre-skip, and uses WebM’s final padding
to preserve the original sample count. The title, the
language and the tags of the whole WebM file become comments. Multiple audio tracks, cuts, gaps and unsupported
layouts go to FFmpeg.

If the source contains AAC, making an Opus file requires an encode.
Smear uses FFmpeg by default when it is installed. See
[routing options](dropin.md#check-the-route) to opt into the native encoder.

## Merge video and audio

To merge downloaded video and audio directly, select a compatible container.

```sh
smear -i video.mp4 -i audio.m4a -map 0:v -map 1:a -c copy movie.mp4
smear -i video.webm -i audio.webm -map 0:v -map 1:a -c copy movie.webm
```
