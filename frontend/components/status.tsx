import { cn } from "@/lib/utils";
import { stateLabel } from "@/lib/format";
import type { Level, Recommendation, Signal } from "@/lib/api";

type Tone = "teal" | "amber" | "danger" | "neutral" | "quiet";

const TONES: Record<Tone, string> = {
  teal: "bg-teal-soft text-teal border-transparent",
  amber: "bg-amber-soft text-amber border-transparent",
  danger: "bg-danger-soft text-destructive border-transparent",
  neutral: "bg-secondary text-secondary-foreground border-transparent",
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

export function StateBadge({ state }: { state: string }) {
  const tone: Tone = state === "completed" ? "teal" : state === "needs_review" ? "amber" : state === "failed" ? "danger" : ACTIVE.has(state) ? "neutral" : "quiet";
  return (
    <Pill tone={tone} dot={ACTIVE.has(state)}>
      {stateLabel(state)}
    </Pill>
  );
}

export function SourceBadge({ level }: { level: Level | null | undefined }) {
  if (!level) return <span className="text-muted-foreground">—</span>;
  const tone: Tone = level === "high" ? "teal" : level === "low" ? "amber" : "neutral";
  return <Pill tone={tone}>Source {level}</Pill>;
}

export function SignalBadge({ signal }: { signal: Signal | null | undefined }) {
  if (!signal) return <span className="text-muted-foreground">—</span>;
  const tone: Tone = signal === "positive" ? "teal" : signal === "concerning" ? "danger" : "neutral";
  return <Pill tone={tone}>Signal {signal}</Pill>;
}

export function ResultBadge({ result, className }: { result: Recommendation | null | undefined; className?: string }) {
  if (!result) return <Pill tone="quiet" className={className}>Pending</Pill>;
  return (
    <Pill tone={result === "clear" ? "teal" : "amber"} className={className}>
      {result === "clear" ? "Clear" : "Review"}
    </Pill>
  );
}
