"""Run the scenario matrix and print expected vs actual for each check.

  python scripts/autopilot.py --list
  python scripts/autopilot.py --scenario one_negative
  python scripts/autopilot.py --all            # simulated: own database, no SMS, calls, or model calls
  python scripts/autopilot.py --all --live     # real Vapi calls answered by the Vapi persona; asks first
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / ".env")

if "--live" not in sys.argv[1:]:
    # Simulated runs never send, never call a model, never write the live database or the live mock ATS inbox.
    DATABASE = Path(os.getenv("AUTOPILOT_DATABASE") or ROOT / "data" / "autopilot.db")
    if DATABASE.exists() and not {"--list", "-h", "--help"} & set(sys.argv[1:]):
        DATABASE.unlink()
    os.environ["DATABASE_URL"] = f"sqlite:///{DATABASE}"
    os.environ["MESSAGING_MODE"] = "simulated"
    os.environ["OPENAI_API_KEY"] = ""
    os.environ["MOCK_ATS_URL"] = os.getenv("AUTOPILOT_MOCK_ATS_URL") or "http://127.0.0.1:8011"
    os.environ["REFCHECK_NOW"] = "2026-12-04T15:00:00+00:00"
    os.environ.setdefault("TEST_PHONE", "+15555550199")

from app.autopilot import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
