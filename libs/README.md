# Media libraries

Each directory is a Blood package in the root [workspace](../workspace.blood).
Moving a package here keeps its import name intact. From the repository root,
use a directory to test a single library and an entry point to build its CLI.

```sh
blood test libs/mp3 --release
blood build mp3.cli.main --release -o bbmp3
```

| Area | Packages |
| --- | --- |
| Containers and streaming | [mp4](mp4/) · [mkv](mkv/) · [hls](hls/) · [net](net/) |
| Video codecs | [h264](h264/) · [h264enc](h264enc/) · [hevc](hevc/) · [hevcenc](hevcenc/) · [av1](av1/) · [av1enc](av1enc/) · [vp9](vp9/) · [vp9enc](vp9enc/) · [ffv1](ffv1/) · [prores](prores/) |
| Audio codecs | [aac](aac/) · [ac3](ac3/) · [dts](dts/) · [flac](flac/) · [mp3](mp3/) · [opus](opus/) · [vorbis](vorbis/) |
| Audio processing | [loud](loud/) · [resample](resample/) · [sound](sound/) |
| Images and text | [frames](frames/) · [gif](gif/) · [jpeg](jpeg/) · [webp](webp/) · [thumbs](thumbs/) · [titles](titles/) · [subs](subs/) |
| Video processing | [capture](capture/) · [convert](convert/) · [edit](edit/) · [nvidia](nvidia/) · [scale](scale/) |

See the [command reference](../docs/tools.md) for build targets.
