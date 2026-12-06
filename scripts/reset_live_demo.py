"""Before a live demo: empty the mock ATS inbox so only the demo's own updates show."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MOCK_ATS = "http://127.0.0.1:8001"


def main() -> int:
    base = (os.getenv("MOCK_ATS_URL") or DEFAULT_MOCK_ATS).rstrip("/")
    try:
        response = httpx.post(f"{base}/ats/clear", timeout=5)
        response.raise_for_status()
    except httpx.HTTPError as exc:
        print(f"Could not clear the mock ATS at {base}: {exc}. Is it running (uvicorn mock_ats.server:app --port 8001)?")
        return 1
    print(f"Mock ATS at {base}: cleared {response.json().get('cleared', 0)} updates.")
    return 0


if __name__ == "__main__":
    load_dotenv(ROOT / ".env")
    sys.exit(main())
