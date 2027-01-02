#!/usr/bin/env python3
"""Compare the ways to name a table on a drive, as in lut3d='C\\:/looks/warm.cube', with FFmpeg.

table_paths.py SMEAR

FFMPEG names another ffmpeg than that in PATH; it has to be a 6.1, because smear hands lut3d to others. On Windows the tables are in a folder for passing files with its real
drive. Elsewhere a folder with the name `C:` takes the place of the drive. Every name that FFmpeg can open must give the same picture, and every name that it cannot open must fail.
"""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "libs/colour/bench"))
import check

# DRIVE and FOLDER stand for the place, such as C and /looks. In \FOLDER each slash of the folder is a backslash, and it is written with one, two or four of them.
FORMS = [
    r"lut3d='DRIVE\:FOLDER/look.cube'", r"lut3d=file='DRIVE\:FOLDER/look.cube'", r"lut3d=DRIVE\\:FOLDER/look.cube", r"lut3d=file=DRIVE\\:FOLDER/look.cube:interp=trilinear",
    r"lut3d='DRIVE\:\\FOLDER\\look.cube'", r"lut3d=file='DRIVE\:\\FOLDER\\look.cube':interp=nearest", r"lut3d=DRIVE\\:\\\\FOLDER\\\\look.cube",
    r"lut3d='DRIVE\:FOLDER/look.cube:interp=trilinear'", r"lut3d='file=DRIVE\:FOLDER/look.cube'", r"eq=contrast=1.1,lut3d='DRIVE\:FOLDER/look.cube',vignette",
    r"lut3d='DRIVE\:FOLDER/é look.cube'", r"lut3d='DRIVE\:FOLDER/a,b=c.cube'", r"lut3d= 'DRIVE\:FOLDER/look.cube'", r"lut3d='DRIVE\:FOLDER/look.cube' ,vignette",
    # These say something else than they seem to.
    r"lut3d='DRIVE:FOLDER/look.cube'", r"lut3d=DRIVE:FOLDER/look.cube", r"lut3d=DRIVE\:FOLDER/look.cube", r"lut3d='DRIVE\:\FOLDER\look.cube'", r"lut3d='DRIVE\\:FOLDER/look.cube'",
    r"lut3d=DRIVE\\:FOLDER/look.cube:trilinear", "lut3d='DRIVE\\:FOLDER/look.cube'\\",
]


def main():
    smear, other = os.path.abspath(sys.argv[1]), shutil.which(check.FFMPEG) or sys.exit("there is no ffmpeg")
    wrong = native = 0
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as top:
        windows = os.name == "nt"
        drive, folder = (os.path.splitdrive(top)[0][0], os.path.splitdrive(top)[1].replace("\\", "/")) if windows else ("C", "/looks/one")
        os.makedirs(Path(top) if windows else Path(top) / "C:/looks/one", exist_ok=True)
        os.chdir(top)
        place = Path(top) if windows else Path("C:/looks/one")
        check.write_cube(place / "look.cube", 17, 1, 0)
        for name in ("é look.cube", "a,b=c.cube"):
            shutil.copy(place / "look.cube", place / name)
        if not windows:
            # A backslash is a letter of the name here, so the name without a folder is the one to find.
            shutil.copy(place / "look.cube", "C:\\looks\\one\\look.cube")
        base = ["-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=128x96:r=5:d=1"]
        subprocess.run([other, *base, "-frames:v", "1", "in.png"], check=True, capture_output=True)
        env = dict({k: v for k, v in os.environ.items() if not k.startswith("SMEAR_")}, SMEAR_USE="ours", SMEAR_SAY="1", SMEAR_FFMPEG=other)
        for form in FORMS:
            # One, two or four backslashes in front of the word say how each of the folder's is written.
            n = len(form.split("FOLDER")[0]) - len(form.split("FOLDER")[0].rstrip("\\"))
            text = form.replace("\\" * n + "FOLDER", folder.replace("/", "\\" * n)) if n else form.replace("FOLDER", folder)
            text = text.replace("DRIVE", drive)
            got = []
            for program, out in ((smear, "0.png"), (other, "1.png")):
                r = subprocess.run([program, "-v", "error", "-y", "-i", "in.png", "-vf", text, "-frames:v", "1", out], capture_output=True, encoding="utf-8", errors="replace", env=env)
                pixels = subprocess.run([other, "-v", "error", "-i", out, "-pix_fmt", "rgb24", "-f", "rawvideo", "-"], capture_output=True).stdout if r.returncode == 0 else None
                got.append((pixels, "done by smear" in r.stderr))
                Path(out).unlink(missing_ok=True)
            same = got[0][0] == got[1][0]
            wrong += not same
            native += got[0][1]
            print("alike    " if same else "DIFFERENT", "smear " if got[0][1] else "ffmpeg", "a picture" if got[1][0] else "an error ", form)
        os.chdir(os.path.dirname(top))
    print(f"{len(FORMS)} names, {native} done by smear, {wrong} different")
    return 1 if wrong else 0


if __name__ == "__main__":
    raise SystemExit(main())
