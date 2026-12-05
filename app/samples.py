"""One reply shape that satisfies whatever the client file requires."""

from __future__ import annotations

from app.client_config import ClientConfig


def sample_reply(config: ClientConfig, candidate_id: str = "CAN-1001") -> str:
    digits = "".join(ch for ch in candidate_id if ch.isdigit()) or "1001"
    base = 7000 + (int(digits) % 200)
    phones = [f"+1 202-555-{base + (offset * 100):04d}" for offset in range(3)]
    emails = [
        f"dana.cole.{digits}@mercygeneral.org",
        f"chris.hale.{digits}@mercygeneral.org",
        f"priya.raman.{digits}@mercygeneral.org",
    ]
    lines = [
        f"Dana Cole | former supervisor | yes | Registered Nurse | Mercy General | 2024-02 to 2025-11 | {phones[0]} | {emails[0]}",
        f"Chris Hale | colleague | no | Registered Nurse | Mercy General | 2024-06 to 2025-09 | {phones[1]} | {emails[1]}",
        f"Priya Raman | charge nurse | yes | Charge Nurse | Mercy General | 2024-01 to 2025-10 | {phones[2]} | {emails[2]}",
    ]
    while len(lines) < config.references_required:
        lines.append(lines[len(lines) % 3])
    return "\n".join(lines[: config.references_required])
