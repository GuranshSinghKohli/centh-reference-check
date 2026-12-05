"""Replace tests/fixtures/vapi_end_of_call.json with a sanitized captured payload.

Usage:
  python scripts/make_vapi_fixture.py --name "Real Reference=Dana Cole" --name "Real Candidate=Elena Park" [payload.json]
Without a path, the newest data/vapi_payloads/*end-of-call-report.json is used.
Pass --name for every real person or organization said on the call, then read the result before committing.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.voice.sanitize import personal_data_left, sanitize_payload  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "vapi_end_of_call.json"
FIXTURE_CALL_ID = "0e7b3c52-9d1a-4f0e-8a54-2f6c1d9b7a10"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("payload", nargs="?", type=Path)
    parser.add_argument("--name", action="append", default=[], metavar="REAL=FAKE")
    args = parser.parse_args()

    source = args.payload
    if source is None:
        captured = sorted((ROOT / "data" / "vapi_payloads").glob("*end-of-call-report.json"))
        if not captured:
            print("No captured end-of-call report in data/vapi_payloads/. Set VAPI_CAPTURE_PAYLOADS=1 and place a call first.")
            return 1
        source = captured[-1]
    names = dict(item.split("=", 1) for item in args.name if "=" in item)
    if not names:
        print("Warning: no --name given, so real names said on the call will stay in the fixture.")

    clean = sanitize_payload(json.loads(source.read_text()), names, call_id=FIXTURE_CALL_ID)
    leftovers = personal_data_left(clean)
    if leftovers:
        print("Not written; personal data is still present: " + ", ".join(sorted(set(leftovers))))
        return 1
    FIXTURE.write_text(json.dumps(clean, indent=2) + "\n")
    print(f"Wrote {FIXTURE.relative_to(ROOT)} from {source.name}. Read it for names before committing, then run pytest -q.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
