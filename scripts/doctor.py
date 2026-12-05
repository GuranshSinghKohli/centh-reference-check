"""Check live settings. Usage: python scripts/doctor.py [--live | --offline]

Live checks run when MESSAGING_MODE=live, or with --live. --offline skips them.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.doctor import run  # noqa: E402


def main(argv: list[str]) -> int:
    env = {**{k: v for k, v in dotenv_values(ROOT / ".env").items() if v is not None}, **os.environ}
    live = True if "--live" in argv else False if "--offline" in argv else None
    text, code = run(env, live=live)
    print(text)
    print("\nAll checks passed." if code == 0 else "\nSome checks failed.")
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
