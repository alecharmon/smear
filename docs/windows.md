# smear on Windows

The CLI and `smear-probe` run natively on Windows x86-64 with AVX2. They need
no WSL. Commands that smear can't handle go to `ffmpeg.exe` or `ffprobe.exe`
on your path, as on other systems.

## Build

Install [Blood 0.0.25](https://github.com/anomalyco/blood/releases/tag/v0.0.25)
and Visual Studio with the C++ and Clang components. `clang.exe` and
`lld-link.exe` have to be on your path. Clone with Unix line endings.

```powershell
git clone -c core.autocrlf=false https://github.com/alecharmon/smear.git
cd smear
mkdir build
blood build dropin --release -o build/smear.exe
copy build\smear.exe build\smear-probe.exe
```

Check a build with Python 3.9 or later, `ffmpeg` and `ffprobe`:

```powershell
python dropin\tools\windows_check.py build\smear.exe
```

## What is different

- File names can have either slash and a drive letter, such as `C:\film.mp4`.
  `C:film.mp4`, device names and names with a second stream go to FFmpeg.
- In a filter the colon behind a drive needs a backslash and quotes, as in FFmpeg:
  `-vf "lut3d='C\:/looks/warm.cube'"`. [Colour filters](colour.md) has more.
- `NUL` works like `/dev/null` with `-f null`.
- Windows has no `fork` or `exec`. smear starts itself a second time for the
  job, and stays until FFmpeg has ended when it hands over. The exit status is
  that of FFmpeg.
- Ctrl-C, Ctrl-Break and closing the console end every process and remove the
  temporary files. This also holds when smear is ended from Task Manager.
- A file that is read-only, hidden or has rights of its own is left to FFmpeg.
- Temporary files go to `TMPDIR`, and to `TEMP` if that is not set.

## Not supported

- `smear-tls`. FFmpeg opens HTTPS inputs.
- Screen capture, frame processing on NVIDIA cards and the Mac GPU tool.
- With Blood 0.0.25 some library tests don't link, because the compiler asks
  for `__udivti3`. The CLI brings its own. Blood 0.0.26 fixed that.
