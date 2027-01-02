# Vorbis in Blood: `bbvorbis`

## Commands

```
blood build vorbis.cli.main --release -o bbvorbis
bbvorbis decode IN.ogg|IN.webm|IN.mkv -o OUT.wav
      --format s16|s24|s32|f32
      --stream N                       # one stream of a chained Ogg file, counted from 1
      --threads N                      # the result does not depend on it

blood build mkv.cli.main --release -o bbmkv
bbmkv mp4 IN.webm --sound aac [--sound-bitrate 128k] -o OUT.mp4
```

`decode` takes all Vorbis streams of an Ogg file that stand one after another and joins them, or the first Vorbis track of a WebM or Matroska file. Other streams beside it, such as pictures, are passed over. It prints one line of JSON. The exit status is 0, or 1 with a message, or 2 for wrong use. A failed run leaves no output file.

**Start and end.** In an Ogg file the granule positions decide: samples before position 0 are left out, and so are those behind the position of the last page. In WebM and Matroska the discard padding and the codec delay do.

**Channels** are written in the order of WAV files, with the loudspeakers named in the header, as ffmpeg's own decoder does. `oggdec` 1.4.2 leaves five channels in the order of the stream, puts six in an order of its own, and its files with seven and eight channels cannot be used. ffmpeg with libvorbis leaves the order of the stream for all.

**Damage.** A page of an Ogg file that is missing or fails its checksum becomes silence of the length that the next page tells, up to 10 s, so what follows keeps its place. In WebM a step forward in the times does the same. libvorbis and ffmpeg leave such gaps out, and the sound becomes shorter.

### For other packages

| | |
|---|---|
| `read_source(fd)`, `read_matroska(fd, track)` | the packets of a file |
| `Track.new(source)`, `Worker.new(channels)`, `Worker.listen(track, fd, from, to, out, apart)` | any stretch of the sound, as numbers in single precision |
| `to_aac(track, fd, bitrate, threads)` | the sound as AAC packets |
| `read_head`, `read_setup`, `read_private`, `Decoder.packet` | single packets from elsewhere |

## Limitations

- More than 8 channels, and more than 100,000,000 samples per second.
- Streams of one file with different rates or channels, because a WAV file has one of each; `--stream` chooses one.
- Setups that break the specification: codes that overfill or do not fill their tree (a single word of one bit is allowed), books without the values that are needed, two points of a floor at the same place, numbers of things that do not exist.
- Matroska tracks that are encrypted or compressed with zlib, bzip2 or LZO.
