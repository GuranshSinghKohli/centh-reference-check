# Centh reference check engine

Healthcare staffing agencies must check a clinician's references before the clinician starts. This engine runs that loop end to end for any candidate in an eligible hiring stage:

1. It texts the candidate for references and parses the free-text reply.
2. It texts each reference to set a time, inside the client's call window and in the reference's own time zone.
3. An AI voice agent (Vapi) calls the reference, has them say their name and organization (spelling only when it doesn't match), asks blind recall questions and the client's own questions.
4. Code scores the call on two separate axes, writes a report where every finding is backed by a transcript quote, and rolls it up to **Clear** or **Review**.
5. It posts status updates to the client's ATS or VMS (a mock one here) through an outbox.

Each client's rules live in one YAML file in `clients/`. The workflow never branches on a client's name, and a test enforces that.

## Architecture

```mermaid
flowchart LR
    subgraph People
        C[Candidate phone]
        R[Reference phone]
    end
    subgraph Providers
        TW[Twilio SMS]
        VA[Vapi voice agent]
        OA[OpenAI structured outputs]
    end
    subgraph Backend["FastAPI backend (app/)"]
        WH[Webhooks: /webhooks/twilio, /webhooks/vapi]
        WF[Workflow + state machine<br/>states.py, workflow.py]
        SC[Scheduler: run_due<br/>retries, nudges, calls]
        SCORE[Scoring + report<br/>scoring.py, report.py, guardrail.py]
        OB[ATS outbox]
        DB[(SQLite)]
        API[JSON API /api]
        DESK[Jinja desk, fallback]
    end
    YAML[clients/*.yaml] --> WF
    C <--> TW
    R <--> TW
    R <--> VA
    TW <--> WH
    VA --> WH
    WF --> TW
    WF --> VA
    WH --> WF
    SC --> WF
    WF --> OA
    OA --> WF
    WF --> SCORE --> DB
    WF --> DB
    WF --> OB --> ATS[Mock ATS / VMS :8001]
    DB --> API --> NEXT[Next.js dashboard :3000]
    DB --> DESK
```

The model only extracts and drafts. Deterministic code validates every model output, compares answers with claims, scores, and decides.

## What we store and why

One SQLite database (`app/models.py`):

| Table | Holds | Used for |
|---|---|---|
| `candidates` | Workbook row keyed by `candidate_id`: name, phone, email, role, stage, time zone and its source, import issues | Eligibility, duplicate-name handling, quirk flags on the Candidates page |
| `checks` | One check per candidate and client: state and reason, flags, the three outcomes, the assembled report | The state machine, the dashboard, metrics on the Overview |
| `references` | What the candidate gave (name, phone, email, organization, claimed title and dates), status, booked time, attempt counts, window override | Scheduling and retries, blind comparison with the claim, ring detection (the same phone or email across candidates) |
| `call_attempts` | Every call: Vapi call id, outcome, the scrubbed transcript, the structured answers, identity and recalled facts | Interrupted-call resume, the evidence behind each finding, re-score |
| `reference_assessments` | Each score: points and reasons, signal and reasons, quoted findings, redactions (category and timestamp only) | The score breakdown and report; a re-score adds a row, so earlier scores stay |
| `events` | Append-only log of every state change, message, call, redaction, override and re-score | Audit trail, the check timeline, metrics |
| `ats_outbox` | Every ATS payload with delivered flag, attempts and last error | Retried delivery; a re-score adds an `"update": true` payload |
| `messages` | Every SMS and email in and out, with the address it went to and the one intended | Conversation view, routing replies, the test-phone redirect audit |

What we deliberately don't store:
- **No audio.** Only transcripts.
- **No protected information.** Volunteered health, family, religion and similar details are redacted from the transcript and report; only the category and timestamp are kept.
- **Raw Vapi payloads stay local.** End-of-call payloads go to `data/vapi_payloads/` (git-ignored) for audit and re-score, because the stored transcript is already redacted. Production would keep them in restricted storage under a retention policy.

## Quick start

### Simulated (no accounts needed)

```bash
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env                       # MESSAGING_MODE=simulated by default

uvicorn mock_ats.server:app --port 8011    # terminal A: the demo's own mock ATS
python scripts/demo.py                     # seeds data/refcheck.db with named scenarios
uvicorn app.main:app --port 8000           # terminal B: backend + Jinja desk

cd frontend && npm install && cp .env.example .env.local
npm run dev                                # terminal C: dashboard on http://localhost:3000
```

In simulated mode nothing leaves the machine. SMS are stored, and "Run interview" on a reference records a scripted call. `scripts/demo.py` always uses its own database and posts only to the mock ATS on port 8011, never to the live inbox on 8001.

### Live (Twilio + Vapi + OpenAI)

Fill these in `.env` (names only here; real values never leave `.env`):

- `MESSAGING_MODE=live`, `TEST_PHONE` (every SMS and call goes here), `DATABASE_URL`
- `OPENAI_API_KEY`, `OPENAI_MODEL`
- `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_FROM_NUMBER`
- `VAPI_API_KEY`, `VAPI_PHONE_NUMBER_ID`, `VAPI_WEBHOOK_SECRET`
- `PUBLIC_BASE_URL` (your ngrok URL), `MOCK_ATS_URL`

```bash
ngrok http 8000                            # copy the https URL into PUBLIC_BASE_URL
uvicorn mock_ats.server:app --port 8001
uvicorn app.main:app --port 8000
python scripts/doctor.py --live            # every setting, without printing secrets
python scripts/reset_live_demo.py --yes    # backup, fresh DB, clear inbox, doctor: READY / NOT READY
```

Then start a check from the dashboard's Candidates page, or run `python scripts/live_check.py sunrise_staffing CAN-1004`. `DEMO.md` has the full demo script.

## Non-obvious decisions

Each entry gives the problem, what I did, and why.

**Two-axis confidence.**
- Problem: "how much can we trust this reference" and "what did they say about the candidate" are different questions, and one score blurs them.
- What I did: a per-reference source score (relationship +20, dates overlap +20, title matches +15, supervisor confirmed +15, work email matches the organization +15, two concrete examples +15; penalties −40 contact equals candidate, −40 identity mismatch, −30 reference ring, −20 can't recall), banded High, Medium or Low; an identity mismatch caps that reference at Low. Supervisor credit needs transcript evidence (supervision words, or a yes to the agent's supervision question); the model's reading alone is not enough, and a miss shows "Not credited: supervision not confirmed in the transcript". Separately, a candidate signal: positive, mixed or concerning. The result is Review if any source is Low or any signal is concerning, and client rules can add more (a mixed signal, recalled dates that don't overlap the claim).
- Why: a glowing review from an unverifiable source should not read as Clear.

**Blind corroboration.**
- Problem: if the agent reads the claim ("you were her charge nurse from 2024?"), the reference just agrees.
- What I did: the voice prompt never contains the claimed title, dates or organization. The agent asks open recall questions, and code compares the answers with the claims.
- Why: agreement with a leading question proves nothing; matching recall does.

**Evidence-linked findings.**
- Problem: model summaries can invent things.
- What I did: every finding carries a transcript quote and timestamp, and findings whose quote is not in the transcript are dropped. The narrative may only state the recommendation and scores or restate a listed finding, and code checks each sentence.
- Why: a reviewer can click any claim and hear the words behind it.

**Protected-information guardrail.**
- Problem: references volunteer health, pregnancy, family or other protected details that must not influence hiring.
- What I did: the agent is told never to ask about protected topics. Volunteered content is redacted from the transcript and report, and only the category and timestamp are logged.
- Why: the report stays usable without carrying information nobody should act on.

**Say first, spell only on a mismatch, plus transcriber hints.**
- Problem: speech-to-text mangles proper nouns ("Centh" became "Synth", names came out as near-misses), and letter-by-letter spelling over the phone mangles them too (on CHK-DF033AE4 "Chris" came out as "b h r I s").
- What I did: the reference says their full name and organization. Code matches what they said to the candidate's listing word by word, by Double Metaphone code or a small edit distance, so "Kris Hail" and "Dana Kolts" confirm. Only when the name sounds different does the agent ask them to spell it and read it back. The letters are then compared after folding letters a phone line confuses (B/C/D/E/G/P/T/V/Z, M/N, F/S, I/Y, A/J/K). The organization is never in the agent's prompt, so the agent asks for its spelling only when the name was unclear or the person's own name needed spelling. Known names go to Deepgram as keyterm boosts. Transcripts show "Centh" wherever the transcriber wrote a variant, and the raw text is kept for audit.
- Why: a spoken name is easier to say than to spell and still checkable, and a spelling is only worth the friction when the spoken name didn't match.

**Identity mismatch.**
- Problem: whoever answers the reference's number might not be the person the candidate listed.
- What I did: the spoken and spelled name and organization are matched against the candidate's listing, allowing transcription errors (phonetic codes, confusable letters, edit distance about 20% of the length, or containment). It is a mismatch only when what they said doesn't sound like the listing and the spelling they agreed to clearly differs. A mismatch is marked "mismatch", costs 40 points, flags the check and sends it to Review. Both dashboards show "Candidate listed X".
- Why: "Mercy Genral" is a typo; "Jordan Price" for "Dana Cole" is a different person.

**Reference-ring detection.**
- Problem: candidates sometimes list friends, or each other, as references.
- What I did: a phone or email used by references of two or more candidates, or matching the candidate's own contact, is flagged, linked on the dashboard, penalized, and sends the check to Review.
- Why: shared contacts are a fraud signal a person should look at, even when the call itself sounded great.

**LLM extracts, code decides.**
- Problem: models are good at reading messy text and bad at being consistent.
- What I did: OpenAI structured outputs parse candidate replies, scheduling text and interviews into Pydantic models. Scores, thresholds, state changes and the Clear/Review rollup are plain code.
- Why: the same call always produces the same score, and every rule has a test.

**Per-client YAML.**
- Problem: every agency has different rules.
- What I did: `clients/*.yaml` sets eligible stages, reference count, supervisor rule, recency, channels, attempts, call window, disclosure, questions, ATS mapping and thresholds, all validated on load.
- Why: onboarding a client is a file, not a code change.

**ATS outbox.**
- Problem: the ATS can be down when a check finishes.
- What I did: every update is written to an outbox with the state change, then delivered and retried by the scheduler until the ATS accepts it. A mapper per ATS type produces Bullhorn-style or VMS payloads.
- Why: an ATS outage delays updates instead of losing them.

**Test-phone redirect and simulated mode.**
- Problem: the workbook has fake 555 numbers, and a demo must never text a real stranger.
- What I did: all outbound SMS and calls go to `TEST_PHONE`. The intended address is stored and shown. Replies route by sender and check. `MESSAGING_MODE=simulated` runs the whole flow offline.
- Why: the real flow can be demoed safely on one phone.

**Operator override versus the call window.**
- Problem: automatic calls must respect the client's hours, but an operator sometimes needs to call now.
- What I did: scheduled calls and retries wait for the window. "Place live call now" and "Call again" are explicit overrides, recorded as `window_override=operator` on the attempt and event. "Call again" gives an unreachable or interrupted reference one more call without resetting the automatic retry limits.
- Why: the rules hold by default and every exception is visible.

**Interrupted-call resume.**
- Problem: a reference who talks for two minutes and then goes quiet was being scored as "no answer", losing the answers and burning an attempt.
- What I did: a call that ends on silence or the reference hanging up after they spoke is "interrupted". The partial transcript is kept, the call doesn't count toward the unreachable limit, and the next call opens with "We got cut off earlier — I just have a few more questions", skips any spelling already confirmed, and asks only the unanswered questions. A call that ends right after a full answer to the last question counts as completed. The final score reads both calls together.
- Why: the reference's time is respected and nothing they said is lost.

**Turn-taking tuning.**
- Problem: the agent first cut people off mid-sentence, then waited awkwardly long after complete answers.
- What I did: a short wait after punctuation, a longer one when speech ends mid-sentence (a custom endpointing rule), LiveKit smart endpointing, "Are you still there?" after 6 seconds of silence, and a 60-second hang-up. The agent says "Take your time" only when an answer stops mid-sentence. Every number is an env var.
- Why: these values depend on the voice, the line and the person, so they have to be tunable without a deploy.

## Data quirks in `data/candidate-export.xlsx`

| Record | Issue | Handling |
|---|---|---|
| CAN-1006 | Missing time zone | Inferred from the area code, confirmed in the first SMS, flagged if unknown |
| CAN-1007 / 1008 | Same name, different people | Keyed on candidate_id, never the name; `duplicate_name` flag |
| CAN-1009 | No email | SMS is the candidate channel |
| CAN-1010 | No phone | Contacted by (simulated) email; references still need phones |
| Interviewing / Applied / Withdrawn | Not eligible | Imported and flagged; no check can start |
| Withdrawn mid-check | Stage change | Active check cancelled; ATS notified |
| All rows | No reference data; fake 555 numbers | References collected from the candidate; outbound redirected to `TEST_PHONE` |

The Candidates page shows each quirk next to the candidate.

## Onboarding a new client

Copy a file in `clients/` and edit it. The two shipped clients show the range:

| | `sunrise_staffing` | `metro_health_vms` |
|---|---|---|
| References | 2 | 3, at least one supervisor |
| Recency | 5 years | 2 years |
| Call window | 9:00–17:00 weekdays | 8:00–18:00 weekdays |
| Special question | Reliability and shift coverage | Patient-safety incidents |
| ATS | Bullhorn-style, every event | VMS CLEARED / REVIEW, final results only |
| Mixed signal (`mixed_signal`) | `clear`: hesitant or generic alone doesn't need review | `review` |
| Date mismatch (`date_mismatch`) | `review` | `review` (`flag` keeps the flag but lets scores decide) |

The Clients page compares them side by side, and "Import workbook" loads candidates for one client. A config with a missing or invalid field is rejected on load, naming the field.

## Known gaps and what production needs

- **One test phone.** Everything rings `TEST_PHONE`. Production needs real numbers, opt-out handling per carrier rules, and per-state recording-consent language (some states require all-party consent).
- **SQLite and an in-process scheduler.** Production needs Postgres, a durable job queue and more than one worker.
- **No authentication** on the dashboard or API. Production needs SSO, roles, and an audit trail of who overrode what.
- **Mock ATS only.** Real Bullhorn and VMS integrations need OAuth, field mapping per tenant, and idempotency keys.
- **English only.** The prompt, endpointing and spelling parser assume English.
- **Speech recognition still errs.** Spelling and hints reduce errors but don't remove them. Unconfirmed names are shown as unconfirmed rather than guessed.
- **No audio stored.** Only transcripts are kept. Audio would help dispute resolution, under a retention policy.
- **Time zone by area code** is a guess for mobile numbers. The SMS labels which source it used so the reference can correct it.
- **Reminder SMS ignore quiet hours.** Calls wait for the call window, but nudges and reminders are not yet held overnight.
- **STOP on the shared demo phone blocks everyone.** Twilio's carrier-level opt-out applies to the number, so one reference replying STOP on `TEST_PHONE` blocks texts to every reference until START is sent.

## Lessons from live testing

Each entry gives what happened, then the fix.

- **OpenAI strict-schema bug.** The first live run failed at extraction because OpenAI strict mode rejects open-ended objects, which unit tests with a mocked client never exercise. Fix: answers became a list of `{question_id, answer}`, and a test now checks every response model against OpenAI's strict-schema rules.
- **Turn-taking: cut-offs, then over-long waits.** The agent first jumped in while references were still thinking, then after tuning waited too long after complete answers. Fix: separate waits for finished and unfinished speech, smart endpointing, an idle check-in, and a prompt rule to move on right after a complete answer. All values are configurable.
- **Speech-to-text mangling names.** "Centh" was heard as "Synth" and reference names came back as near-misses. Fix: letter-by-letter spelling with read-back, deterministic parsing, transcriber keyterm hints, and a display layer that shows "Centh".
- **A real reference flagged as someone else, with no examples or dates.** On CHK-DF033AE4 Chris Hale spelled "b h r I s", then "c, c for cat, h r I f", and the parser built "B-H-R-I-S C-C-H-R-I-F", a mismatch. Both references told specific stories but got 0/15 for examples, and Chris's "June 20 24 to September 20 25" scored as could not recall. Fix: say-first identity with phonetic and confusable-letter matching, examples verified by fuzzy quote matching and counted from the told events, and split spoken years read as years. Both transcripts are a scenario in the matrix.
- **Good calls, wrong scores.** On CHK-87A69062 the transcriber turned "I was her charge nurse, her supervisor" into "I was on time to provide you", so supervision scored 0/15. The guardrail redacted Dana's whole examples answer: the stored event is `pregnancy_or_family` at 110.84 s, on a medication catch the transcriber wrote as "she got a long medication. Those were a pregnant patient. Before it was given." The keyword "pregnant" matched the patient, and the whole line was replaced. Chris's "My name is Chris c h r I s h a l e e" left his name unconfirmed. Fix:
  - "supervisor", "charge nurse", "supervised", "med-surg" and "rehire" go to the transcriber as keyterms, and the agent confirms an unclear supervision answer with a yes/no.
  - Supervision is credited only from transcript evidence: supervision words or a yes to the supervision question. Re-running the extraction showed the model's own supervisor answer flipping between runs on the same transcript, so there is no model-only fallback.
  - Redaction is sentence-level and only for the candidate's own protected facts. A patient's condition is clinical work and is kept; "She caught a wrong dose for a kidney patient. She was out for her own surgery." keeps the first sentence.
  - The first re-score read the stored transcript, which was already redacted, so Dana's examples still couldn't be found. A re-score now re-reads Vapi's original transcript (the captured payload, or the Vapi API) and always re-runs extraction.
  - Extraction uses temperature 0 and a fixed seed, so three re-scores gave identical scores. An empty extraction is retried once; if it's still empty, the previous answers are kept with "extraction incomplete, kept previous answers".
  - Letters spelled in passing confirm a name.
- **Voicemail false positives.** Vapi's voicemail detector hung up on real people answering. Fix: detection is off by default (`VAPI_VOICEMAIL_DETECTION=on` re-enables it). The transcript check still catches carrier greetings.
- **Silence timeouts misread as no answer.** On CHK-DAAF64AD a reference spelled their name, answered the dates and then went quiet; Vapi ended on `silence-timed-out`, which was scored as no answer and used up the last attempt. Fix: the interrupted state, which keeps the transcript, doesn't count the attempt, and resumes with only the unanswered questions.
- **Calling without naming the person.** The opening ("Hi, Dana Cole. This is an AI assistant…") never asked for the reference or said who the call was about. Fix: "Hi, may I speak with Dana Cole? I'm an AI assistant from Centh calling on behalf of Sunrise Staffing about a reference for Elena Park." If it's the wrong person, the agent apologizes and ends the call, and the reference is marked `wrong_person` and flagged.
- **Reference reuse caught by ring detection.** Reusing the same test numbers and emails across live checks made later checks show a reference ring, which is exactly what the detector is for. Fix: none needed in the code. The demo script uses fresh numbers and emails, and a ring now sends the check to Review.
- **Demo and test data leaking into the real ATS.** The live mock ATS inbox filled with entries from tests and the demo seeder. Fix: tests use a temporary store, the demo seeder and Playwright post to their own mock ATS on port 8011, and the inbox has a "Clear inbox" button and `POST /ats/clear`.

## Scenario matrix

Eight end-to-end scenarios pin down how the engine treats trust and sentiment. Each one, defined in `app/scenarios.py`, scripts how each reference persona behaves on the call (dates, role, email, supervisor, examples, rehire, a concern, generic answers, a different spelled identity, a volunteered protected detail) and the outcome the check must reach. `live_df033ae4` instead replays both real transcripts from live check CHK-DF033AE4 (saved in `tests/fixtures/`) with the extract the model returned. All run for Elena Park (CAN-1001) at Sunrise Staffing.

| Scenario | Dana Cole | Chris Hale | Expected source / signal / result | Also checked |
|---|---|---|---|---|
| `clear_both` | strong supervisor | strong supervisor | high / positive / CLEAR | no flags, no redactions |
| `one_negative` | strong | verified supervisor; patient-safety concern; would not rehire | high / concerning / REVIEW | Chris's concern quoted; Dana's positives kept, not averaged away |
| `low_source_positive` | glowing; vague dates, can't recall role, personal email | same | low / positive / REVIEW | trust and sentiment kept apart |
| `mixed_hesitant` | strong | hesitant on rehire, generic answers | high / mixed / CLEAR | Sunrise's `mixed_signal: clear` rule, explained in the report |
| `identity_mismatch` | strong | spells another name and organization | low / positive / REVIEW | `identity_mismatch` flag, −40, Chris capped at low |
| `protected_info` | volunteers a medical-leave detail | strong | high / positive / CLEAR | "1 item redacted: medical", never in findings or narrative |
| `date_mismatch` | dates don't overlap the claim | strong | high / positive / REVIEW | dates 0/20, `dates_mismatch` flag, Sunrise's `date_mismatch: review` rule, explained in the report |
| `live_df033ae4` | live replay: says her name; "Kolts", "Normal 2025" | live replay: spells "b h r I s", "c, c for cat", "June 20 24" | high / positive / CLEAR | both identities confirmed, examples 15/15 for both, Chris's dates 20/20 |

Run the whole matrix (simulated: its own `data/autopilot.db`, no SMS, calls or model calls):

```bash
source .venv/bin/activate
python scripts/autopilot.py --all                  # every scenario
python scripts/autopilot.py --scenario one_negative
python scripts/autopilot.py --list                 # names and expected outcomes
```

Each run prints an expected-vs-actual table (source level, signal, result, flags, redactions, plus the extra checks) with PASS or FAIL, exits non-zero on any failure, and saves the check IDs to `data/autopilot_runs.json`. To open them on the dashboard, run the backend on `data/autopilot.db`; the script prints the command. Every scenario also runs in `pytest`, so the matrix is checked on every test run.

`--live` places real calls answered by a Vapi persona assistant on a second Vapi number (`VAPI_PERSONA_PHONE_NUMBER_ID`, with `TEST_PHONE` set to it). It checks the setup, states the credit cost, and asks before starting.

## QA

- Problem: unit tests pinned the parts, but nobody had walked the whole flow the way an operator, candidate and reference would.
- What I did: [`docs/QA_REPORT.md`](docs/QA_REPORT.md) is 77 cases on a fake clock across scheduling, reference collection, workbook quirks, calls and ATS delivery, each with input, expected and actual. 38 failed on the first run; all 38 are fixed and pass.
- The three that mattered most:
  - A call never fired at its booked time if the other reference hadn't replied yet.
  - "in 2 hours" was parsed as 2 PM.
  - A call that ended before the rehire question was scored as "would rehire".
- `python scripts/qa_run.py` runs the cases (`tests/qa/`) and regenerates the report.

## Testing

```bash
pytest -q -rf                                 # backend: 578 tests, including the 77 QA cases and every scenario in the matrix
python scripts/qa_run.py                      # the QA cases, regenerating docs/QA_REPORT.md
python scripts/autopilot.py --all             # the scenario matrix, expected vs actual: 8/8
cd frontend
npm test && npm run typecheck && npm run lint # Vitest + Testing Library: 72 tests
npm run e2e                                   # Playwright smoke: 4 tests
```

Tests never call Twilio, Vapi or OpenAI. External calls are mocked and the clock is frozen with `REFCHECK_NOW`. Every bug from live testing has a test built from the real transcript. `npm run e2e` runs its own backend (8010), dashboard (3010) and mock ATS (8011), so running servers on 8000, 8001 and 3000 are never touched.

## Assumptions

- The eligible stage is whatever the client file lists. Both shipped clients use Selected.
- Recency uses the claimed end date; Metro's two-year rule is measured from the check date.
- Personal email domains never count as an organization match.
- SMS is the channel for candidates and references. Email is only a fallback for a candidate with no phone (CAN-1010). References must have a phone, because the interview is a call; one without is asked for again.
- At the start of every call the agent says it is an AI assistant, who it is calling for and about whom, and asks consent to record before any question.
- Calls happen only inside the client's call window. The exceptions are explicit operator overrides ("Place live call now", "Call again"), recorded on the attempt.
- The ATS gets an update on the state changes and final result that the client's YAML maps. A re-score sends the new result with `"update": true`, so the ATS can tell it from a duplicate.
- Duplicate names are told apart by `candidate_id`, never by name.
- A reference's time zone comes from their area code, falling back to the candidate's. SMS times say which one was used.
- Times in replies ("3pm", "in 2 hours", "tomorrow morning") are read in the reference's time zone. The confirmation SMS reads the time back and says when it was moved into the call window; an unclear reply is asked again rather than guessed.
