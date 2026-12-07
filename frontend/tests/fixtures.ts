import type { CandidateRow, CheckDetail, CheckRow, CheckSummary, ClientSummary, Overview, ReferenceDetail, Rule } from "@/lib/api";

export const OVERVIEW: Overview = {
  total_checks: 6,
  active_checks: 3,
  completed_today: 2,
  checks_by_state: { awaiting_references: 2, scheduled: 1, completed: 2, needs_review: 1 },
  clear_count: 1,
  review_count: 1,
  review_percent: 50,
  avg_time_to_clear_seconds: 5400,
  confidence_distribution: { high: 1, medium: 0, low: 1 },
  signal_distribution: { positive: 2, mixed: 0, concerning: 0 },
  time_in_stage: [
    { state: "awaiting_references", seconds: 3600 },
    { state: "scheduled", seconds: 900 },
    { state: "completed", seconds: 120 },
  ],
  needs_attention: [
    { check_id: "CHK-REVIEW01", candidate_name: "Taylor Kim", client_id: "sunrise_staffing", state: "needs_review", state_reason: "missing_contact", age_seconds: 7200 },
  ],
};

export const EMPTY_OVERVIEW: Overview = {
  total_checks: 0,
  active_checks: 0,
  completed_today: 0,
  checks_by_state: {},
  clear_count: 0,
  review_count: 0,
  review_percent: null,
  avg_time_to_clear_seconds: null,
  confidence_distribution: { high: 0, medium: 0, low: 0 },
  signal_distribution: { positive: 0, mixed: 0, concerning: 0 },
  time_in_stage: [],
  needs_attention: [],
};

const breakdown: Rule[] = [
  { id: "relationship", label: "Relationship confirmed on the call", possible: 20, earned: 20, status: "earned", note: null },
  { id: "dates", label: "Recalled dates overlap the claim", possible: 20, earned: 0, status: "missed", note: "recalled dates do not overlap the candidate's claim" },
  { id: "title", label: "Recalled title matches the claim", possible: 0, earned: 0, status: "not_applicable", note: "no title was claimed" },
  { id: "supervisor", label: "Supervisor confirmed on the call", possible: 15, earned: 0, status: "missed", note: null },
  { id: "email_domain", label: "Work email domain matches the organization", possible: 15, earned: 15, status: "earned", note: null },
  { id: "examples", label: "At least two concrete examples", possible: 15, earned: 0, status: "missed", note: null },
];

function reference(overrides: Partial<ReferenceDetail>): ReferenceDetail {
  return {
    ref_id: "ref-dana",
    name: "Dana Cole",
    relationship: "former supervisor",
    is_supervisor: true,
    reference_title: null,
    organization: "Mercy General",
    unit: "ICU",
    claimed_title: null,
    claimed_from: "2024-02",
    claimed_to: "2025-11",
    phone: "+1 202-555-7003",
    email: "dana@mercygeneral.org",
    status: "completed",
    time_zone: "America/New_York",
    identity: {
      reference_name: { value: "Dana Cole", status: "confirmed", spelled: "D-A-N-A C-O-L-E", source: "spelled_matches_records" },
      organization: { value: "Mercy General", status: "confirmed", spelled: null, source: "records" },
    },
    last_call: {
      outcome: "completed",
      ended_reason: "customer-ended-call",
      override: null,
      attempts: 1,
      started_at: "Fri Dec 04, 10:00:00 AM EST (15:00:00 UTC)",
      started_at_utc: "2026-12-04T15:00:00Z",
      next_retry: null,
      next_retry_utc: null,
    },
    transcript: [],
    assessment: {
      source_score: 35,
      source_achievable: 85,
      source_percent: 41,
      source_level: "low",
      source_reasons: [],
      breakdown,
      candidate_signal: "positive",
      signal_reasons: ["no red flag, and they would rehire"],
    },
    ring: [],
    can_reply: false,
    can_interview: false,
    can_call: false,
    can_call_again: false,
    ...overrides,
  };
}

export function checkDetail(overrides: { check?: Partial<CheckSummary>; references?: ReferenceDetail[]; unconfirmed_names?: CheckDetail["unconfirmed_names"] } = {}): CheckDetail {
  return {
    check: {
      check_id: "CHK-04C6DDCE",
      state: "completed",
      state_reason: "report_ready",
      flags: [],
      source_confidence: "low",
      candidate_signal: "positive",
      overall_recommendation: "review",
      narrative: "Priya Shah finished reference checks with a review recommendation.",
      reasons: ["Dana Cole is a low-confidence source"],
      created_at: "2026-12-04T15:00:00Z",
      updated_at: "2026-12-04T15:00:00Z",
      completed_at: "2026-12-04T15:00:00Z",
      terminal: true,
      ...overrides.check,
    },
    candidate: {
      candidate_id: "CAN-1003",
      first_name: "Priya",
      last_name: "Shah",
      full_name: "Priya Shah",
      role: "Registered Nurse",
      hiring_stage: "Offer",
      phone: "+1 202-555-0102",
      email: "priya@example.test",
      time_zone: "America/New_York",
      time_zone_source: "workbook",
      import_issues: [],
    },
    client: {
      client_id: "sunrise_staffing",
      display_name: "Sunrise Staffing",
      references_required: 2,
      require_supervisor: true,
      max_years_since_worked_together: 5,
      candidate_channels: ["sms"],
      reference_channels: ["sms"],
      call_window: "9:00–17:00, weekdays",
      ats_type: "bullhorn",
    },
    window_open: true,
    zone_name: "America/New_York",
    sample_reply: "Dana Cole | former supervisor | yes | ...",
    stages: [
      { state: "awaiting_references", status: "done", seconds: 600 },
      { state: "contacting_references", status: "done", seconds: 1200 },
      { state: "scheduled", status: "done", seconds: 0 },
      { state: "interviewing", status: "done", seconds: 300 },
      { state: "reporting", status: "done", seconds: 5 },
      { state: "completed", status: "current", seconds: 60 },
    ],
    spans: [],
    events: [],
    references: overrides.references ?? [
      reference({}),
      reference({
        ref_id: "ref-chris",
        name: "Chris Hale",
        relationship: "colleague",
        is_supervisor: false,
        identity: {
          reference_name: { value: "Chris Hall", status: "unconfirmed", spelled: "C-H-R-I-S H-A-L-L", source: "spelled" },
          organization: { value: "Mercy General", status: "confirmed", spelled: null, source: "records" },
        },
        transcript: [
          { t_seconds: 96, speaker: "agent", text: "Anything else we should know?" },
          { t_seconds: 102, speaker: "reference", text: "[redacted]" },
        ],
      }),
    ],
    findings: [
      {
        ref_id: "ref-dana",
        ref_name: "Dana Cole",
        claim: "Recalled dates do not overlap the dates the candidate claimed.",
        quote: "We worked together from January 2016 until June 2018.",
        t_seconds: 8,
        sentiment: "neutral",
        verify: ["the reference's recall disagrees with the candidate's claim"],
      },
    ],
    positive_evidence: [{ ref_id: "ref-dana", ref_name: "Dana Cole", kind: "rehire", quote: "Absolutely, I would rehire her tomorrow.", t_seconds: 60 }],
    redactions: [{ ref_id: "ref-chris", category: "medical", t_seconds: 102 }],
    unconfirmed_names: overrides.unconfirmed_names ?? [{ ref_id: "ref-chris", field: "reference_name", value: "Chris Hall", spelled: "C-H-R-I-S H-A-L-L", status: "unconfirmed" }],
    messages: [
      {
        id: 1,
        direction: "outbound",
        channel: "sms",
        party: "candidate",
        party_label: "Candidate",
        body: "Hi Priya, please reply with 2 references.",
        address_sent_to: "+15555550199",
        intended_address: "+1 202-555-0102",
        status: "simulated",
        created_at: "2026-12-04T15:00:00Z",
      },
    ],
    ats_updates: [{ id: 1, event: "completed", delivered: true, attempts: 1, last_error: null, payload: { status: "Reference Check Complete" }, created_at: "2026-12-04T15:00:00Z" }],
  };
}

export { reference };

export const CHECK_ROWS: CheckRow[] = [
  {
    check_id: "CHK-04C6DDCE",
    candidate_id: "CAN-1003",
    candidate_name: "Priya Shah",
    role: "Registered Nurse",
    client_id: "sunrise_staffing",
    client_name: "Sunrise Staffing",
    state: "completed",
    state_reason: "report_ready",
    source_confidence: "low",
    candidate_signal: "positive",
    overall_recommendation: "review",
    flags: [],
    stuck: false,
    age_seconds: 60,
    created_at: "2026-12-04T15:00:00Z",
    updated_at: "2026-12-04T15:00:00Z",
  },
  {
    check_id: "CHK-STUCK001",
    candidate_id: "CAN-1002",
    candidate_name: "Marcus Reed",
    role: "Staffing Coordinator",
    client_id: "metro_health_vms",
    client_name: "Metro Health VMS",
    state: "awaiting_references",
    state_reason: null,
    source_confidence: null,
    candidate_signal: null,
    overall_recommendation: null,
    flags: [],
    stuck: true,
    age_seconds: 200000,
    created_at: "2026-12-02T15:00:00Z",
    updated_at: "2026-12-02T15:00:00Z",
  },
];

function client(overrides: Partial<ClientSummary>): ClientSummary {
  return {
    client_id: "sunrise_staffing",
    display_name: "Sunrise Staffing",
    eligible_stages: ["Selected", "Offer"],
    references_required: 2,
    require_supervisor: false,
    max_years_since_worked_together: null,
    candidate_channels: ["sms", "email"],
    reference_channels: ["sms"],
    max_collect_attempts: 3,
    max_contact_attempts: 3,
    max_call_attempts: 2,
    retry_delay_minutes: 15,
    call_window: { start_hour: 9, end_hour: 17, weekdays_only: true },
    disclose_ai_and_recording: true,
    questions: [{ id: "q1", text: "How do you know the candidate?", follow_up_hint: "Ask for dates", required: true }],
    ats: { type: "bullhorn", endpoint: "http://127.0.0.1:8001/bullhorn", send_on: ["completed"] },
    confidence: { high_min: 70, medium_min: 40 },
    active_checks: 1,
    total_checks: 4,
    ...overrides,
  };
}

export const CLIENTS: ClientSummary[] = [
  client({}),
  client({
    client_id: "metro_health_vms",
    display_name: "Metro Health VMS",
    eligible_stages: ["Selected"],
    references_required: 3,
    require_supervisor: true,
    max_years_since_worked_together: 2,
    call_window: { start_hour: 8, end_hour: 18, weekdays_only: true },
    ats: { type: "vms", endpoint: "http://127.0.0.1:8001/updates", send_on: ["completed", "needs_review"] },
    active_checks: 0,
    total_checks: 0,
  }),
];

function candidate(overrides: Partial<CandidateRow>): CandidateRow {
  const first = overrides.first_name ?? "Elena";
  const last = overrides.last_name ?? "Park";
  return {
    candidate_id: "CAN-1001",
    first_name: first,
    last_name: last,
    full_name: `${first} ${last}`,
    role: "Registered Nurse",
    hiring_stage: "Selected",
    phone: "+1 202-555-0101",
    email: "elena@example.test",
    time_zone: "America/New_York",
    time_zone_source: "workbook",
    import_issues: [],
    issues: [],
    eligible_for: ["sunrise_staffing", "metro_health_vms"],
    checks: [],
    ...overrides,
  };
}

export const CANDIDATES: CandidateRow[] = [
  candidate({ checks: [{ check_id: "CHK-A03A49DA", client_id: "sunrise_staffing", state: "completed" }] }),
  candidate({ candidate_id: "CAN-1006", first_name: "Nadia", last_name: "Flores", time_zone: null, issues: ["missing_time_zone"] }),
  candidate({ candidate_id: "CAN-1007", first_name: "Alex", last_name: "Morgan", issues: ["duplicate_name"] }),
  candidate({ candidate_id: "CAN-1010", first_name: "Noah", last_name: "Patel", phone: null, email: null, issues: ["missing_phone", "missing_email"] }),
  candidate({ candidate_id: "CAN-1011", first_name: "Avery", last_name: "Cole", hiring_stage: "Interviewing", issues: ["ineligible_stage"], eligible_for: [] }),
  candidate({ candidate_id: "CAN-1012", first_name: "Devon", last_name: "Price", hiring_stage: "Withdrawn", issues: ["ineligible_stage"], eligible_for: [] }),
];
