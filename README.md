# Centh Reference Check Engine (prototype)

Automates a reference check from a selected candidate to an ATS update:

1. **Collect references** from the candidate (free-text reply → structured references, follow-ups for missing info) ✅
2. **Reach out to references and schedule a call** (outreach with call slots ✅; reply handling + booking: next)
3. **AI phone interview** at the agreed time (next)
4. **Report + confidence level** (next)
5. **Update a mock ATS/VMS** ✅ (outbox + per-system payload mappers)

## Run it

```bash
pip install -r requirements.txt
cp .env.example .env          # set TEST_PHONE / TEST_EMAIL to contacts you control

python -m pytest -q           # 15 tests
python -m scripts.demo_step1  # scripted walkthrough, no servers needed

# or run the real services
uvicorn mock_ats.server:app --port 8001   # open http://localhost:8001 to watch ATS updates
uvicorn app.main:app --port 8000          # API docs at http://localhost:8000/docs
curl -X POST localhost:8000/import
```

## Design decisions

| Decision | Why |
|---|---|
| **Key on `candidate_id`, never name** | The export has two different "Alex Morgan"s (CAN-1007/1008). |
| **Import flags data problems** instead of rejecting rows | Missing time zone (CAN-1006), email (CAN-1009) or phone (CAN-1010) changes *how* we run the check, not whether. |
| **Eligibility gate on hiring stage** (per client) | Interviewing / Applied / Withdrawn candidates must never be contacted. |
| **Candidate stage webhook cancels active checks** | A candidate can withdraw mid-check; we stop contacting their references and tell the ATS. |
| **Channel fallback by client preference** | No email → SMS; no phone → email. |
| **Ask for the time zone if missing**, learn it from the reply | Calls must land at a reasonable local hour. |
| **LLM parses, code validates** | The LLM turns messy text into fields; deterministic rules decide if a reference is acceptable. Rule-based fallback when no API key. |
| **Targeted follow-ups, then human review** | We ask only for what's missing; after N tries the check goes to `needs_review` rather than nagging forever. |
| **Fraud signals** | A reference with the candidate's own phone/email, or duplicate contacts, is rejected and flagged. |
| **Test-contact override** | All outbound messages go to `TEST_PHONE`/`TEST_EMAIL`; the intended address is stored for the demo. |
| **AI + recording disclosure** in outreach | Consent rules differ by state; disclosing up front is the safe default (configurable). |
| **ATS outbox** | Updates are stored before sending, so an ATS outage loses nothing (`POST /ats/retry`). |

## Onboarding a new client

Add one YAML file to `clients/`; no code changes. Configurable per client:
eligible stages, number of references, supervisor requirement, recency window, channel preferences,
retry limits, call window, AI disclosure, interview questions (with follow-up hints), ATS type,
endpoint, and which events it receives.

Example: `metro_health_vms.yaml` requires 3 references, at least one supervisor, worked together
in the last 2 years, email-only for references, asks a patient-safety question, and sends
VMS-format payloads only for final results.

## Layout

```
app/
  importer.py       Excel import + data-quality flags
  client_config.py  per-client config model
  states.py         check lifecycle / allowed transitions
  workflow.py       the workflow (start, collect, contact, cancel)
  parsing.py        reply → references (LLM or rules)
  channels/         SMS (Twilio) / email (Resend) / simulated, with test-contact override
  ats.py            outbox + payload mappers
  main.py           FastAPI endpoints
clients/            one YAML per client
mock_ats/           fake ATS/VMS with a live page
tests/              pytest suite
```
