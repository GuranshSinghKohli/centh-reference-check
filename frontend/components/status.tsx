import { cn } from "@/lib/utils";
import { stateLabel } from "@/lib/format";
import type { Level, Recommendation, Signal } from "@/lib/api";

type Tone = "teal" | "success" | "amber" | "danger" | "neutral" | "quiet";

const TONES: Record<Tone, string> = {
  teal: "bg-teal-soft text-teal border-teal/15",
  success: "bg-success-soft text-success border-success/20",
  amber: "bg-amber-soft text-amber border-amber/20",
  danger: "bg-danger-soft text-destructive border-destructive/20",
  neutral: "bg-secondary text-secondary-foreground border-border",
  quiet: "bg-transparent text-muted-foreground border-border",
};

export function Pill({ tone, children, className, dot }: { tone: Tone; children: React.ReactNode; className?: string; dot?: boolean }) {
  return (
    <span className={cn("inline-flex h-6 items-center gap-1.5 whitespace-nowrap rounded-full border px-2.5 text-xs font-medium", TONES[tone], className)}>
      {dot && <span aria-hidden className="size-1.5 rounded-full bg-current" />}
      {children}
    </span>
  );
}

const ACTIVE = new Set(["awaiting_references", "contacting_references", "scheduled", "interviewing", "reporting"]);

export const isActiveState = (state: string) => ACTIVE.has(state);

export function StateBadge({ state }: { state: string }) {
  const tone: Tone = state === "completed" ? "neutral" : state === "needs_review" ? "amber" : state === "failed" ? "danger" : ACTIVE.has(state) ? "teal" : "quiet";
  return (
    <Pill tone={tone} dot={ACTIVE.has(state)}>
      {stateLabel(state)}
    </Pill>
  );
}

export function SourceBadge({ level }: { level: Level | null | undefined }) {
  if (!level) return <span className="text-muted-foreground">—</span>;
  const tone: Tone = level === "high" ? "success" : level === "low" ? "amber" : "neutral";
  return <Pill tone={tone}>Source {level}</Pill>;
}

export function SignalBadge({ signal }: { signal: Signal | null | undefined }) {
  if (!signal) return <span className="text-muted-foreground">—</span>;
  const tone: Tone = signal === "positive" ? "success" : signal === "concerning" ? "danger" : "neutral";
  return <Pill tone={tone}>Signal {signal}</Pill>;
}

export function ResultBadge({ result, className }: { result: Recommendation | null | undefined; className?: string }) {
  if (!result) return <Pill tone="quiet" className={className}>Pending</Pill>;
  return (
    <Pill tone={result === "clear" ? "success" : "amber"} className={className}>
      {result === "clear" ? "Clear" : "Review"}
    </Pill>
  );
}
