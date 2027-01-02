# Colour filters

Smear runs six of FFmpeg's colour filters itself, several of them in one
`-vf`, together with its other video filters. On Linux and Windows for x86-64 the
samples are the same as those of FFmpeg 6.1, measured with 6.1.1 on both.
With a later FFmpeg installed, `colorbalance`, `curves` and `lut3d` are
[left to it](#other-versions-of-ffmpeg).

```sh
smear -i input.mp4 -vf "scale=1080:-2,fps=30,eq=saturation=1.2:contrast=1.05,colorbalance=rs=.05:bs=-.05,unsharp=5:5:0.5,vignette=PI/5" \
  -pix_fmt yuv420p -c:v libx264 -crf 20 -c:a copy graded.mp4
smear -ss 3 -i input.mp4 -frames:v 1 -vf "curves=preset=lighter,lut3d=look.cube" cover.png
```

Keep `-pix_fmt yuv420p`, or put `format=yuv420p` at the end of the chain. Behind `colorbalance`,
`curves` and `lut3d` FFmpeg otherwise writes 4:4:4 H.264, which many players
cannot show, and Smear leaves such a command to FFmpeg. A JPEG picture behind
one of the three needs `format=yuv420p` in the chain.

| Filter | Options that run natively |
| --- | --- |
| `eq` | `contrast`, `brightness`, `saturation`, `gamma`, `gamma_r`, `gamma_g`, `gamma_b`, `gamma_weight` |
| `colorbalance` | `rs` to `bh` |
| `unsharp` | both sizes from 3 to 13 and both amounts |
| `vignette` | `angle`, `x0`, `y0`, `mode`, `dither` |
| `curves` | all presets, and points for `master`, `red`, `green`, `blue` and `all` |
| `lut3d` | `.cube` files over 0 to 1 with 2 to 256 points on a side and up to 64 MB; `tetrahedral`, `trilinear` and `nearest` |

A table on a drive of Windows is named as for FFmpeg, which needs a backslash in front of the colon
and quotes around it. Slashes can go either way, but each backslash counts only when it is written twice:

```powershell
smear -i input.mp4 -vf "lut3d='C\:/looks/warm.cube'" -pix_fmt yuv420p output.mp4
smear -i input.mp4 -vf "lut3d='C\:\\looks\\warm.cube'" -pix_fmt yuv420p output.mp4
```

Inputs are 4:2:0 films with 8 bits in the narrow range, and RGB PNG files. Outputs
are H.264, HEVC and VP9 films, and PNG or JPEG pictures of films; a PNG input gives a PNG.

## What stays with FFmpeg

Use `SMEAR_SAY=1` to see the reason.

- Values that change with time (`eval=frame`, expressions with `n` or `t`), and
  values outside of the range that the option takes.
- `colorbalance=pl`, `vignette=aspect`, `curves=interp`, `psfile` and `plot`, the
  `pyramid` and `prism` tables, and tables in `.3dl`, `.dat`, `.m3d` and `.csp` files.
- Films with 10 bits, 4:2:2 or the full range, JPEG files as input, and PNG files with transparency or in gray.
- `scale` or `-s` behind `colorbalance`, `curves` or `lut3d`, and a crop or
  border at an odd place there. Put the scaler in front, or `format=yuv420p` in between.
- `fps` behind a vignette with its usual dither, and `-ss` behind the input with
  one: the dither depends on the number of the picture. In front of it both are fine.
- Vignettes where a pixel lies just on the edge of the dark area or a black
  corner would have to become lighter.
- `colorbalance`, `curves` and `lut3d` with another FFmpeg than release 6.
- Backslashes in other places than the value of `lut3d`.
- All of these filters on macOS and on Linux and Windows for ARM. FFmpeg's code for other
  processors rounds in other ways. Smear reads from its own program what it was built for.

## Other versions of FFmpeg

From 7.0 on, FFmpeg turns red, green and blue back by the matrix of the film instead of
BT.601. On a BT.709 film, samples behind `colorbalance`, `curves` and `lut3d` then differ
from those of 6.1 by about 7 to 12 steps on average and up to 28. Smear always has the colours
of 6.1, so it does these three only if they are the ones you would get otherwise:

| The FFmpeg that would do the job | `colorbalance`, `curves`, `lut3d` | `eq`, `unsharp`, `vignette` |
| --- | --- | --- |
| Release 6 | Smear | Smear |
| Any other release | FFmpeg | Smear |
| One whose version cannot be read | FFmpeg | Smear |
| None | Smear, with the colours of 6.1 | Smear |

It is the program in `SMEAR_FFMPEG`, or else the first `ffmpeg` in `PATH`. `SMEAR_USE=ours` changes nothing
here. Smear reads the version out of the file without starting it, and only for a chain
with one of the three. With the file in memory already that
took less than a millisecond on Linux for a program of 170 MB, and 0.3 and 3 ms on Windows for builds of 6.1.1 and 9.1. A script or a small launcher in front of FFmpeg has no version to
read, and nightly builds without a number may have none; name the program itself in `SMEAR_FFMPEG` then.

`eq`, `unsharp` and `vignette` gave the same samples in 6.1, 7.0, 7.1, 8.0, 8.1, 9.0 and 9.1. FFmpeg 4.2
rounds differently in more places. Versions 5 and 6.0 have not been measured.

## Colours of BT.709 films

FFmpeg 6.1 turns red, green and blue back into light and colours by BT.601, whatever
the film was, and no longer tells a matrix in the output. So a film of BT.709
changes a little in hue behind `colorbalance`, `curves` or `lut3d`. Smear does the
same, because a chain should look alike in both programs. `eq`, `unsharp` and
`vignette` alone keep the colours and the matrix of the film.

`scale` has its own weights ([the scaler](scale.md)), so pictures behind it can differ by a
step here and there as they do without colour filters. The colour filters then
work on those pictures in the same way.

## How the arithmetic was found

From the [FFmpeg filter documentation](https://ffmpeg.org/ffmpeg-filters.html), from ITU-R BT.601 and BT.709, and
by giving FFmpeg 6.1 pictures whose output tells one number at a time. Its source was not used.

- **Order of forms.** `-v verbose` names each conversion that FFmpeg puts between two
  filters. It waits until a filter asks for another form. Colours between two
  filters for RGB stay full (4:4:4). A scaler, and the cut for `-ss` or `-t` in front of the
  input and the turn of a phone film, give what the next filter asks for.
- **YUV to RGB.** One colour at a time shows products in units of 1/8192, each
  rounded down. From 4:4:4 the sum is rounded once, in 32 bits.
- **RGB to YUV.** Single pixels show the factors of BT.601 in units of 1/32768. Single
  rows show eight weights for a colour row of half the height; their sizes came
  from a search over all sets that fit 12 bits. The last row is summed without rounding in between.
- **eq.** All 256 samples at many settings give a slope in units of 1/4096 and an offset, or a table once a gamma is given.
- **colorbalance.** All pairs of a sample and a lightness give a shift for each lightness. The
  curves over shadows, middle and highlights are straight lines, 0.25 and 0.333 from the ends, times 0.7.
- **unsharp.** Single bright pixels show binomial weights. The amount counts in units of 1/65536.
- **vignette.** A white picture shows the fourth power of a cosine over whole-pixel distances. With the
  dither on, the samples of a level picture show a linear congruential sequence; 3000 in a row leave one pair of constants.
- **curves.** Natural cubic splines through the points (any text on numerical methods has them).
  With `-v debug` FFmpeg prints the values of a curve, and the place where two pieces meet comes twice. Those
  places, rounded to three decimals, are the points of the presets; they give all 256 entries of each table.
- **lut3d.** Tables with a single point set to one show which corners of a cell count for each interpolation.

`libs/colour/bench/check.py` compares the library with FFmpeg on settings made by
chance, `dropin/tools/colour_chains.py` does the same with whole commands, and
`dropin/tools/table_paths.py` tries the ways to name a table on a drive. They need an FFmpeg 6.1,
in `PATH` or in `FFMPEG`, and run on Windows too.

```sh
blood build libs/colour/raw --release -o build/colour-raw
python3 libs/colour/bench/check.py build/colour-raw 1 300
python3 dropin/tools/colour_chains.py build/smear 1 150
python3 dropin/tools/table_paths.py build/smear
```

## Speed

By default Smear encodes H.264 itself from `-crf 20` to 35 and HEVC from 24 to 32, both with the presets
it has measured, and leaves other values to FFmpeg, with or without colour filters. `SMEAR_USE=ours` lifts
that. Commands left to FFmpeg take as long as FFmpeg does.

At the same `-crf` Smear's H.264 films are smaller and less like the source than FFmpeg's. The tables therefore compare films
that are equally near to the unpacked result of the chain: FFmpeg has `-crf 20`, and Smear the largest whole number whose
luma PSNR is at least that of FFmpeg. **Every film row ran with `SMEAR_USE=ours`**, and those below the limits above need it.

The films are a fractal with noise: 120 pictures of 1080p and 45 of 4K. The chain is `eq`, `colorbalance`, `unsharp` and
`vignette` as at the top. FFmpeg is 6.1.1 with its own number of threads, and times are medians of runs in turns.

Linux, a virtual machine with four cores (Xeon, 2.1 GHz), three runs for films and nine for stills:

| Job | Smear | FFmpeg | Faster | Size of Smear's film | Peak memory, MB |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1080p to H.264, no filter | 4.46 s, `-crf 18` | 5.57 s | 1.2 times | 2% smaller | 561 and 602 |
| 1080p to H.264, chain | 5.07 s, `-crf 18` | 8.92 s | 1.8 times | 2% larger | 569 and 651 |
| 1080p to 720p at 24 fps, chain, H.264 | 2.08 s, `-crf 18` | 3.76 s | 1.8 times | 7% larger | 290 and 380 |
| 1080p to HEVC, chain | 5.98 s, `-crf 24` | 12.54 s | 2.1 times | 6% smaller | 624 and 576 |
| 4K to H.264, chain | 6.01 s, `-crf 18` | 13.42 s | 2.2 times | 23% larger | 1058 and 2026 |
| A PNG still out of 1080p, chain | 0.20 s | 1.10 s | 5.5 times | | 82 and 189 |
| A PNG still out of 4K, chain | 0.52 s | 3.31 s | 6.3 times | | 271 and 567 |

Windows 11, an x86-64 laptop with 16 threads, five runs for films in the table and nine for stills:

| Job | Smear | FFmpeg | Faster | Size of Smear's film | Peak memory, MB |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1080p to H.264, no filter | 6.16 s, `-crf 19` | 7.26 s | 1.2 times | 7% larger | 775 and 907 |
| 1080p to H.264, chain | 6.19 s, `-crf 19` | 9.12 s | 1.5 times | 3% larger | 779 and 996 |
| 1080p to 720p at 24 fps, chain, H.264 | 2.29 s, `-crf 19` | 3.22 s | 1.4 times | the same | 520 and 582 |
| 1080p to HEVC, chain | 9.37 s, `-crf 23` | 17.57 s | 1.9 times | 12% smaller | 974 and 785 |
| 4K to H.264, chain | 9.70 s, `-crf 18` | 15.35 s | 1.6 times | 14% larger | 1451 and 2983 |
| A PNG still out of 1080p, chain | 0.22 s | 1.29 s | 5.8 times | | 157 and 311 |
| A PNG still out of 4K, chain | 0.74 s | 4.69 s | 6.4 times | | 509 and 1051 |

- Smear's PSNR is then 0.1 to 0.6 dB higher, and 1.55 dB in 4K on Windows. One step further in 4K, `-crf 19` is 0.2 dB below FFmpeg
  with a film 11% larger on Linux, and 0.14 dB below with one 7% smaller on Windows (1.7 times faster, three runs).
- HEVC needs more memory than FFmpeg does: 8% on Linux and 24% on Windows.
- By default, with `-crf 20` in both, the 1080p chain to H.264 took 4.8 and 10.0 s on Linux. Smear's film was
  16% smaller there with 1.6 dB less than FFmpeg's, and 18% smaller with 0.9 dB less on Windows.
- Against FFmpeg 9.1 on Windows, `eq`, `unsharp` and `vignette` to H.264 with `-crf 19` were 1.2 times faster in 1080p (film 11% larger) and 1.4 times in 4K
  (2% larger), in three runs each. Chains with `colorbalance`, `curves` or `lut3d` go to that FFmpeg and gain nothing.

One filter by itself on Linux, from the film to plain samples. The cost is processor time for a picture on top of decoding.

| Filter | 1080p, Smear and FFmpeg | 4K, Smear and FFmpeg | Whole 1080p job |
| --- | ---: | ---: | ---: |
| `eq`, no gamma | 0.8 and 0.8 ms | 5.0 and 2.3 ms | 1.1 times faster |
| `eq` with gamma | 1.3 and 1.8 ms | 6.7 and 7.0 ms | 1.2 times |
| `colorbalance` | 4.5 and 53 ms | 20 and 211 ms | 3.8 times |
| `unsharp=5:5:0.5` | 1.4 and 14 ms | 6.8 and 55 ms | 1.9 times |
| `vignette` | 5.6 and 6.8 ms | 29 and 38 ms | 1.3 times |
| `curves` | 4.1 and 10 ms | 18 and 41 ms | 1.6 times |
| `lut3d`, 33 points | 23 and 54 ms | 94 and 213 ms | 2.1 times |
