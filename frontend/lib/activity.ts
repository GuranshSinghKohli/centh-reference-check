// Pure helpers that turn check rows and details into the Overview hero, the activity feed, and call counts.
import type { CheckDetail, CheckRow, EventRow, Level } from "@/lib/api";
import { humanize, stateLabel } from "@/lib/format";

export const MAX_NODES = 40;
const MAX_EVIDENCE_PER_REF = 8;

export interface NetworkRef {
  id: string;
  name: string;
  level: Level | null;
  calling: boolean;
  /** One entry per applicable scoring rule: true if the reference earned it. */
  evidence: boolean[];
}

export interface NetworkModel {
  checkId: string | null;
  candidate: string;
  state: string;
  refs: NetworkRef[];
  demo: boolean;
}

export const DEMO_NETWORK: NetworkModel = {
  checkId: null,
  candidate: "Sample candidate",
  state: "interviewing",
  demo: true,
  refs: [
    { id: "demo-1", name: "Charge nurse", level: "high", calling: false, evidence: [true, true, true, true, true, false] },
    { id: "demo-2", name: "Unit manager", level: "medium", calling: true, evidence: [true, true, false, true, false] },
    { id: "demo-3", name: "Former colleague", level: null, calling: false, evidence: [] },
  ],
};

const HERO_ACTIVE = new Set(["contacting_references", "scheduled", "reporting"]);
const HERO_DONE = new Set(["completed", "needs_review"]);

const newest = (rows: CheckRow[]) => [...rows].sort((a, b) => b.updated_at.localeCompare(a.updated_at))[0] ?? null;

/** The check the hero shows: a live call first, then the most recently touched active or finished check. */
export function pickHeroCheck(rows: CheckRow[]): CheckRow | null {
  return newest(rows.filter((row) => row.state === "interviewing")) ?? newest(rows.filter((row) => HERO_ACTIVE.has(row.state) || HERO_DONE.has(row.state)));
}

export function buildNetwork(detail: CheckDetail): NetworkModel {
  const refs = detail.references;
  const perRef = refs.length ? Math.min(MAX_EVIDENCE_PER_REF, Math.floor((MAX_NODES - 1 - refs.length) / refs.length)) : 0;
  return {
    checkId: detail.check.check_id,
    candidate: detail.candidate.full_name,
    state: detail.check.state,
    demo: false,
    refs: refs.slice(0, MAX_NODES - 1).map((ref) => ({
      id: ref.ref_id,
      name: ref.name,
      level: ref.assessment?.source_level ?? null,
      calling: ref.status === "calling",
      evidence: (ref.assessment?.breakdown ?? [])
        .filter((rule) => rule.status !== "not_applicable")
        .slice(0, perRef)
        .map((rule) => rule.status === "earned"),
    })),
  };
}

export function nodeCount(model: NetworkModel): number {
  return 1 + model.refs.length + model.refs.reduce((sum, ref) => sum + ref.evidence.length, 0);
}

/** Checks worth fetching in full for the feed and call counts: the most recently touched, live ones first. */
export function detailIds(rows: CheckRow[], limit = 12): string[] {
  const ranked = [...rows]
    .filter((row) => row.state !== "cancelled")
    .sort((a, b) => Number(b.state !== "awaiting_references") - Number(a.state !== "awaiting_references") || b.updated_at.localeCompare(a.updated_at));
  return ranked.slice(0, limit).map((row) => row.check_id);
}

export interface ActivityItem {
  key: string;
  checkId: string;
  who: string;
  what: string;
  at: string;
}

function refName(detail: CheckDetail, payload: Record<string, unknown>): string | null {
  const id = typeof payload.ref_id === "string" ? payload.ref_id : null;
  return id ? (detail.references.find((ref) => ref.ref_id === id)?.name ?? null) : null;
}

/** One line of the activity feed, or null for bookkeeping events nobody needs to watch. */
export function describeEvent(event: EventRow, detail: CheckDetail): Omit<ActivityItem, "key" | "checkId" | "at"> | null {
  const payload = event.payload ?? {};
  const candidate = detail.candidate.full_name;
  const reference = refName(detail, payload);
  switch (event.type) {
    case "state_changed":
      return typeof payload.to === "string" ? { who: candidate, what: `moved to ${stateLabel(payload.to)}` } : null;
    case "references_collected":
      return { who: candidate, what: "references collected" };
    case "sms_outbound":
      return { who: payload.party === "candidate" ? candidate : (reference ?? "Reference"), what: "text sent" };
    case "sms_inbound":
      return { who: payload.party === "candidate" ? candidate : (reference ?? candidate), what: "reply received" };
    case "email_outbound":
      return { who: reference ?? candidate, what: "email sent" };
    case "call_scheduled":
      return { who: reference ?? candidate, what: "call scheduled" };
    case "call_started":
      return { who: reference ?? candidate, what: "call started" };
    case "call_retry_scheduled":
      return { who: reference ?? candidate, what: "retry scheduled" };
    case "assessment_recorded":
      return { who: reference ?? candidate, what: typeof payload.source_level === "string" ? `call scored · ${humanize(payload.source_level)} source` : "call scored" };
    case "ats_delivered":
      return { who: candidate, what: "ATS updated" };
    default:
      return null;
  }
}

export function activityFeed(details: CheckDetail[], limit = 6): ActivityItem[] {
  const items: ActivityItem[] = [];
  for (const detail of details) {
    for (const event of detail.events) {
      const line = describeEvent(event, detail);
      if (line) items.push({ ...line, key: `${detail.check.check_id}:${event.id}`, checkId: detail.check.check_id, at: event.created_at });
    }
  }
  return items.sort((a, b) => b.at.localeCompare(a.at) || b.key.localeCompare(a.key)).slice(0, limit);
}

export function countCalls(details: CheckDetail[]): number {
  return details.reduce((sum, detail) => sum + detail.events.filter((event) => event.type === "call_started").length, 0);
}
