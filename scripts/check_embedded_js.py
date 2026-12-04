#!/usr/bin/env python3
"""Syntax-check the inline JavaScript in starebook/web.py with node --check.

pytest cannot catch a JS syntax error: all Python tests can pass while the
browser rejects the whole script. This script is used both locally and in CI.
"""

from __future__ import annotations

import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB_PY = ROOT / "starebook" / "web.py"


def main() -> int:
    src = WEB_PY.read_text(encoding="utf-8")
    blocks = re.findall(r"<script>([\s\S]*?)</script>", src)
    if not blocks:
        print(f"ERROR: no <script> block found in {WEB_PY}", file=sys.stderr)
        return 1
    script = max(blocks, key=len)
    with tempfile.NamedTemporaryFile(
        "w", suffix=".js", delete=False, encoding="utf-8"
    ) as handle:
        handle.write(script)
        temp_path = Path(handle.name)
    try:
        result = subprocess.run(
            ["node", "--check", str(temp_path)],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            print(result.stdout + result.stderr, file=sys.stderr)
            return result.returncode
        print(f"JS OK: {len(script)} chars checked from {WEB_PY.name}")
        return 0
    finally:
        temp_path.unlink(missing_ok=True)


if __name__ == "__main__":
    raise SystemExit(main())
