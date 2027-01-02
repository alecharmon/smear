#!/bin/sh
# What a pull request has to pass: dropin/ci.sh BASE. Builds the program of dropin/ and runs the tests of every package with a changed file, one after the other.
#
# A change of the member list, of this script or of the workflow counts as one of dropin/. The package for the Mac at the root is left out: it does not build on Linux.
set -eu
cd "$(dirname "$0")/.."
base=$1
# The harness tests use synthetic data and the Python standard library.
python3 dropin/tools/test_benchmark_page.py
python3 dropin/tools/test_ffmpeg_reference.py
packages=dropin
for f in $(git diff --name-only "$base...HEAD" | grep -E '\.(blood|c|h)$' || true); do
    # The nearest folder with a package of its own.
    d=$(dirname "$f")
    while [ "$d" != . ] && [ ! -f "$d/package.blood" ]; do d=$(dirname "$d"); done
    [ "$d" = . ] && continue
    # Blood resolves a directory target to the package itself. A bare module
    # name can select every downstream test after moving packages under libs/.
    case " $packages " in *" $d "*) ;; *) packages="$packages $d" ;; esac
done
echo "packages: $packages"
blood build dropin -o /tmp/smear --release
SMEAR_FFMPEG=/bin/echo /tmp/smear -version
# Without ffmpeg, informational queries are answered natively; with it the handoff stays.
env PATH=/nonexistent /tmp/smear -version | grep -q '^ffmpeg version 6.1-smear'
env PATH=/nonexistent /tmp/smear -bsfs 2>/dev/null | grep -qx aac_adtstoasc
test "$(/tmp/smear --skills)" = smear
/tmp/smear --skill | cmp - .agents/skills/smear/SKILL.md
/tmp/smear --skill smear | cmp - .agents/skills/smear/SKILL.md
test "$(SMEAR_FFMPEG=/bin/echo /tmp/smear -i --skill output.mkv)" = "-i --skill output.mkv"
python3 dropin/tools/cancel.py /tmp/smear
# Also select the pinned pair for direct local invocations of this script.
python3 dropin/tools/ffmpeg_reference.py run sh -eu -c '
    python3 dropin/tools/ffmpeg_reference.py check
    python3 dropin/tools/test_compat_check.py
    python3 probe/tools/check_layout.py /tmp/smear
    for test in input_report sequence packet_audio wav_stdout; do
        python3 "dropin/tools/$test.py" /tmp/smear
    done
'
status=0
for p in $packages; do
    # The tests of mp4 are written for a build with all checks.
    mode=--release; case "$p" in libs/mp4|libs/mp4/tool) mode= ;; esac
    echo "== $p"
    start=$(date +%s)
    # A package without tests is no fault: blood says so with the status 2.
    blood test "$p" $mode > /tmp/test.txt 2>&1 && code=0 || code=$?
    tail -n 1 /tmp/test.txt
    echo "$(($(date +%s) - start)) s"
    if [ "$code" != 0 ] && ! grep -q "picked=0" /tmp/test.txt; then cat /tmp/test.txt; status=1; fi
done
exit $status
