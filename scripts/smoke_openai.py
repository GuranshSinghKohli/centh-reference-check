"""Send one messy candidate reply to OpenAI and print the validated references.

Usage: python scripts/smoke_openai.py ["your own reply text"]
Needs OPENAI_API_KEY. Writes nothing to the database.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / ".env")

from app.llm import LLMError, extract_references_llm  # noqa: E402
from app.normalize import normalize_email, normalize_phone  # noqa: E402
from app.workflow import _grounded  # noqa: E402

MESSY = (
    "hi!! ok so refs: 1) dana cole, she was my charge nurse (supervisor) at Mercy General "
    "from feb 2024 til nov 2025, cell is (202) 555-7311 / dana.cole@mercygeneral.org\n"
    "2) chris hale - coworker on 4 West, same hospital, 2024-06 to 2025-09, 202.555.7411\n"
    "3) my old manager pat at st. luke's, no number sorry"
)


def main(argv: list[str]) -> int:
    if not os.getenv("OPENAI_API_KEY"):
        print("OPENAI_API_KEY is not set. Add it to .env first.")
        return 1
    body = argv[0] if argv else MESSY
    print(f"Model: {os.getenv('OPENAI_MODEL') or 'gpt-4o-mini'}\nReply:\n{body}\n")
    try:
        extracted = extract_references_llm(body)
    except LLMError as exc:
        print(f"FAIL: {exc}\nThe engine would log llm_fallback and ask the candidate again.")
        return 1
    print(f"OK: the model returned {len(extracted.references)} references. After validation:\n")
    for index, raw in enumerate(extracted.references, start=1):
        item = _grounded(raw, body)
        phone = normalize_phone(item.phone)
        verdict = "usable" if phone else "rejected (no phone in the reply)"
        print(f"{index}. {item.name} | {item.relationship or '-'} | supervisor={item.is_supervisor}")
        print(f"   org={item.organization or '-'} title={item.claimed_title or '-'} dates={item.claimed_from or '-'} to {item.claimed_to or '-'}")
        print(f"   phone={phone or '-'} email={normalize_email(item.email) or '-'} -> {verdict}")
        if raw.phone and not item.phone:
            print(f"   note: model said phone {raw.phone!r}, which is not in the reply, so it was dropped")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
