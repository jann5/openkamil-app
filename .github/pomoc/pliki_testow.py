"""Runs test files one by one, each in its own process, so that one hanging file does not hide the rest.

python pliki_testow.py PART PARTS
"""

import subprocess
import sys
import time
from pathlib import Path

part, parts = int(sys.argv[1]), int(sys.argv[2])
files = sorted(p for p in Path("tests").rglob("test_*.py") if "windows" not in p.parts)[part::parts]
bad = []
for f in files:
    t0 = time.monotonic()
    cmd = [sys.executable, "-m", "pytest", "-q", "-rfE", "--tb=short", "--timeout=90", "-p", "no:cacheprovider", str(f)]
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=420)  # noqa: S603
        out, code = (r.stdout + r.stderr).decode("utf-8", "replace"), r.returncode
    except subprocess.TimeoutExpired as e:
        out, code = (e.stdout or b"").decode("utf-8", "replace") + "\nHANGS", 99
    last = [x for x in out.strip().splitlines() if x][-1:] or [""]
    print(f"{'ok ' if code in (0, 5) else 'BAD'} {time.monotonic() - t0:5.0f}s {f.as_posix()}: {last[0]}", flush=True)
    if code not in (0, 5):
        bad.append(f.as_posix())
        print("::group::" + f.as_posix() + "\n" + out[-14000:] + "\n::endgroup::", flush=True)
print("FAILED FILES", len(bad), "of", len(files), *bad, sep="\n  ")
sys.exit(bool(bad))
