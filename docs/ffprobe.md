# Inspect media with smear-probe

The [Homebrew and archive installs](../README.md#install) include
`smear-probe`. It is the smear executable running under a different name.
For a local source build, run `ln -s smear build/smear-probe` once.

For a human-readable summary, run `smear -hide_banner -i film.mp4`.
A bare `-i` on a supported local file lists its streams on standard error
and exits with status 1, just like FFmpeg when no output is specified.
This also works for `file:` paths used by yt-dlp when ffprobe is absent.
For scripts that need structured output and a success status, use
`smear-probe`.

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
- For recognized 9.0.x and 9.1 executables (Linux ELF, 64-bit macOS
  Mach-O or the gyan.dev builds of 9.1 for Windows), smear can write
  stream and format reports using the matching layout, including JSON, and
  selected packet timing fields for one video stream.
- Other builds with recognizable ffprobe options and stream groups can
  answer a limited set of `-show_entries` queries. Examples include
  `format=duration` and `stream=codec_name,width,height` with the default
  writer or `-of csv=p=0`. Whole reports, JSON stream output and mixed
  queries with unsupported fields go to ffprobe. Scripts and unrecognized
  executables get the original command.

Outside the 6.1 layout, use `-v error` or quieter and the default, CSV or
JSON writer. Native support is limited to ordinary local MP4 and MOV files
with at most one progressive 4:2:0 video track and one mono or stereo
AAC-LC track, or one AAC-LC track in M4A. The video can be 8-bit H.264 or
8- and 10-bit HEVC, turned by its track header, and at uneven times.
Chapters, other side data, fragmented files and packet or frame counting
require ffprobe. MP3 duration also goes to ffprobe because estimates
differ by release.

### Films from phones

smear reads what Android writes beside the tracks: the version of the
system, the capture rate and the place of recording. Boxes that only the
maker of a phone knows are passed over, as in ffprobe. `r_frame_rate` of
pictures at uneven times is native where one usual rate clearly fits.
Names and values of other systems, `loci`, mastering data of HDR films and
Dolby Vision go to ffprobe.

Use `SMEAR_SAY=1` to see which program answered. Set `SMEAR_FFPROBE` to
point to a specific ffprobe executable. [Routing options](dropin.md#check-the-route)
also apply to probing.

To check your installation, run
`python3 probe/tools/check_layout.py ./build/smear` or add
`--reference /path/to/ffprobe`. The script generates temporary inputs
with FFmpeg (libx264, libx265, AAC and libmp3lame), compares output byte
for byte and checks the `SMEAR_SAY` marker for both native answers and
handoffs.
