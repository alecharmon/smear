# An HEVC decoder in Blood: `bbhevc`

## Limitations

Always with a message and exit status 1:

- 4:0:0, 4:2:2 and 4:4:4; more than 10 bits; pictures with more than 35,651,584 samples (level 6.2).
- Streams with several layers: scalable, multiview and 3D video. Also their base layer, which this decoder could show.
- The tools of the range extensions and of the screen content extensions.
- **Streams that name only profiles 4 and above, even if they use nothing of them.** The rule for this work was that every stream outside the three profiles is refused. Two streams of the suite (GENERAL_8b_420 and GENERAL_10b_420) and files from x265 with `keyint=1` fall under it, although their pictures came out right when the check was left out. To accept them, remove the line with `foreign > 0` in `libs/hevc/params.blood`.
- Damaged streams, from the first damaged picture on; pictures that refer to missing ones.

Pictures of interlaced video are decoded as they are in the stream, one field after the other.

## Usage

```
blood build hevc.cli.main -o bbhevc
bbhevc decode IN.mp4 [--frames N] [--keyframes] [--threads N] -o OUT      (- is the standard output)
```

IN is an MP4 or MOV file, of which the edit list is respected, or a stream with start codes. With 8 bits the output is yuv420p, with 10 bits yuv420p10le, cropped as the stream says. When either luma or chroma has more than 8 bits, both take two bytes a sample and keep their own depth.

Other packages get pictures one after the other from `hevc.Video.next`; the head of `libs/hevc/decoder.blood` shows how. The output never depends on the number of threads.

## Indexed extraction

For hardware decoding on macOS, see [VideoToolbox and Metal](hevc-apple.md).

Use [`hevc.extract`](../libs/hevc/extract.blood) with one HEVC track, or a
pair from the same MP4 or MOV in file order. Resolve a zero-based video
ordinal with `hevc.video_track(movie, n)`. It counts every video codec and
skips audio. In an HEVC/AAC/HEVC file the second video has absolute index 2.

The [example](../libs/hevc/pairs/main.blood) takes a path, a video ordinal
or `pair`, a thread count per track and optional display indices. It writes
raw YUV pictures to standard output in display order, with both pictures
of each pair in track order. Standard error receives CSV rows of
`track,index,pts,timescale`. Discard partial output on failure.

```sh
mkdir -p build
blood build hevc.pairs.main --release -o build/pairs
build/pairs dual.mov pair 3 0 23 24 68 > pair.yuv 2> clocks.csv
build/pairs dual.mov 1 1 > second.yuv 2> second.csv
python3 libs/hevc/tools/indexed.py build/pairs
```

- Pass the movie and the read-only mapping of the same file. The callback
  borrows pictures and clocks until it returns. The display indices start
  at zero and must strictly increase. An empty list means all pictures.
- A clock gives seconds as `pts / timescale`. `Clock.same_time` compares
  the fractions exactly. Edits preserve initial delays and repeated
  sections. A cut within a picture starts with the next whole picture.
  Non-unit rates, incomplete composition offsets and ambiguous times
  fail with `hevc.Bad`. Paired tracks must agree in length and at every
  presentation time, even those outside a sparse request.
- Each run starts at a preceding sync sample, including references for
  B pictures before an open group. Without a sync table the decoder starts
  at the beginning. A missing picture fails the request.
- Both decoders share the mapping and headers. Each uses 1 to 64 threads
  and retains a bounded number of decoded frames. Index preparation
  visits the sample tables even for a sparse request. Its memory grows
  with the number of packets and displayed pictures, each limited to
  `mp4.MOST` per track. Mapped file pages can also contribute to RSS.

## Colour metadata

When converting a decoded frame, read the sequence parameter set for
**that track**. `hevc.Sequence.read` accepts an unescaped SPS including
the two-byte unit header. The returned sequence exposes the following
HEVC Annex E fields without altering the decoded samples.

| Field | Meaning when present | Default when absent |
| --- | --- | --- |
| `full_range` | Full or video range | `.None`, implying video range |
| `primaries`, `transfer` | Colour primaries and transfer characteristics | 2, unspecified |
| `matrix` | Matrix coefficients, e.g. 1 for BT.709 | `.None` |
| `chroma_location` | Top and bottom field sample locations, in that order | `.None` |

Check `signal_complete` before using these values. It is false if a
malformed VUI prevented the decoder from reading the fields above.
The decoder still accepts some old encoder output with incomplete
display information. An absent VUI is valid and yields the defaults.
The sequence describes the bitstream only. Check any MOV colour tags
separately. Keep the matrix independent of the range and picture size.
