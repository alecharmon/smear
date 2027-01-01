"""Check native -y and conservative handoff for existing output files.

Run python3 dropin/tools/overwrite.py ./smear on Linux or macOS.
"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import wave


def main(program):
    binary = Path(program).resolve(strict=True)
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        source = root / "in.wav"
        with wave.open(str(source), "wb") as audio:
            audio.setparams((2, 2, 48000, 0, "NONE", ""))
            audio.writeframes(bytes(48000 * 4))
        target = root / "out.mp3"
        clean = {k: v for k, v in os.environ.items()
                 if not k.startswith("SMEAR_") and k != "FFREPORT"}
        env = dict(clean, PATH="", SMEAR_USE="ours", SMEAR_SAY="1")

        def run(option, native, output=target, cwd=root):
            before = target.read_bytes() if target.exists() else None
            proc = subprocess.run([binary, option, "-i", source, output],
                                  env=env, cwd=cwd, stdin=subprocess.DEVNULL,
                                  capture_output=True, timeout=30)
            if native:
                assert proc.returncode == 0 and b"done by smear" in proc.stderr, proc.stderr
                assert target.stat().st_size > 1000
            else:
                assert proc.returncode == 127, proc.stderr
                assert target.read_bytes() == before

        run("-y", True)
        payload = target.read_bytes()
        target.write_bytes(b"old output")
        run("-y", True)
        assert target.read_bytes() == payload
        run("-y", True, target.name)
        work = root / "work"
        work.mkdir()
        (work / "alias").symlink_to("..", target_is_directory=True)
        run("-y", True, "alias/out.mp3", cwd=work)
        if sys.platform == "darwin":
            # A new file takes the group of its folder there.
            group = next((g for g in os.getgroups() if g != os.getegid()), None)
            if group is not None:
                own = root.stat().st_gid
                os.chown(root, -1, group)
                target.unlink()
                run("-y", True)
                assert target.stat().st_gid == group
                # Follow the parent link even when the working directory has a different group.
                run("-y", True, "alias/out.mp3", cwd=work)
                run("-y", True)
                os.chown(root, -1, own)
                run("-y", False)
                target.unlink()
                run("-y", True)
        run("-n", False)
        mode = target.stat().st_mode & 0o777
        target.chmod(mode ^ 0o100)
        run("-y", False)
        target.chmod(mode)
        other = root / "original"
        os.link(target, other)
        run("-y", False)
        target.unlink()
        target.symlink_to(other)
        run("-y", False)
        assert target.is_symlink()
        if sys.platform == "darwin":
            target.unlink()
            other.rename(target)
            subprocess.run(["/usr/bin/xattr", "-w", "example.label", "keep", target], check=True)
            run("-y", False)
            assert subprocess.check_output(["/usr/bin/xattr", "-p", "example.label", target]).strip() == b"keep"
    print("Native overwrite and existing-file checks passed")


if __name__ == "__main__":
    main(sys.argv[1])
