#!/usr/bin/env python3
"""Checks what the program does with processes, pipes and names on Windows.

    python dropin/tools/windows_check.py build/smear.exe

It needs ffmpeg and ffprobe in PATH, makes its own small inputs and leaves nothing behind. `--break-on-purpose` turns the
expectations of one check around, to show that the script notices.
"""
import argparse, ctypes, hashlib, os, shutil, signal, subprocess, sys, tempfile, time
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("smear", type=Path)
parser.add_argument("--break-on-purpose", action="store_true")
opts = parser.parse_args()
SMEAR = str(opts.smear.resolve())
FFMPEG = shutil.which("ffmpeg")
if not FFMPEG or not shutil.which("ffprobe"):
    sys.exit("ffmpeg and ffprobe have to be in PATH")

root = Path(tempfile.mkdtemp(prefix="check smear ü "))
temp = root / "temp"
temp.mkdir()
ENV = dict(os.environ, TEMP=str(temp), SMEAR_SAY="1")
for name in ("TMPDIR", "SMEAR_USE", "SMEAR_FFMPEG", "SMEAR_FFPROBE", "FFREPORT"):
    ENV.pop(name, None)
failed = []


def run(*args, program=SMEAR, env=None, **more):
    more.setdefault("stdin", subprocess.DEVNULL)
    if "input" in more:
        more.pop("stdin")
    return subprocess.run([program, *map(str, args)], capture_output=True, cwd=root, env=dict(ENV, **(env or {})), timeout=120, **more)


def check(name, ok, detail=""):
    print(f"{'ok  ' if ok else 'FAIL'} {name}" + ("" if ok else f": {detail}"))
    if not ok:
        failed.append(name)


def native(r):
    return r.returncode == 0 and b"smear: done by smear" in r.stderr


def handed(r):
    return b"smear: ffmpeg does it" in r.stderr


def left_over():
    return [str(p) for p in root.rglob("*") if ".smear-" in p.name or p.name.startswith("smear-")]


def samples(path):
    """What ffmpeg decodes, so that two files can be compared."""
    r = run("-v", "error", "-i", path, "-f", "framemd5", "-", program=FFMPEG)
    return hashlib.md5(b"\n".join(l for l in r.stdout.splitlines() if not l.startswith(b"#"))).hexdigest() if r.returncode == 0 else r.stderr


def make(path, *args):
    r = run("-v", "error", "-y", *args, path, program=FFMPEG)
    if r.returncode:
        sys.exit(f"ffmpeg cannot make {path}: {r.stderr.decode(errors='replace')}")


try:
    film, wav = root / "film.mp4", root / "sound.wav"
    make(film, "-f", "lavfi", "-i", "testsrc2=s=320x240:r=25:d=4", "-f", "lavfi", "-i", "sine=440:d=4:r=48000", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-ac", "2")
    make(wav, "-f", "lavfi", "-i", "sine=300:d=2:r=48000", "-ac", "2")
    q = ("-v", "error", "-y")

    # Names.
    sub = root / "a folder"
    sub.mkdir()
    for name, inp, out in (
        ("back slashes and a drive", str(film), str(sub / "one.mp4")),
        ("forward slashes and a drive", film.as_posix(), (sub / "two.mp4").as_posix()),
        ("relative names", "film.mp4", "a folder\\three.mp4"),
        ("letters outside ASCII", "film.mp4", "a folder\\übung 映画.mp4"),
        ("the prefix file:", f"file:{film}", f"file:{sub / 'four.mp4'}"),
    ):
        r = run(*q, "-i", inp, "-c", "copy", out)
        made = root / out.removeprefix("file:")
        check(name, native(r) and made.exists() and samples(made) == samples(film), r.stderr)
    r = run(*q, "-i", film, "-c", "copy", film)
    check("an input is never replaced", not native(r) and samples(film) == samples(sub / "one.mp4"), r.stderr)
    r = run(*q, "-i", wav, "-f", "null", "NUL")
    check("NUL keeps nothing", r.returncode == 0 and not any(p.name.lower() == "nul" for p in os.scandir(root)), r.stderr)

    # Files that lose something when a new one takes their place.
    old = root / "old.mp4"
    shutil.copy(sub / "two.mp4", old)
    r = run(*q, "-i", film, "-c", "copy", old)
    check("an ordinary file is replaced", native(r), r.stderr)
    r = run("-v", "error", "-n", "-i", film, "-c", "copy", old)
    t = run("-v", "error", "-n", "-i", film, "-c", "copy", old, program=FFMPEG)
    check("-n leaves a file alone", handed(r) and r.returncode == t.returncode and samples(old) == samples(film), r.stderr)
    subprocess.run(["icacls", str(old), "/grant", "*S-1-1-0:R"], capture_output=True, check=True)
    r = run(*q, "-i", film, "-c", "copy", old)
    rights = subprocess.run(["icacls", str(old)], capture_output=True).stdout
    check("a file with rights of its own keeps them", handed(r) and r.returncode == 0 and rights.count(b"(R)") >= 1, (r.stderr, rights))
    fixed = root / "fixed.mp4"
    shutil.copy(old, fixed)
    os.chmod(fixed, 0o444)
    r = run(*q, "-i", film, "-c", "copy", fixed)
    check("a read-only file stays", r.returncode != 0 and samples(fixed) == samples(film), r.stderr)
    os.chmod(fixed, 0o666)

    # Pipes. The samples contain bytes 10 and 26, which text mode would change.
    theirs = run("-v", "error", "-i", wav, "-f", "s16le", "-", program=FFMPEG)
    ours = run(*q, "-i", wav, "-f", "s16le", "-", env={"SMEAR_USE": "ours"})
    check("samples through standard output", native(ours) and ours.stdout == theirs.stdout and b"\n" in ours.stdout, ours.stderr[:300])
    theirs = run("-v", "error", "-i", film, "-map", "0:v", "-f", "rawvideo", "-", program=FFMPEG)
    ours = run(*q, "-i", film, "-map", "0:v", "-f", "rawvideo", "-", env={"SMEAR_USE": "ours"})
    check("pictures through standard output", native(ours) and ours.stdout == theirs.stdout and len(ours.stdout) == 100 * 115200, ours.stderr[:300])
    piped = run(*q, "-i", "-", "-f", "s16le", "-", env={"SMEAR_USE": "ours"}, input=wav.read_bytes())
    check("standard input from a pipe", native(piped) and piped.stdout == wav.read_bytes()[-len(piped.stdout):] and len(piped.stdout) == 384000, piped.stderr[:300])
    with open(wav, "rb") as f:
        r = run(*q, "-i", "-", "-f", "s16le", "-", env={"SMEAR_USE": "ours"}, stdin=f)
    check("standard input from a file", native(r) and r.stdout == piped.stdout, r.stderr[:300])
    # Nothing here reads WavPack, which shows only when standard input was read.
    sound = root / "sound.wv"
    make(sound, "-i", wav)
    for name in ("a pipe", "a file"):
        out = root / "handed.wav"
        if name == "a pipe":
            r = run(*q, "-i", "-", out, input=sound.read_bytes())
        else:
            with open(sound, "rb") as f:
                r = run(*q, "-i", "-", out, stdin=f)
        same = [run("-v", "error", "-i", p, "-f", "md5", "-", program=FFMPEG).stdout for p in (out, wav)]
        check(f"ffmpeg gets all of standard input again from {name}", handed(r) and r.returncode == 0 and same[0] == same[1] != b"", (r.returncode, r.stderr[:400]))

    # Ends of processes.
    r = run("-v", "error", "-i", "nothing.mp4", "-c", "copy", "x.mp4")
    t = run("-v", "error", "-i", "nothing.mp4", "-c", "copy", "x.mp4", program=FFMPEG)
    check("the status is that of ffmpeg, all 32 bits", r.returncode == t.returncode != 0, (r.returncode, t.returncode))
    words = ['a "b" \\', 'title=x\\"y z', "", "\\\\server\\a b\\", "ü 映", "%PATH%", "a&b|c^d"]
    r = run("-c", "import sys; print(ascii(sys.argv[1:]))", *words, env={"SMEAR_FFMPEG": sys.executable})
    check("SMEAR_FFMPEG names the program, which gets the very same words", r.stdout.decode().strip() == ascii(words), (r.stdout, r.stderr))
    r = run("-i", "nothing.xyz", "out.mp4", env={"PATH": ""})
    check("without ffmpeg the status is 127", r.returncode == 127, r.returncode)
    # Windows passes over an empty entry of PATH, so a program next to the film must not run.
    probe = root / "smear-probe.exe"
    shutil.copy(SMEAR, probe)
    for name, program in (("ffmpeg", SMEAR), ("ffprobe", str(probe))):
        stray = root / f"{name}.exe"
        shutil.copy(Path(os.environ["SystemRoot"]) / "System32" / "where.exe", stray)
        for folders in (";", f"{temp};", f"{temp};;{temp}"):
            r = run("-i", "nothing.xyz", program=program, env={"PATH": folders})
            check(f"{name}.exe of the folder one is in does not run for PATH={folders.replace(str(temp), 'folder')}", r.returncode == 127, (r.returncode, r.stderr))
        stray.unlink()
    copy = root / "ffprobe.exe"
    shutil.copy(SMEAR, copy)
    r = run("-i", "nothing.xyz", program=str(probe), env={"SMEAR_FFPROBE": str(copy)})
    check("a copy called ffprobe.exe is not taken for ffprobe", r.returncode == 127, (r.returncode, r.stderr))
    copy.unlink()
    for form in ("default", "csv", "json"):
        words = ("-v", "error", "-show_entries", "format=duration", "-of", form, film)
        r = run(*words, program=str(probe), env={"SMEAR_USE": "ours"})
        t = run(*words, program=shutil.which("ffprobe"))
        check(f"smear-probe ends its lines as ffprobe does, {form}", native(r) and r.stdout == t.stdout, (r.stdout, t.stdout))
    probe.unlink()
    copy = root / "ffmpeg.exe"
    shutil.copy(SMEAR, copy)
    r = run("-i", "nothing.xyz", "out.mp4", program=str(copy), env={"PATH": f"{root};{Path(FFMPEG).parent}"})
    check("a copy called ffmpeg.exe does not call itself", str(Path(FFMPEG).parent).encode() in r.stderr, r.stderr)
    copy.unlink()

    # A long job, ended from outside in two ways.
    long = root / "long.mp4"
    make(long, "-f", "lavfi", "-i", "testsrc2=s=1280x720:r=30:d=120", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p")
    kernel = ctypes.windll.kernel32

    def children(pid, more=""):
        r = subprocess.run(["powershell", "-NoProfile", "-Command", f"(Get-CimInstance Win32_Process -Filter \"ParentProcessId={pid}{more}\").ProcessId"], capture_output=True, text=True)
        return [int(x) for x in r.stdout.split()]

    def alive(pid):
        h = kernel.OpenProcess(0x100000, False, pid)
        if not h:
            return False
        waiting = kernel.WaitForSingleObject(h, 0) == 0x102
        kernel.CloseHandle(h)
        return waiting

    for name in ("Ctrl-Break", "a kill"):
        p = subprocess.Popen([SMEAR, "-v", "error", "-y", "-i", str(long), "-vf", "scale=640:360", "cut.mp4"], cwd=root, env=dict(ENV, SMEAR_USE="ours"),
                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
        for _ in range(100):
            if left_over() or p.poll() is not None:
                break
            time.sleep(0.05)
        kids = children(p.pid)
        begun = p.poll() is None and bool(left_over())
        p.send_signal(signal.CTRL_BREAK_EVENT) if name == "Ctrl-Break" else p.kill()
        p.wait(20)
        for _ in range(100):
            if not left_over() and not any(map(alive, kids)):
                break
            time.sleep(0.1)
        good = begun and len(kids) >= 2 and not any(map(alive, kids)) and not left_over() and not (root / "cut.mp4").exists()
        if name == "Ctrl-Break":
            good = good and p.returncode == 255
        check(f"{name} ends every process and leaves nothing", good != opts.break_on_purpose, (begun, kids, p.returncode, left_over(), p.stderr.read()[:300]))
    # The process that does the job breaks down when a part of its output is out. ffmpeg has to go on behind that.
    p = subprocess.Popen([SMEAR, "-v", "error", "-i", str(film), "-map", "0:v", "-f", "rawvideo", "-"], cwd=root, env=dict(ENV, SMEAR_USE="ours"), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    got = p.stdout.read(500_000)
    job = children(p.pid, " AND CommandLine LIKE '%rawvideo%'")
    for pid in job:
        os.kill(pid, signal.SIGTERM)
    got += p.stdout.read()
    said = p.stderr.read()
    p.wait(20)
    whole = run("-v", "error", "-i", film, "-map", "0:v", "-f", "rawvideo", "-", program=FFMPEG).stdout
    # Killed in the middle of a write nobody knows how much is out, and then the only right end is an error.
    good = got == whole and p.returncode == 0 and b"ffmpeg goes on after" in said or b"the output broke off" in said and p.returncode == 1 and whole.startswith(got)
    check("ffmpeg goes on where the job broke down, or the status tells", len(job) == 1 and good, (job, p.returncode, len(got), len(whole), said[:300]))
    # Here smear finds the damage itself between two pictures, so it knows how much is out.
    hurt = bytearray(film.read_bytes())
    middle = hurt.index(b"mdat") + (len(hurt) - hurt.index(b"mdat")) * 6 // 10
    hurt[middle:middle + 3000] = bytes(3000)
    (root / "hurt.mp4").write_bytes(hurt)
    words = ("-v", "error", "-i", "hurt.mp4", "-map", "0:v", "-f", "rawvideo", "-")
    r, t = run(*words, env={"SMEAR_USE": "ours"}), run(*words, program=FFMPEG)
    check("ffmpeg goes on behind a damaged picture", b"ffmpeg goes on after" in r.stderr and r.stdout == t.stdout and r.returncode == t.returncode, (r.returncode, t.returncode, len(r.stdout), len(t.stdout), r.stderr[:300]))
    check("no temporary files are left", not left_over(), left_over())
finally:
    for p in root.rglob("*"):
        if p.is_file():
            os.chmod(p, 0o666)
    shutil.rmtree(root, ignore_errors=True)

print(f"{len(failed)} failed")
sys.exit(1 if failed else 0)
