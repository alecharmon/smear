# Indexed HEVC decoding with VideoToolbox

Use the optional [`hevc.apple` package](../libs/hevc/apple/) for one or two
HEVC tracks in an MP4, MOV or compatible INSV file. The same
[display indices, timestamps and edit lists](hevc.md#indexed-extraction)
apply on the CPU and the Mac. Each selected track gets its own hardware
decoder. No intermediate movie or FFmpeg process is involved.

## Run on a Mac

Use Blood 0.0.25 and a macOS SDK with VideoToolbox, Core Video and Metal.
This package adds no Apple dependencies to the portable decoder or the
FFmpeg-compatible CLI. The example uses the same YUV and clock format as
[the CPU example](hevc.md#indexed-extraction). Its third argument sets
the submission batch per track. Omit the indices for every picture.

```sh
mkdir -p build
blood build hevc.apple.tools.main --release -o build/vt-pairs
build/vt-pairs dual.mov pair 3 0 23 24 68 > pair.yuv 2> clocks.csv
build/vt-pairs dual.mov 1 3 > second.yuv 2> second.csv
```

The package [requires a hardware decoder](https://developer.apple.com/documentation/videotoolbox/kvtvideodecoderspecification_requirehardwareacceleratedvideodecoder)
and [checks the active decoder](https://developer.apple.com/documentation/videotoolbox/kvtdecompressionpropertykey_usinghardwareacceleratedvideodecoder)
on each session. Hardware refusal is an error. A caller can retry with
`hevc.extract` before its first callback. Discard partial output on error.

## Consume surfaces in Blood

Use the [example manifest](../libs/hevc/apple/tools/package.blood) for the
dependencies and capabilities. Only `hevc.apple` needs `allow_ffi: true`. Provide
`hevc.apple.Native` at the program root. Use the movie and read-only mapping
you would pass to `hevc.extract`.

```blood
fn textures(movie: mp4.Movie, data: [u8], indices: [u64])
    needs { hevc.apple.Native } fails { hevc.Bad } {
    let tracks = [hevc.video_track(movie, 0)?, hevc.video_track(movie, 1)?]
    let cache = hevc.apple.TextureCache.new()?
    defer cache.close()
    hevc.apple.extract(movie, data, tracks, indices) { clocks, images =>
        for k in 0..clocks.len() {
            let y = cache.plane(images[k], 0)?
            defer y.close()
            let uv = cache.plane(images[k], 1)?
            defer uv.close()
            // Use both handles with clocks[k].index, .pts and .timescale.
            if y.metal() == 0 || uv.metal() == 0 {
                fail hevc.Bad { why: "missing texture" }
            }
        }
    }?
}
```

The callback borrows each `Frame`. Its `pixel_buffer()` is a borrowed
`CVPixelBufferRef` represented as a native integer handle. Call `retain()`
to keep a frame beyond the callback. Call `close()` on the retained frame
after use. The [retention example](../libs/hevc/apple/tools/retain.blood)
reads the first pair after closing both decoders and the input.

The cache uses the default Metal device. Binding a plane takes an
exclusive borrow of the cache. Use a separate cache per concurrent
producer. Core Video [automatically flushes unused entries](https://developer.apple.com/documentation/corevideo/cvmetaltexturecacheflush%28_%3A_%3A%29).
Call `cache.flush()` to release unused entries under memory pressure.
Each `Texture` keeps its pixel
buffer and Core Video texture alive. `metal()` borrows the underlying
`id<MTLTexture>`. For asynchronous GPU work, move both textures into a
bounded queue and close them **after the command buffer completes**.
The example closes the views immediately because it only checks the
handles. No plane lock or CPU copy is needed to bind the textures.

| Plane | 8-bit | 10-bit | Size |
| --- | --- | --- | --- |
| 0, Y | R8Unorm | R16Unorm | width × height |
| 1, CbCr | RG8Unorm | RG16Unorm | width/2 × height/2 |

10-bit samples occupy the high bits of the 16-bit words. Sample range
is given by `Frame.full_range`. The views preserve the coded values.
For CPU work, `frame.planar(mut bytes)` overwrites a reusable `Vec<u8>`
with tightly packed Y, Cb, Cr. Pass `true` as a second argument for
luma alone. The 10-bit planar output uses low bits, little endian.
`frame.chunks(mut scratch) { bytes => ... }?` streams the same samples in
Y, Cb, Cr order with up to 1 MiB of reusable `Vec<u8>` storage. The
surface stays locked for the entire call. Consume each slice before
returning. The [example](../libs/hevc/apple/tools/retain.blood) streams
planar samples to standard output.

## Limits

- Require a single stable `hvc1` or `hev1` sample entry, one VPS, SPS and
  PPS in `hvcC`, one complete picture per packet, and an even 8-bit or
  10-bit 4:2:0 picture starting at the top left. Identical in-band
  parameter sets are accepted. Incomplete VUI colour information,
  conflicting container and bitstream range flags, mismatched picture
  and sequence parameter sets, changing settings and unsupported
  profiles fail. An absent HEVC range flag implies video range. A
  contradictory full-range `nclx` flag fails.
- A hardware session must supply the exact sample format and dimensions
  in two IOSurface-backed planes. Devices and sandbox permissions vary.
  A damaged stream can also be concealed by the system decoder.
- Both lanes submit work before waiting. Each copies compressed samples
  for async ownership, normally six at a time. To reduce the number of
  large surfaces held during dense extraction, replace the example call
  with `hevc.apple.extract_batched(movie, map.view_of(), tracks, indices, 3)`
  and keep the same callback. The last argument sets the usual number
  of submissions per track between waits, from 1 through 6. A smaller
  batch can mean more waits. During a seek a lane with
  no pending output can extend its batch until it has issued 24 packets,
  submitted a requested picture or reached 8 MiB of compressed data.
  Each lane has 24 output slots. The decoder checks each picture's media
  PTS before delivery on the edited movie clock. A forward jump to an IDR
  picture reuses the drained session. Other jumps start fresh sessions.
  Preparing a request still walks both sample tables. File mappings,
  decoder reference pictures and surfaces held by the caller are
  additional to the output slots.

## Reproduce the checks

On a Mac with hardware access, build the example above. Run the indexed
test with the [pinned FFmpeg and ffprobe](../CONTRIBUTING.md#check-compatibility)
and libx265 available to Python. It hides them
when invoking the example. With only a path, the example retains the
pair at index zero while decoding later pairs and writes
the retained pictures after closing both decoders. Use an input with
at least 23 pictures on each track for that check.

```sh
blood test libs/hevc/apple --release
python3 dropin/tools/ffmpeg_reference.py run python3 libs/hevc/tools/indexed.py build/vt-pairs
build/vt-pairs dual.mov > retained.yuv
build/vt-pairs dual.mov pair 3 0 > first.yuv
cmp retained.yuv first.yuv
cc -std=c11 -O3 -Wall -Wextra -Werror libs/hevc/apple/tools/test_planes.c -o build/test-planes
build/test-planes
xcrun clang -std=gnu11 -O3 -Wall -Wextra -fobjc-arc libs/hevc/apple/tools/test_metal.m \
    -framework Foundation -framework VideoToolbox -framework CoreFoundation \
    -framework CoreVideo -framework CoreMedia -framework Metal -framework IOSurface -o build/test-metal
build/test-metal
```
