"""Fail when the backend Python's packages differ from backend/constraints.txt.

CI installs `-r requirements.txt -c constraints.txt`; this makes verify-all run with the same versions, so a
local pass means the same thing as a CI pass. Packages not listed in constraints.txt (test helpers such as
pytest-xdist) are ignored.
"""
from __future__ import annotations

import pathlib
import re
import sys
from importlib import metadata

CONSTRAINTS = pathlib.Path(__file__).resolve().parent.parent / "backend" / "constraints.txt"


def canon(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def pinned(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        name, sep, version = line.partition("==")
        if not sep:
            raise SystemExit(f"constraints.txt: '{line}' is not an exact pin (name==version)")
        out[canon(name)] = version.strip()
    return out


def mismatches(pins: dict[str, str], installed: dict[str, str]) -> list[str]:
    problems = []
    for name, want in sorted(pins.items()):
        have = installed.get(name)
        if have is None:
            problems.append(f"{name}: not installed (constraints.txt pins {want})")
        elif have != want:
            problems.append(f"{name}: installed {have}, constraints.txt pins {want}")
    return problems


def main() -> int:
    installed = {canon(d.metadata["Name"]): d.version for d in metadata.distributions()}
    problems = mismatches(pinned(CONSTRAINTS.read_text()), installed)
    if problems:
        print("Backend packages differ from backend/constraints.txt:")
        print("\n".join(f"  {p}" for p in problems))
        print("Fix: pip install -r backend/requirements.txt -c backend/constraints.txt")
        return 1
    print(f"Backend packages match backend/constraints.txt ({len(installed)} installed).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
