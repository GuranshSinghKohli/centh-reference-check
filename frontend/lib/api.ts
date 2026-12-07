// Typed client for the FastAPI /api routes. Types mirror the Pydantic models in app/api.py.

export const API_BASE = (process.env.NEXT_PUBLIC_API_BASE || "http://127.0.0.1:8000").replace(/\/$/, "");

export type Mode = "live" | "simulated";
export type Level = "high" | "medium" | "low";
export type Signal = "positive" | "mixed" | "concerning";
export type Recommendation = "clear" | "review";

export interface Meta {
  mode: Mode;
  test_phone: string;
  mock_ats_url: string;
  desk_url: string;
  pipeline: string[];
  scenarios: { value: string; label: string }[];
}

export interface StuckCheck {
  check_id: string;
  candidate_name: string;
  client_id: string;
  state: string;
  state_reason: string | null;
  age_seconds: number;
}

export interface Overview {
  total_checks: number;
  active_checks: number;
  completed_today: number;
  checks_by_state: Record<string, number>;
  clear_count: number;
  review_count: number;
  review_percent: number | null;
  avg_time_to_clear_seconds: number | null;
  confidence_distribution: Record<Level, number>;
  signal_distribution: Record<Signal, number>;
  time_in_stage: { state: string; seconds: number }[];
  needs_attention: StuckCheck[];
}

export interface CheckRow {
  check_id: string;
  candidate_id: string;
  candidate_name: string;
  role: string;
  client_id: string;
  client_name: string;
  state: string;
  state_reason: string | null;
  source_confidence: Level | null;
  candidate_signal: Signal | null;
  overall_recommendation: Recommendation | null;
  flags: string[];
  stuck: boolean;
  age_seconds: number;
  created_at: string;
  updated_at: string;
}

export interface CandidateInfo {
  candidate_id: string;
  first_name: string;
  last_name: string;
  full_name: string;
  role: string;
  hiring_stage: string;
  phone: string | null;
  email: string | null;
  time_zone: string | null;
  time_zone_source: string | null;
  import_issues: string[];
}

export interface ClientRules {
  client_id: string;
  display_name: string;
  references_required: number;
  require_supervisor: boolean;
  max_years_since_worked_together: number | null;
  candidate_channels: string[];
  reference_channels: string[];
  call_window: string;
  ats_type: string;
}

export interface Stage {
  state: string;
  status: "done" | "current" | "upcoming";
  seconds: number;
}

export interface Span {
  state: string;
  seconds: number;
  open: boolean;
}

export interface EventRow {
  id: number;
  type: string;
  payload: Record<string, unknown>;
  created_at: string;
}

export type IdentityStatus = "confirmed" | "unconfirmed" | "mismatch";

export interface IdentityField {
  value: string | null;
  status: IdentityStatus;
  spelled: string | null;
  source: string | null;
}

export interface CallInfo {
  outcome: string;
  ended_reason: string | null;
  override: string | null;
  attempts: number;
  started_at: string;
  started_at_utc: string;
  next_retry: string | null;
  next_retry_utc: string | null;
}

export interface Rule {
  id: string;
  label: string;
  possible: number;
  earned: number;
  status: "earned" | "missed" | "not_applicable" | "penalty";
  note: string | null;
}

export interface Assessment {
  source_score: number;
  source_achievable: number;
  source_percent: number;
  source_level: Level;
  source_reasons: string[];
  breakdown: Rule[];
  candidate_signal: Signal;
  signal_reasons: string[];
}

export interface RingLink {
  check_id: string | null;
  candidate_id: string;
  candidate_name: string;
  matched: string;
  used_as: string;
}

export interface TranscriptLine {
  t_seconds: number;
  speaker: string;
  text: string;
}

export interface ReferenceDetail {
  ref_id: string;
  name: string;
  relationship: string | null;
  is_supervisor: boolean;
  reference_title: string | null;
  organization: string | null;
  unit: string | null;
  claimed_title: string | null;
  claimed_from: string | null;
  claimed_to: string | null;
  phone: string | null;
  email: string | null;
  status: string;
  time_zone: string;
  identity: { reference_name: IdentityField; organization: IdentityField } | null;
  last_call: CallInfo | null;
  transcript: TranscriptLine[];
  assessment: Assessment | null;
  ring: RingLink[];
  can_reply: boolean;
  can_interview: boolean;
  can_call: boolean;
  can_call_again: boolean;
}

export interface Finding {
  ref_id: string | null;
  ref_name: string | null;
  claim: string;
  quote: string;
  t_seconds: number;
  sentiment: string;
  verify: string[];
}

/** A verified quote behind a good result: an example the reference told, or their yes to rehire. */
export interface PositiveEvidence {
  ref_id: string;
  ref_name: string;
  kind: "example" | "rehire";
  quote: string;
  t_seconds: number;
}

export interface Redaction {
  ref_id: string | null;
  category: string;
  t_seconds: number;
}

export interface UnconfirmedName {
  ref_id: string;
  field: "reference_name" | "organization" | "mentioned_name";
  value: string | null;
  spelled: string | null;
  status: "unconfirmed" | "mismatch";
}

export interface MessageRow {
  id: number;
  direction: "inbound" | "outbound";
  channel: string;
  party: string;
  party_label: string;
  body: string;
  address_sent_to: string | null;
  intended_address: string | null;
  status: string;
  created_at: string;
}

export interface AtsUpdate {
  id: number;
  event: string;
  delivered: boolean;
  attempts: number;
  last_error: string | null;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface CheckSummary {
  check_id: string;
  state: string;
  state_reason: string | null;
  flags: string[];
  source_confidence: Level | null;
  candidate_signal: Signal | null;
  overall_recommendation: Recommendation | null;
  narrative: string | null;
  reasons: string[];
  created_at: string;
  updated_at: string;
  completed_at: string | null;
  terminal: boolean;
}

export interface CheckDetail {
  check: CheckSummary;
  candidate: CandidateInfo;
  client: ClientRules;
  window_open: boolean;
  zone_name: string;
  sample_reply: string;
  stages: Stage[];
  spans: Span[];
  events: EventRow[];
  references: ReferenceDetail[];
  findings: Finding[];
  positive_evidence: PositiveEvidence[];
  redactions: Redaction[];
  unconfirmed_names: UnconfirmedName[];
  messages: MessageRow[];
  ats_updates: AtsUpdate[];
}

export interface CandidateRow extends CandidateInfo {
  issues: string[];
  eligible_for: string[];
  checks: { check_id: string; client_id: string; state: string }[];
}

export interface Question {
  id: string;
  text: string;
  follow_up_hint: string;
  required: boolean;
}

export interface ClientSummary {
  client_id: string;
  display_name: string;
  eligible_stages: string[];
  references_required: number;
  require_supervisor: boolean;
  max_years_since_worked_together: number | null;
  candidate_channels: string[];
  reference_channels: string[];
  max_collect_attempts: number;
  max_contact_attempts: number;
  max_call_attempts: number;
  retry_delay_minutes: number;
  call_window: { start_hour: number; end_hour: number; weekdays_only: boolean };
  disclose_ai_and_recording: boolean;
  questions: Question[];
  ats: { type: string; endpoint: string; send_on: string[] };
  confidence: { high_min: number; medium_min: number };
  active_checks: number;
  total_checks: number;
}

export interface ActionResult {
  ok: boolean;
  message: string;
  check_id: string | null;
  vapi_call_id: string | null;
}

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      ...init,
      headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
    });
  } catch {
    throw new ApiError(`Cannot reach the backend at ${API_BASE}. Is uvicorn running?`, 0);
  }
  if (!response.ok) {
    let detail = `${response.status} ${response.statusText}`;
    try {
      const body = await response.json();
      if (typeof body?.detail === "string") detail = body.detail;
      else if (Array.isArray(body?.detail)) detail = body.detail.map((item: { msg?: string }) => item.msg).join("; ");
    } catch {
      // keep the status line
    }
    throw new ApiError(detail, response.status);
  }
  return (await response.json()) as T;
}

function post<T>(path: string, body?: unknown): Promise<T> {
  return request<T>(path, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) });
}

function query(params: Record<string, string | undefined>): string {
  const entries = Object.entries(params).filter(([, value]) => value) as [string, string][];
  return entries.length ? `?${new URLSearchParams(entries).toString()}` : "";
}

export const api = {
  meta: () => request<Meta>("/api/meta"),
  overview: () => request<Overview>("/api/overview"),
  checks: (filters: { state?: string; client?: string; q?: string } = {}) => request<CheckRow[]>(`/api/checks${query(filters)}`),
  check: (id: string) => request<CheckDetail>(`/api/checks/${encodeURIComponent(id)}`),
  clients: () => request<ClientSummary[]>("/api/clients"),
  candidates: () => request<CandidateRow[]>("/api/candidates"),
  startCheck: (clientId: string, candidateId: string) => post<ActionResult>("/api/checks", { client_id: clientId, candidate_id: candidateId }),
  importClient: (clientId: string) => post<ActionResult>(`/api/clients/${encodeURIComponent(clientId)}/import`),
  cancelCheck: (id: string) => post<ActionResult>(`/api/checks/${encodeURIComponent(id)}/cancel`),
  rescoreCheck: (id: string) => post<ActionResult>(`/api/checks/${encodeURIComponent(id)}/rescore`),
  placeCall: (refId: string) => post<ActionResult>(`/api/references/${encodeURIComponent(refId)}/call`),
  callAgain: (refId: string) => post<ActionResult>(`/api/references/${encodeURIComponent(refId)}/call-again`),
  candidateReply: (id: string, body: { body?: string; sample?: boolean }) => post<ActionResult>(`/api/checks/${encodeURIComponent(id)}/reply`, body),
  referenceReply: (refId: string, body: string) => post<ActionResult>(`/api/references/${encodeURIComponent(refId)}/reply`, { body }),
  interview: (refId: string, scenario: string) => post<ActionResult>(`/api/references/${encodeURIComponent(refId)}/interview`, { scenario }),
};
