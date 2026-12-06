import type { Overview } from "@/lib/api";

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
