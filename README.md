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

`MESSAGING_MODE=simulated` stores SMS and interviews locally. Live mode sends SMS through Twilio and places the call through Vapi, still to `TEST_PHONE`. Set `OPENAI_API_KEY` and `OPENAI_MODEL` for live extraction. Scoring stays in code either way.

## What the demo shows

- Sunrise Staffing, Elena Park (`CAN-1001`): two references, both corroborated, recommendation Clear, Bullhorn payload.
- Sunrise Staffing, Priya Shah (`CAN-1003`): dates and title do not match, recommendation Review.
- Metro Health VMS, Elena Park: three references, one supervisor, last two years, patient-safety question, VMS payload.
- Noah Patel (`CAN-1010`): selected, but no phone, so the candidate is contacted by (simulated) email. His references still need phones.

On a check page, "Use a valid sample" replies for the candidate, "They are free now" schedules inside the call window, and "Run interview" records a simulated call. Outside the window, "now" waits until the next weekday opening.

## Assumptions

- Eligible stage is whatever the client file lists. Both shipped clients use Selected, so Interviewing, Applied, and Withdrawn never open a check.
- A missing timezone is stored as a flag and calls use `America/New_York`.
- A selected candidate with no phone number cannot be texted, so the check goes to needs review.
- A missing email is fine when SMS is the candidate channel.
- Every outbound SMS and call uses `TEST_PHONE`. The message keeps the intended number, and the body includes a check code so replies from the shared test phone still route.
- Recency uses the claimed end date. Metro's two-year rule is measured from the check date.
- Personal email domains never count as an organization match.
- The voice prompt is not given the claimed title, dates, unit, or organization. Code compares what the reference recalls.
- Protected information is dropped from the report. The audit row stores the category and timestamp only.
