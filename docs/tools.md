# Command reference

Run these commands from the repository root with Blood 0.0.25. Start with [the FFmpeg-compatible CLI](../README.md#build-from-source). Individual tools have their own arguments and input requirements. See each report for examples.

## Main programs

| Tool | What it does | Build |
|---|---|---|
| `smear` for the Mac | more frames per second and slow motion; scale, logo and text, HDR to SDR on the GPU (Apple silicon Macs only) | `zsh scripts/build.sh` |
| `smear` for Linux and macOS | takes the command line of ffmpeg: does what the tools below do well, and gives everything else to the installed ffmpeg | `blood build dropin -o smear --release`; for `https:` addresses also `blood build dropin.tls.main -o smear-tls --release` |
| the same under the name `ffprobe` | takes the command line of ffprobe 6.1: streams, format, chapters and packets of MP4, MOV, Matroska, WebM, WAV, FLAC, MP3 and Opus, the size of JPEG and PNG | `ln -s smear ffprobe`, or alone: `blood build probe -o smear-probe --release` |

## Containers and streams

| Tool | What it does | Build |
|---|---|---|
| `bbmp4` | probe, cut, join and pack MP4 and MOV, extract their sound | `blood build mp4.cli.main -o bbmp4` |
| `bbmkv` | turn MKV and WebM into MP4 without encoding | `blood build mkv.cli.main -o bbmkv` |
| `bbhls` | cut MP4 into HLS segments, turn TS files and HLS recordings into MP4 | `blood build libs/hls -o bbhls --release` |
| `bbnet` | cut films straight from a web server, record and write live HLS, send and receive RTMP and UDP | `blood build net.cli.main --release -o bbnet` |
| `bbcapture` | record an X11 screen, a camera or sound into an MP4 file | `blood build capture.cli.main -o bbcapture --release` |
| `bbsubs` | list, take out, add and convert subtitle tracks (SRT, WebVTT, ASS) | `blood build subs.cli.main --release -o bbsubs` |

## Audio

| Tool | What it does | Build |
|---|---|---|
| `bbmp3` | read and write MP3 | `blood build mp3.main -o bbmp3` |
| `bbaac` | read and write AAC in M4A files | `blood build aac.main --release -o bbaac` |
| `bbflac` | read and write FLAC | `blood build flac.main --release -o bbflac` |
| `bbopus` | read and write Opus sound | `blood build opus.main --release -o bbopus` |
| `bbvorbis` | read Vorbis sound from Ogg, WebM and MKV | `blood build vorbis.main --release -o bbvorbis` |
| `bbac3` | read AC-3 and E-AC-3 sound | `blood build ac3.main --release -o bbac3` |
| `bbdts` | read DTS sound | `blood build dts.main --release -o bbdts` |
| `bbresample` | change the sample rate, channels and format of WAV or raw sound | `blood build resample.main --release -o bbresample` |
| `bbsound` | mix, cut, join, fade and trim sound | `blood build sound.main --release -o bbsound` |
| `bbloud` | measure the loudness of WAV files and level them | `blood build loud.main -o bbloud` |

## Video codecs

| Tool | What it does | Build |
|---|---|---|
| `bbh264` | decode H.264 video to raw pictures | `blood build --release h264.cli.main -o bbh264` |
| `bbh264enc` | write H.264: quickly for previews, or with `--final` for files that are kept | `blood build h264enc.cli.main -o bbh264enc --release` |
| `bbhevc` | decode HEVC (H.265) video to raw pictures | `blood build hevc.cli.main -o bbhevc` |
| `bbhevcenc` | write HEVC (H.265) | `blood build hevcenc.cli.main -o bbhevcenc --release` |
| `bbvp9` | decode VP9 video to raw pictures | `blood build --release vp9.cli.main -o bbvp9` |
| `bbvp9enc` | write VP9 as WebM, MP4 or IVF | `blood build --release vp9enc.cli.main -o bbvp9enc` |
| `bbav1` | decode AV1 video to raw pictures | `blood build --release av1.cli.main -o bbav1` |
| `bbav1enc` | write AV1 | `blood build av1enc.cli.main -o bbav1enc --release` |
| `bbffv1` | read and write lossless FFV1 | `blood build ffv1.main -o bbffv1` |
| `bbprores` | read and write ProRes 422 and 4444 | `blood build prores.cli.main -o bbprores` |

## Images and filters

| Tool | What it does | Build |
|---|---|---|
| `bbgif` | make GIFs from raw frames | `blood build gif.main -o bbgif` |
| `bbframes` | save the pictures of a video as PNG files | `blood build frames.main --release -o bbframes` |
| `bbjpeg` | read and write JPEG pictures | `blood build jpeg.cli.main --release -o bbjpeg` |
| `bbwebp` | read and write WebP pictures | `blood build --release webp.main -o bbwebp` |
| `bbscale` | make raw pictures smaller or larger | `blood build --release scale.main -o bbscale` |
| `colour-raw` | take raw pictures through [colour filters](colour.md), for comparisons | `blood build libs/colour/raw --release -o colour-raw` |
| `bbthumbs` | thumbnails and contact sheets from H.264 films | `blood build --release thumbs.cli.main -o bbthumbs` |
| `bbedit` | crop, turn, flip, border, logo and fade on raw video | `blood build edit.main --release -o bbedit` |
| `bbtitles` | draw text and subtitles into raw video | `blood build titles.main --release -o bbtitles` |
| `bbconvert` | make an H.264 MP4 smaller in one step | `blood build --release convert.main -o bbconvert` |
| `bbnvidia` | noise reduction and HDR to SDR on NVIDIA cards | `blood build nvidia.cli.main --release -o libs/nvidia/build/bbnvidia` |
