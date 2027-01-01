# Inspect media with smear-probe

The [Homebrew and archive installs](../README.md#install) include
`smear-probe`. It is the smear executable running under a different name.
For a local source build, run `ln -s smear build/smear-probe` once.

```sh
smear-probe -v error -show_streams -of json film.mp4
smear-probe -v error -show_entries format=duration -of csv=p=0 film.mp4
smear-probe -v error -select_streams a -show_entries stream=index,codec_name -of json film.mp4
```

Probe mode can inspect streams, format, chapters, packets and metadata.
Frame inspection and other unsupported queries go to ffprobe. Even a
short query can depend on the release. When you select stream fields in
JSON, ffprobe 9.0 also prints empty program and stream group lists.
Version 9.1 omits those lists.

By default, smear checks the executable’s contents without running it.
Custom builds can use a different layout even when the version matches.

- With no ffprobe available, supported queries use the 6.1 layout.
  `SMEAR_USE=ours` selects that layout and skips detection. Linux builds
  with `libavformat.so.60` and a 6.1 banner use it too.
- For recognized 9.0.x and 9.1 executables (Linux ELF or 64-bit macOS
  Mach-O), smear can write stream and format reports using the matching
  layout, including JSON, and selected packet timing fields for one video
  stream.
- Other builds with recognizable ffprobe options and stream groups can
  answer a limited set of `-show_entries` queries. Examples include
  `format=duration` and `stream=codec_name,width,height` with the default
  writer or `-of csv=p=0`. Whole reports, JSON stream output and mixed
  queries with unsupported fields go to ffprobe. Scripts and unrecognized
  executables get the original command.

Outside the 6.1 layout, use `-v error` or quieter and the default, CSV or
JSON writer. Native support is limited to ordinary local MP4 and MOV files
with at most one fixed-rate progressive 8-bit 4:2:0 H.264 track and one
mono or stereo AAC-LC track, or one AAC-LC track in M4A. Chapters, side
data, fragmented files and packet or frame counting require ffprobe.
MP3 duration also goes to ffprobe because estimates differ by release.

Use `SMEAR_SAY=1` to see which program answered. Set `SMEAR_FFPROBE` to
point to a specific ffprobe executable. [Routing options](dropin.md#check-the-route)
also apply to probing.

To check your installation, run
`python3 probe/tools/check_layout.py ./build/smear` or add
`--reference /path/to/ffprobe`. The script generates temporary inputs
with FFmpeg (libx264, AAC and libmp3lame), compares output byte for byte
and checks the `SMEAR_SAY` marker for both native answers and handoffs.
