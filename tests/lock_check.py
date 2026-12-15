# SPDX-License-Identifier: AGPL-3.0-or-later
"""
tests/lock_check.py – passt requirements.lock (mit Hashes) zu requirements.txt?

Jede feste Version aus requirements.txt (name==version) muss genau so im Lockfile stehen.
Exit 0 = passt, 1 = Lockfile veraltet/fehlt (neu erzeugen, siehe README „Lockfile“).
Wird von update.py (Auto-Deploy) und der CI genutzt.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_PIN = re.compile(r"^\s*([A-Za-z0-9_.\-]+)\s*==\s*([^\s;#\\]+)")


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()          # PEP 503


def pins(path: Path) -> dict[str, str]:
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        m = _PIN.match(line)
        if m:
            out[_norm(m.group(1))] = m.group(2)
    return out


def mismatches(req: Path = ROOT / "requirements.txt", lock: Path = ROOT / "requirements.lock") -> list[str]:
    if not lock.exists():
        return ["requirements.lock fehlt"]
    sys.path.insert(0, str(ROOT))
    from update import _lock_line_problems, _pins   # dieselbe Prüfung wie der Auto-Deploy (auch Extras)
    want, have = _pins(str(req)), _pins(str(lock))
    out = [f"{n}: requirements.txt {v} ≠ Lockfile {have.get(n, 'fehlt')}"
           for n, v in sorted(want.items()) if have.get(n) != v]
    return out + _lock_line_problems(lock.read_text(encoding="utf-8"))


if __name__ == "__main__":
    bad = mismatches()
    for b in bad:
        print("❌", b)
    print("✅ requirements.lock passt zu requirements.txt" if not bad else
          "Lockfile neu erzeugen: pip-compile --generate-hashes --allow-unsafe --strip-extras "
          "--no-emit-index-url --output-file requirements.lock requirements.txt")
    sys.exit(1 if bad else 0)
