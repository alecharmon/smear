# Loudness in Blood: `bbloud`

## Commands

```
bbloud measure FILE.wav
bbloud measure --rate 48000 --channels 2 --format s16 -          # raw samples from standard input
bbloud level --to -16 --peak -1.5 IN.wav -o OUT.wav
```

One line of JSON is the answer. `measure` gives integrated loudness, range, highest momentary and short-term loudness and true peak. `level` adds the method (`gain` or `gain and limiter`), the gain, the most the limiter took away, whether the target was reached, and the loudness before and after.

Input: WAV with 16, 24 or 32 bit whole numbers or 32 bit floating point, 1 to 8 channels, 8 to 384 kHz, WAVE_FORMAT_EXTENSIBLE, and RF64 or BW64 for files over 4 GB. The output has the format of the input. Text and marker chunks (`LIST`, `bext`, `iXML`, `cue` and others) are kept; loudness values in `bext` are cleared because they are no longer true.

## How the sound is split

1. **Blocks** start at places that depend only on the format of the file, not on the number of threads. A block is eight stretches of up to 3 s, filtered side by side in the eight lanes of a vector. Each thread takes the next free block.
2. **The error.** A filter remembers what came before. Every stretch therefore starts 300 ms early with empty filters, and those 300 ms are not counted. The slowest part of the filter fades by 2080 dB per second, so what is missing is more than 600 dB below the sound before it. The rounding of the arithmetic is far larger than that, and the answer is printed with two digits after the point. A test compares the energies of the pieces with one long run; they agree to a part in 10,000,000,000.
3. **The same result for any number of threads.** The energies of the blocks are put in order before anything is added up. Tests compare 1, 2, 3 and 7 threads for equal numbers and levelled files for equal bytes. On three of the long clips the files written with 1 and 4 threads were also equal.
4. **True peak.** Three points are worked out between neighbouring samples (one from 88.2 kHz, none from 176.4 kHz), with a filter of 32 samples. Places that cannot be higher than the highest point so far are skipped; this does not change the result.
5. **The limiter** looks 2 s back and 5 ms ahead. The gain starts from full at that place, and what is missing has faded to 2e-9.
6. **The gain.** The limiter takes some loudness away, so the gain is raised until the result is within 0.03 LU of the target. It stops when less than a quarter of a raise arrives.

## Silence

Smear can detect silence in mono or stereo WAV (16-bit or floating point),
MP3, AAC and Opus. Use `mono=1` to report each channel separately.

```sh
smear -i talk.mp3 -af silencedetect=noise=-30dB:d=0.5 -f null -
```

`noise`, `duration` and `mono` can be set by name or by position.
Smear passes 24-bit WAV, output-side `-ss` or `-t`, and changes to the sample
rate or channel count to FFmpeg.

By default, Smear uses FFmpeg for FLAC because it decodes faster and for
Vorbis because small decoder differences can shift silence boundaries.
Set `SMEAR_USE=ours` to opt into native detection on those inputs.

## Limits of the standalone `bbloud` tool

- Only WAV. For other formats ffmpeg has to decode, and then its time counts.
- The standalone `bbloud` tool uses one gain for the whole file. The drop-in CLI also implements dynamic `loudnorm` as described below.
- Whole-number output is rounded without dither. In 16 bit a file that is turned down a lot loses its quietest detail, as with `volume` in ffmpeg.
- A file with a data length beyond its end is refused as cut off, not measured in part.
- Raw samples from standard input can be measured but not levelled.
