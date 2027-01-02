"""Writes ../streams/streams.blood: small made-up streams and what libvorbis makes of them: test_streams.py REFERENCE
The streams come from make_streams.py; the smallest one of each kind with enough sound is taken."""
import os, subprocess, sys, tempfile
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from against import ORDER

out = open(HERE + "/../streams/streams.blood", "w")
out.write('''/// Made-up streams and some of the samples that libvorbis 1.3.7 gives for them. Written by bench/test_streams.py.
namespace vorbis.streams

/// A stream, its channels and samples, and samples at some places: place, channel in the order of a WAV file, value.
pub struct Known { pub bytes: Vec<u8>, pub channels: u64, pub samples: u64, pub values: Vec<(u64, u64, f32)> }

''')
names = []
with tempfile.TemporaryDirectory() as t:
    for kind, least in dict(floor0=2, floor1=2, trim=2, chain=2, any=3, paged=1).items():
        subprocess.run([sys.executable, HERE + "/make_streams.py", t, "5000", "60", kind], check=True)
        best = None
        for f in sorted(os.listdir(t)):
            p = f"{t}/{f}"
            if not f.startswith(kind + "-") or (best and os.path.getsize(p) >= best[0]):
                continue
            r = subprocess.run([sys.argv[1], p, t + "/r.f32"], capture_output=True, text=True)
            ch = int(r.stdout.split()[3])
            x = np.fromfile(t + "/r.f32", "<f4").reshape(-1, ch)[:, ORDER[ch]]
            loud = np.abs(x).max() if len(x) else 0
            if kind == "paged" and open(p, "rb").read().count(b"OggS") < 14:
                continue
            if ch < least or len(x) < 300 or not 0.02 < loud < 5 or (np.abs(x) > 0.01).mean() < 0.05:
                continue
            best = (os.path.getsize(p), open(p, "rb").read(), ch, x, f)
        size, b, ch, x, f = best
        # The loudest sample of each of ten parts.
        at = []
        for part in np.array_split(np.arange(len(x)), 10):
            i, c = np.unravel_index(np.abs(x[part]).argmax(), (len(part), ch))
            at.append((int(part[i]), int(c), float(x[part[i], c])))
        n = kind.upper()
        out.write(f"/// {f}\nconst {n}: [u8; {size}] = b\"" + "".join(f"\\x{v:02X}" for v in b) + '"\n')
        out.write(f"const {n}_VALUES: [(u64, u64, f32); 10] = [" + ", ".join(f"({i}, {c}, {v:.7f})" for i, c, v in at) + "]\n\n")
        names.append((n, ch, len(x)))
        print(f, size, ch, len(x))
out.write("pub fn known(i: u64) -> Known {\n    match i {\n")
for i, (n, ch, k) in enumerate(names):
    out.write(f"        {i if i + 1 < len(names) else '_'} => Known {{ bytes: {n}[0..].to_vec(), channels: {ch}, samples: {k}, values: {n}_VALUES[0..].to_vec() }}\n")
out.write(f"    }}\n}}\n\npub const KNOWN: u64 = {len(names)}\n")
