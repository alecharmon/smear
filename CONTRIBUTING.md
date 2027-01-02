# Contributing to smear

Small, reproducible examples are particularly useful. A command that fails,
a slow conversion or an output that differs from FFmpeg can all make a good
first issue. Include the exact arguments, a way to generate the input, the
platform and versions, and the output of `SMEAR_SAY=1`. Remove private paths,
credentials and media you cannot share.

## Find the code

| Area | Start here |
| --- | --- |
| CLI options, dispatch and fallback | [dropin](dropin/), especially [command.blood](dropin/command.blood) and [rules.blood](dropin/rules.blood) |
| Media formats and filters | [libs](libs/) and the [tool reference](docs/tools.md) |
| ffprobe compatibility | [probe](probe/) |
| Apple GPU pipelines | [src](src/), [native](native/) and [scripts](scripts/) |
| Comparisons | [everyday commands](dropin/tools/everyday.txt) and [output checks](dropin/tools/compat_check.md) |

## Build and test

Use [Blood 0.0.25](https://github.com/anomalyco/blood/releases/tag/v0.0.25), pinned
in [workspace.blood](workspace.blood). From the repository root, build the CLI
and run the relevant package tests.

```sh
mkdir -p build
blood build dropin --release -o build/smear
blood test dropin --release
blood test libs/mp3 --release
```

For the library you changed, replace `libs/mp3` with its directory (and its
`tool` package when changing CLI code). MP4 tests use a debug build, so run
`blood test libs/mp4` and `blood test libs/mp4/tool`.
The [Mac GPU tool](docs/mac-gpu.md#build) has a separate build and test path.

## Update the agent skill

Edit [SKILL.md](.agents/skills/smear/SKILL.md) and run
`python3 dropin/tools/embed_skill.py`. Commit the regenerated
`dropin/skill.blood` with the skill. CI compares the output of
`smear --skill` against the source byte for byte.

## Build an installable archive

Run `dropin/pack/pack.sh build/release` on each supported host with the
official Blood 0.0.25 distribution. If `blood` is a symlink, set `BLOOD_DIST`
to the directory with the compiler and its notices. Linux builds need
OpenSSL 3 development headers and `readelf`. Use the archive checksums to
update [the Homebrew formula](Formula/smear.rb) for a new version.

## Check compatibility

CI and the comparison tools pin **FFmpeg and ffprobe 9.1**. This reference
is separate from the CLI fallback. Build it once from the checksum-verified
[upstream archive](https://ffmpeg.org/releases/ffmpeg-9.1.tar.xz) or supply
a matching pair via `FFMPEG` and `FFPROBE`. See the
[dependencies and matrix commands](dropin/tools/compat_check.md).

```sh
python3 dropin/tools/ffmpeg_reference.py build
python3 dropin/tools/ffmpeg_reference.py check
python3 dropin/tools/ffmpeg_reference.py run python3 dropin/tools/packet_audio.py build/smear
```

Use `run` for individual tests and library benchmarks that look up tools
on `PATH`. The matrix and compatibility commands check both versions
directly. This example generates inputs in a fresh directory and checks
MP3 encoding.

```sh
work=$(mktemp -d)
python3 dropin/tools/media.py synthetic "$work/media"
python3 dropin/tools/compat_check.py build/smear "$work/media" "$work/check.json" --cases 23 --runs 0
```

- Check both the native route and fallback. Keep unsupported combinations intact
  so FFmpeg receives the full original command.
- Test one successful example and at least one relevant boundary, such as a
  missing stream, malformed file or unsupported option. Add regression coverage
  with the change.
- For performance work, record hardware, tool versions, arguments, raw times and
  the output checks. Use identical inputs and alternate the execution order. For
  lossy encodes, include size and quality differences alongside speed.
- Write implementations from specifications and independent measurements. Use
  FFmpeg as an external reference. Include source references for any new tables
  or test fixtures.

## Send a pull request

Create a topic branch from `main`. Keep generated media, local binaries and
profiling caches out of the change. Run `git diff --check`, describe the behavior
before and after, and include the commands you tested. Note any platform you
couldn’t test. The [Linux workflow](.github/workflows/test.yml) builds the CLI
and tests the affected packages.
