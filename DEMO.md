# Demo script (12–15 minutes)

Live run: Sunrise Staffing checks Jordan Ellis (`CAN-1004`, Care Coordinator). Both references are answered by you on the test phone. Dana's call goes cleanly. On Chris's call you go quiet to show an interrupted call that resumes, and the check ends **Clear**.

## Pre-demo checklist (30 minutes before)

Open five terminals in the repo root. Run `source .venv/bin/activate` in terminals 2, 3 and 5.

| Terminal | Command | Check |
|---|---|---|
| 1 ngrok | `ngrok http 8000` | The https URL equals `PUBLIC_BASE_URL` in `.env` |
| 2 mock ATS | `uvicorn mock_ats.server:app --port 8001` | http://127.0.0.1:8001 opens |
| 3 backend | `uvicorn app.main:app --port 8000` | Startup log prints the Twilio and Vapi webhook URLs |
| 4 dashboard | `cd frontend && npm run dev` | http://localhost:3000 shows **Live mode** |
| 5 commands | `python scripts/reset_live_demo.py --yes` | Ends with `READY for the live demo.` |

The reset backs up the live database to `data/backups/<timestamp>.db`, cancels open checks, empties the database, re-imports candidates, clears the mock ATS inbox and runs `doctor --live`. Fix anything it lists under `NOT READY`, then run it again.

- [ ] All five terminals running; restart 2 and 3 after any `.env` change.
- [ ] ngrok URL matches `PUBLIC_BASE_URL`, and the Twilio number's SMS webhook is `<ngrok URL>/webhooks/twilio/sms`.
- [ ] `python scripts/doctor.py --live` passes (the reset already ran it).
- [ ] Vapi has credits for at least four calls (dashboard → Billing).
- [ ] Mock ATS inbox is empty (the reset clears it; the page also has **Clear inbox**).
- [ ] `.env` settings for the demo: `MESSAGING_MODE=live`, `RETRY_DELAY_SECONDS=30`, `VAPI_VOICEMAIL_DETECTION=off`, and `DEMO_IGNORE_CALL_WINDOW=1` if the demo falls outside 9:00–17:00 Mountain on a weekday.
- [ ] Close the `.env` tab in the editor, and any terminal that printed it.
- [ ] Phone charged, ringer on, **not on Do Not Disturb** or a Focus mode.
- [ ] Browser tabs open: README (architecture diagram), dashboard Candidates page, mock ATS inbox, Clients page.
- [ ] Backup video file open in QuickTime, paused at 0:00.

## Script

### 0:00–1:30 · Intro and architecture

Open README → Architecture.

> "Agencies can't let a clinician start until references are checked, and today that's days of phone tag. This engine does the whole loop: it texts the candidate for references, texts each reference to book a time, an AI agent calls them, and code scores the call and updates the ATS. The model only reads and drafts; plain code makes every decision. Each agency is one YAML file."

Point at the left side of the diagram (Twilio, Vapi, OpenAI), the middle (state machine, scheduler, scoring, outbox), and the right (mock ATS, two dashboards).

### 1:30–3:00 · Data quirks (Candidates page)

Open http://localhost:3000/candidates.

- Point at the issue badges: missing time zone (CAN-1006, inferred from the area code), two Alex Morgans (CAN-1007 and CAN-1008, keyed on ID, never name), no email (CAN-1009), no phone (CAN-1010, contacted by email).
- Hover **Start check** on an Interviewing or Withdrawn candidate: it is disabled.

> "The workbook has no reference data and fake 555 numbers, so references come from the candidate, and every text and call is redirected to my test phone. The intended number is still stored and shown."

### 3:00–8:00 · Live run

1. On the Candidates page, row **Jordan Ellis · CAN-1004**, client Sunrise Staffing, click **Start check**. Open the check.
2. The phone gets the candidate text asking for two references. Reply with exactly this:

   ```
   Chris Hale | coworker | no | Care Coordinator | Mercy General | 2023-06 to 2025-09 | +1 303-555-0162 | chale.demo1@mercygeneral.org
   Dana Cole | my supervisor | yes | Care Coordinator | Mercy General | 2023-03 to 2025-10 | +1 303-555-0161 | dcole.demo1@mercygeneral.org
   ```

   For a second run the same day, use `0163` / `0164` and `demo2` in place of `0161` / `0162` and `demo1`. Reusing a number or email from an earlier check is flagged as a reference ring and sends the check to Review.

3. Two reference texts arrive, Chris's first and Dana's second. Both land on the one test phone, so put the first name in the reply: send `Dana now`, wait for "Great, Dana — calling you now.", then send `Chris now`. (A reply with no name answers the most recent text still waiting.) Calls go one at a time, Dana first. On each call, answer as the person named in the greeting.

   > "The texts are in each reference's own time zone: 303 is Denver, so it says Mountain time and that it came from their area code."

4. **Dana's call: say this for a Clear.** Pause briefly between letters.

   | Agent asks | You say |
   |---|---|
   | "Hi, may I speak with Dana Cole? …" | "Yes, this is Dana." |
   | "This call is recorded. Is now a good time?" | "Yes, go ahead." |
   | Spell your name | "D. A. N. A. … C. O. L. E." then "Correct." |
   | Spell the organization | "M. E. R. C. Y. space G. E. N. E. R. A. L." then "Correct." |
   | When did you work together? | "From March 2023 to October 2025." |
   | Their role | "They were a care coordinator on my outpatient team." |
   | Did you supervise them? | "Yes, I was their direct supervisor." |
   | Reliability, with an example | "Very reliable. During the January snowstorm two coordinators called out, and Jordan covered both caseloads without missing a single patient follow-up." |
   | Would you rehire? | "Absolutely, I'd rehire them tomorrow." |
   | Day to day, with an example | "Calm under pressure. Last spring a discharge went wrong, and within an hour they had called the family, the pharmacy and the doctor and fixed it." |

5. While the call runs, show the check page: **Interviewing**, then Dana's card with spelled identity, transcript and score breakdown.

### 8:00–9:30 · Failure case: an interrupted call that resumes

Chris's call starts shortly after Dana's ends.

| Agent asks | You say |
|---|---|
| "Hi, may I speak with Chris Hale? …" | "Yes, speaking." |
| Recorded, good time? | "Sure." |
| Spell your name | "C. H. R. I. S. … H. A. L. E." then "Correct." |
| Spell the organization | "M. E. R. C. Y. space G. E. N. E. R. A. L." then "Correct." |
| When did you work together? | "June 2023 to September 2025." |
| Their role | Say nothing. After about 6 seconds the agent asks "Are you still there?" Stay silent, then hang up. |

> "On our first live test this was scored as 'no answer' and threw away two minutes of answers. Now it's 'interrupted': the transcript is kept, it doesn't count against the reference, and the call-back skips what's done."

Show Chris's card: **Last call: interrupted, 5 questions left** and the next retry about 30 seconds out. When the phone rings again:

| Agent asks | You say |
|---|---|
| "Hi, may I speak with Chris Hale? I'm … calling back … We got cut off earlier — I just have a few more questions." | "Yes, it's Chris. Sorry about that." |
| Recorded, good time? | "Go ahead." |
| Their role (spelling is skipped) | "A care coordinator, same team as me." |
| Did you supervise them? | "No, Dana Cole was our supervisor." |
| Reliability, with an example | "Always on time. When our scheduler quit, Jordan rebuilt the on-call calendar over a weekend so nobody missed a shift." |
| Would you rehire? | "Yes, without hesitation." |
| Day to day, with an example | "Great with families. They once stayed late to walk a patient's daughter through home-care paperwork line by line." |

Show the result: **Clear**, both sources High, signal positive, findings with quotes and timestamps. Open the mock ATS inbox: the **Jordan Ellis · CAN-1004** card with Result, Source and Signal badges, and a link back to the check.

If something else goes wrong on a call, use it: a reference marked unreachable or interrupted gets a **Call again** button, which places one more call as a recorded operator override.

### 9:30–11:00 · Second client

Open the Clients page.

> "Metro Health is a VMS client: three references with at least one supervisor, a two-year recency rule, a patient-safety question, an 8-to-6 window, and the VMS only hears the final result. That's all in this YAML; the workflow code has no 'if Metro'."

On the Candidates page, start a check for **Elena Park · CAN-1001** with client **Metro Health VMS**. Show the candidate text on the phone asking for three references including a supervisor. Don't run its calls; point to the backup Metro check if asked what its report looks like.

### 11:00–12:30 · Non-obvious decisions

On Jordan's check page, point at each:

- **Two scores, kept apart**: how much to trust each source, and what they said.
- **Blind recall**: the agent never said "Care Coordinator" or the dates; code compared Dana's answers with the claim.
- **Evidence**: click a finding to jump to its quote in the transcript.
- **Spelled identity**: what the reference spelled, against what the candidate listed. A different person shows "mismatch" and goes to Review.
- **Reference ring and protected information** are in the backup scenarios if there's time.

### 12:30–13:30 · Lessons from live testing

From README → Lessons: the strict-schema bug only live caught, turn-taking tuning, names mangled by speech-to-text, voicemail false positives, silence read as no answer, the greeting that didn't name anyone, ring detection catching my own reused test numbers, and test data leaking into the ATS inbox.

### 13:30–15:00 · Known gaps

From README → Known gaps: one test phone and recording-consent law, SQLite and an in-process scheduler, no auth, a mock ATS only, English only, no audio stored.

## Fallback plan

**A call or SMS fails mid-demo:** say what failed, open the backup video at the matching point, and continue the script over it.

**Live services are down entirely:** switch to the simulated backup (about 1 minute):

1. Terminal 2: `Ctrl-C`, then `MOCK_ATS_STORE=data/ats_updates.demo.json uvicorn mock_ats.server:app --port 8011`
2. Terminal 5: `python scripts/demo.py`. It prints one line per scenario, with its check ID and result.
3. Terminal 3: `Ctrl-C`, then `DATABASE_URL=sqlite:///data/refcheck.db MESSAGING_MODE=simulated MOCK_ATS_URL=http://127.0.0.1:8011 uvicorn app.main:app --port 8000`
4. Refresh the dashboard (top bar now says simulated). The Checks list has every backup scenario:

| Scenario | Candidate | Shows |
|---|---|---|
| Clear | Elena Park, Sunrise | Both sources High, Clear, Bullhorn payload |
| Review – low source | Priya Shah | Dates and title don't match the claim |
| Review – reference ring | Marcus Reed | Reference phone shared with Elena Park's reference |
| Review – identity mismatch | Jordan Ellis | Spelled "Jordan Price" for Dana Cole, −40 |
| Review – concerning signal | Riley Chen | Patient-safety concern, would not rehire |
| Redaction example | Taylor Kim | Volunteered medical detail, redacted with category and time only |
| Not enough references | Nadia Flores | No answer twice, needs review |
| Metro Health check | Elena Park, Metro | Three references, supervisor, VMS payload |

To go back to live afterwards: `Ctrl-C` terminals 2 and 3 and start them again with the commands from the checklist.
