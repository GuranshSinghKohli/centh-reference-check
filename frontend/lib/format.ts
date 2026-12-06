const STATE_LABELS: Record<string, string> = {
  awaiting_references: "Awaiting references",
  contacting_references: "Contacting references",
  scheduled: "Scheduled",
  interviewing: "Interviewing",
  reporting: "Reporting",
  completed: "Completed",
  needs_review: "Needs review",
  failed: "Failed",
  cancelled: "Cancelled",
};

export function stateLabel(state: string): string {
  return STATE_LABELS[state] ?? humanize(state);
}

export function humanize(value: string | null | undefined): string {
  if (!value) return "";
  const text = value.replace(/_/g, " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export function duration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return "—";
  const total = Math.max(0, Math.round(seconds));
  const days = Math.floor(total / 86400);
  const hours = Math.floor((total % 86400) / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  if (days) return `${days}d ${hours}h`;
  if (hours) return `${hours}h ${minutes}m`;
  if (minutes) return `${minutes}m`;
  return `${total}s`;
}

/** Largest unit only, for chart axes: "1d", "19h", "26m". */
export function shortDuration(seconds: number): string {
  const total = Math.max(0, Math.round(seconds));
  if (total >= 86400) return `${Math.round(total / 86400)}d`;
  if (total >= 3600) return `${Math.round(total / 3600)}h`;
  if (total >= 60) return `${Math.round(total / 60)}m`;
  return `${total}s`;
}

/** Seconds into a call as m:ss, the way the transcript and evidence cite it. */
export function clock(seconds: number): string {
  const total = Math.max(0, Math.floor(seconds));
  return `${String(Math.floor(total / 60)).padStart(2, "0")}:${String(total % 60).padStart(2, "0")}`;
}

export function dateTime(iso: string | null | undefined, timeZone?: string): string {
  if (!iso) return "—";
  return new Intl.DateTimeFormat("en-US", {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
    timeZone,
    timeZoneName: timeZone ? "short" : undefined,
  }).format(new Date(iso));
}

/** A UTC instant in the viewer's own time zone, with the zone named. */
export function localDateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  return new Intl.DateTimeFormat("en-US", { weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit", timeZoneName: "short" }).format(new Date(iso));
}

/** Coarse relative time for activity feeds: "just now", "4m ago", "3h ago", "2d ago". */
export function ago(iso: string, now: number = Date.now()): string {
  const seconds = Math.max(0, Math.round((now - new Date(iso).getTime()) / 1000));
  if (seconds < 45) return "just now";
  if (seconds < 3600) return `${Math.max(1, Math.round(seconds / 60))}m ago`;
  if (seconds < 86400) return `${Math.round(seconds / 3600)}h ago`;
  return `${Math.round(seconds / 86400)}d ago`;
}

export function atsLabel(type: string): string {
  return ({ bullhorn: "Bullhorn", vms: "VMS" } as Record<string, string>)[type] ?? humanize(type);
}

export function issueLabel(issue: string): string {
  return (
    {
      missing_time_zone: "Missing time zone",
      missing_email: "No email",
      missing_phone: "No phone",
      duplicate_name: "Duplicate name",
      ineligible_stage: "Ineligible stage",
    }[issue] ?? humanize(issue)
  );
}
