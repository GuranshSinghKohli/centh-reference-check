# Centh reference check engine: project context

Summary of `docs/Centh_Reference_Check_PRD.pdf` (v1.0). The assignment, `docs/Centh_AI_Reference_Check_Take-Home.pdf`, is the source of truth; where the PRD disagrees with it, the assignment wins.

## What it does

A healthcare staffing agency must check a clinician's references before they start. The engine runs the whole loop for a candidate in an eligible hiring stage:

1. Texts the candidate for references and parses the free-text reply.
2. Texts each reference with call slots inside the client's call window, in the reference's time zone.
3. Places an outbound AI voice interview (Vapi) at the agreed time.
4. Scores the call, writes an evidence-linked report, and rolls it up to Clear or Review.
5. Sends status updates to a mock ATS or VMS.

Each client's rules live in one YAML file, so onboarding an agency needs no code.

## Stack

| Layer | Choice |
|---|---|
| Backend | Python 3.11, FastAPI, Uvicorn |
| Data | SQLite + SQLModel; Pydantic validates configs, API payloads and every LLM output |
| Client config | `clients/*.yaml`, validated on load |
| Workflow | State machine (`app/states.py`) + Event log |
| Scheduling | APScheduler in-process (`run_due`) |
| SMS | Twilio, outbound + inbound webhook |
| Voice | Vapi outbound calls + end-of-call webhook |
| LLM | OpenAI structured outputs: parse replies, scheduling text, interview extraction, narrative |
| Dashboard | Next.js (App Router) + TypeScript, Tailwind, shadcn/ui, lucide-react, Recharts, Framer Motion, TanStack Query polling (`frontend/`) |
| Fallback dashboard | Jinja2 desk served by FastAPI (`app/templates/`) |
| Mock ATS | Separate FastAPI app on :8001 (`mock_ats/server.py`) |
| Dev webhooks | ngrok (`PUBLIC_BASE_URL`) |
| Tests | pytest (backend); Vitest + Testing Library and a Playwright smoke test (frontend) |

Key principle: the LLM extracts and drafts; deterministic code validates and decides.

## Workflow and states

| State | Meaning | Exits to |
|---|---|---|
| `awaiting_references` | Candidate asked for references | contacting_references, needs_review, failed, cancelled |
| `contacting_references` | References texted with slots | scheduled, awaiting_references, needs_review, failed, cancelled |
| `scheduled` | Calls booked | interviewing, contacting_references, needs_review, failed, cancelled |
| `interviewing` | Calls in progress or retrying | reporting, scheduled, needs_review, failed, cancelled |
| `reporting` | Scoring and report | completed, needs_review, failed |
| `completed` | Report delivered, ATS updated (terminal) | — |
| `needs_review` | A person should look; reasons listed | back into the flow, failed, cancelled |
| `failed` / `cancelled` | Stopped (terminal) | — |

Stage rules:

- **Intake:** only `eligible_stages` start a check. One active check per client and candidate. IDs are `CHK-xxxxxxxx`.
- **Collect:**
  - SMS, or email when the candidate has no phone.
  - Code validates count, fields, the supervisor rule, recency and fraud signals.
  - Follow-ups ask only for what is missing. After the maximum attempts the check goes to needs_review.
  - Asks for the time zone when it is unknown.
- **Contact:**
  - Three slots, plus the AI and recording disclosure.
  - Accepts "2", free text ("Tuesday after 3"), "now" (a call within about a minute) or STOP.
  - Nudges on silence.
- **Interview:**
  - Order: disclosure and consent, then spell the reference's name, then spell the organization, then blind recall, then client questions.
  - Opening asks for the reference by name and names the client and candidate; a wrong person ends the call (`wrong_person`, flagged).
  - Retries on no-answer and voicemail. A call that stops after the reference spoke is `interrupted`: the transcript is kept, the attempt is not counted, and the call-back asks only unanswered questions.
  - Operator "Call again" gives an unreachable or interrupted reference one more call without changing retry limits.
- **Report:** redact protected information, keep findings with quotes, two-axis scores, a narrative of at most five factual sentences that uses the candidate's full name; every claim restates a quoted finding.
- **ATS:** events in `ats.send_on` go through an outbox, with retries and a payload mapper per ATS type.

## Data model

| Entity | Main fields |
|---|---|
| Candidate | candidate_id (PK), names, email, phone, role, hiring_stage, time_zone, time_zone_source, import_issues |
| Check | check_id, candidate_id, client_id, state, state_reason, flags, attempts, source_confidence, candidate_signal, overall_recommendation, report, timestamps |
| Reference | ref_id, check_id, name, phone, email, relationship, is_supervisor, reference_title (the reference's own title), organization, unit, claimed_title / claimed_from / claimed_to (what the candidate said about their own job), time_zone, status |
| Message | check_id, party, direction, channel, address_sent_to, intended_address, body |
| CallAttempt | ref_id, vapi_call_id, status, ended_reason, transcript [{t_seconds, speaker, text}], structured_answers (incl. spelled identity), recalled title and dates |
| ReferenceAssessment | source_score, source_level, source_reasons, candidate_signal, signal_reasons, findings [{claim, quote, t_seconds, sentiment}], redactions [{category, t_seconds}] |
| Event | check_id, type, payload, created_at |
| AtsOutbox | check_id, client_id, event, payload, delivered, attempts, last_error |

## Client configuration

Each client is one YAML file in `clients/`, validated by `ClientConfig`. Workflow code never branches on a client's name; a test enforces this.

The config sets:
- `eligible_stages`;
- `references_required`, `require_supervisor`, `max_years_since_worked_together`;
- `candidate_channels`, `reference_channels`;
- `max_collect_attempts`, `max_contact_attempts`, `max_call_attempts`, `retry_delay_minutes`;
- `call_window` (start_hour, end_hour, weekdays_only);
- `disclose_ai_and_recording`;
- `questions` (id, text, follow_up_hint, required);
- `ats` (type, endpoint, send_on);
- `confidence` thresholds.

| | sunrise_staffing | metro_health_vms |
|---|---|---|
| References | 2 | 3, at least one supervisor |
| Recency | 5 years | 2 years |
| Special question | Reliability / shift coverage | Patient-safety incidents |
| ATS | Bullhorn-style, every event | VMS CLEARED/REVIEW, final results only |

## Standout features

- **Two-axis confidence:**
  - The source score per reference starts from these points: +20 relationship confirmed, +20 dates overlap (±1 year), +15 title matches, +15 supervisor confirmed, +15 work email matches the organization, +15 at least two concrete examples.
  - Penalties: −40 the contact equals the candidate, −30 reference ring, −20 can't recall.
  - The score is also shown as a percentage of achievable points. The title rule is N/A when the candidate claimed no title.
  - Bands: High ≥ 70, Medium 40–69, Low < 40.
  - Candidate signal is positive, mixed or concerning. The result is Review if any source is Low or any signal is concerning.
- **Blind corroboration:** the interviewer never hears the claimed title, dates or organization. It asks open recall questions, and code compares the answers with the claims.
- **Evidence-linked report:** every finding carries a transcript quote and timestamp. Findings whose quote is not in the transcript are dropped.
- **Protected-information guardrail:** the agent never asks about protected topics. Volunteered content is redacted; only the category and timestamp are logged.
- **Name spelling:** the reference spells their name and organization letter by letter. A name the reference did not confirm is stored and shown as unconfirmed.
- **Reference ring:** a phone or email used by references for two or more candidates, or matching a candidate's own contact, is flagged and linked.
- **"Call me now", candidate status texts, time-in-stage metrics.**
- **Display name:** transcripts and reports show "Centh" where the agent said `SPOKEN_COMPANY_NAME` or a transcriber variant; the raw transcript is kept for audit.

## Data quirks in `data/candidate-export.xlsx`

| Record | Issue | Handling |
|---|---|---|
| CAN-1006 | Missing time zone | Inferred from the area code, confirmed in the first message, flagged if unknown |
| CAN-1007 / 1008 | Same name, different people | Keyed on candidate_id; `duplicate_name` flag |
| CAN-1009 | No email | SMS is the candidate channel |
| CAN-1010 | No phone | Candidate contacted by (simulated) email; references still need phones |
| Interviewing / Applied / Withdrawn | Not eligible | Imported and flagged; no check can start |
| Withdrawn mid-check | Stage change | Active check cancelled; ATS notified |
| All rows | No reference data; fake 555 numbers | References collected from the candidate; outbound redirected to `TEST_PHONE` |

## Layout

```
app/            FastAPI backend: main, api (JSON /api), web (Jinja desk + webhooks), workflow, states,
                models, scoring, report, guardrail, scheduling, ats, llm, display, voice/, channels/
clients/        one YAML per client
frontend/       Next.js + shadcn/ui dashboard (features/, components/, lib/api.ts, tests/, e2e/)
mock_ats/       mock ATS/VMS on :8001
scripts/        demo.py, doctor.py, live_check.py, smoke_*.py
tests/          pytest suite
docs/           assignment PDF and PRD PDF
```

## Conventions

- Never key on a candidate's name; always use candidate_id.
- Every state change goes through `states.transition()`, which validates it and writes an Event.
- Business rules come only from client config.
- All outbound SMS and calls go to `TEST_PHONE`; the intended address is stored.
- `MESSAGING_MODE=simulated|live`.
- **Real secrets go only in `.env`, which is gitignored. `.env.example` lists every setting with empty secret values.** Never print secrets.
- Small, frequent commits. The Jinja desk stays as a fallback beside the Next.js dashboard.

## Testing rules

- Work in small steps. Each change gets a test; run the tests after each step and commit only on a passing exit code.
- Every bug fix gets a test that fails before the fix and passes after. Never delete tests to make them pass.
- Tests never call Twilio, Vapi or OpenAI. Mock external services and use the frozen clock (`REFCHECK_NOW`).
- Backend: `pytest -q -rf`. Frontend: `npm test && npm run typecheck && npm run lint`; `npm run e2e` for the Playwright smoke test on demo data.
- End each phase with the tests added, the full test output, and manual check steps.
