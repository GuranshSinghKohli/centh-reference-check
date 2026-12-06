# Centh reference check engine

A check starts when a candidate is in an eligible stage. The engine texts them for references, texts those references to set a time, runs an interview, scores the call, and posts a result to a mock ATS. A second client is a new file in `clients/`. The workflow does not branch on the client name.

## Run

```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python scripts/demo.py
uvicorn mock_ats.server:app --port 8001
uvicorn app.main:app --port 8000
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000) for the desk and [http://127.0.0.1:8001](http://127.0.0.1:8001) for the ATS inbox.

### Dashboard (Next.js)

The dashboard in `frontend/` reads the same backend through its JSON API (`/api/...`). The Jinja desk above keeps working as a fallback.

```bash
# terminal 1: backend (from the repo root)
uvicorn app.main:app --port 8000

# terminal 2: dashboard
cd frontend
npm install
cp .env.example .env.local   # NEXT_PUBLIC_API_BASE, default http://127.0.0.1:8000
npm run dev                  # http://localhost:3000
```

The backend allows the dashboard origin through `FRONTEND_ORIGIN` (default `http://localhost:3000`; comma-separate several). The top bar shows whether the backend is in simulated or live mode.

Tests:

```bash
pytest -q                     # backend, repo root
cd frontend
npm test                      # Vitest + Testing Library; fetch is mocked
npm run typecheck && npm run lint
npx playwright install chromium   # once
npm run e2e                   # Playwright smoke
```

`npm run e2e` rebuilds the demo database with `scripts/demo.py`, then starts a simulated backend on port 8010, the dashboard on 3010, and a mock ATS on 8011 with its own inbox (`data/ats_updates.e2e.json`), so a running desk on 8000/8001 is never touched. Nothing reaches Twilio, Vapi, or OpenAI.

`scripts/demo.py` always posts ATS updates to `http://127.0.0.1:8011` (override with `DEMO_MOCK_ATS_URL`), never to the live inbox on 8001. Outside the demo, `MOCK_ATS_URL` replaces the host of each client's ATS endpoint when set.

`MESSAGING_MODE=simulated` stores SMS and interviews locally. Live mode sends SMS through Twilio and places the call through Vapi, still to `TEST_PHONE`. Set `OPENAI_API_KEY` and `OPENAI_MODEL` for live extraction. Scoring stays in code either way.

## Live mode

Set `MESSAGING_MODE=live` and fill the Twilio, Vapi, OpenAI, and `PUBLIC_BASE_URL` (ngrok) values in `.env`. Every SMS and call still goes to `TEST_PHONE`.

- `python scripts/doctor.py --live` checks each setting without printing secrets and makes one read-only call per service.
- `python scripts/smoke_openai.py`, `scripts/smoke_twilio.py`, and `scripts/smoke_vapi.py` test one service each.
- `python scripts/live_check.py sunrise_staffing CAN-1001` starts a single check. In live mode the desk's Import button loads candidates but starts no checks, because every message would land on the one test phone.
- Live calls are placed one at a time. "Place live call now" on a check page calls a scheduled reference outside the call window.
- `python scripts/reset_live_demo.py` empties the mock ATS inbox (`POST /ats/clear` on `MOCK_ATS_URL`) before a demo. The inbox page has a "Clear inbox" button too.

## What the demo shows

- Sunrise Staffing, Elena Park (`CAN-1001`): two references, both corroborated, recommendation Clear, Bullhorn payload.
- Sunrise Staffing, Priya Shah (`CAN-1003`): dates and title do not match, recommendation Review.
- Metro Health VMS, Elena Park: three references, one supervisor, last two years, patient-safety question, VMS payload.
- Noah Patel (`CAN-1010`): selected, but no phone, so the candidate is contacted by (simulated) email. His references still need phones.

On a check page, "Use a valid sample" replies for the candidate, "They are free now" schedules inside the call window, and "Run interview" records a simulated call. Outside the window, "now" waits until the next weekday opening.

## Assumptions

- Eligible stage is whatever the client file lists. Both shipped clients use Selected, so Interviewing, Applied, and Withdrawn never open a check.
- A missing timezone is guessed from the phone's area code and the first message asks the candidate to confirm it. If it cannot be guessed, the check is flagged and calls use `America/New_York`.
- A selected candidate with no phone number is contacted by (simulated) email. References always need a phone.
- A missing email is fine when SMS is the candidate channel.
- Every outbound SMS and call uses `TEST_PHONE`. The message keeps the intended number, and the body includes a check code so replies from the shared test phone still route.
- Recency uses the claimed end date. Metro's two-year rule is measured from the check date.
- Personal email domains never count as an organization match.
- The voice prompt is not given the claimed title, dates, unit, or organization. Code compares what the reference recalls.
- Protected information is dropped from the report. The audit row stores the category and timestamp only.
