"use client";

import { ArrowUpRight } from "lucide-react";
import Link from "next/link";
import { useMemo } from "react";

import { CountUp } from "@/components/fx/count-up";
import { stagger } from "@/components/fx/stagger";
import { TiltCard } from "@/components/fx/tilt-card";
import { TrustNetwork } from "@/components/fx/trust-network";
import { StateBadge } from "@/components/status";
import { buildNetwork, countCalls, DEMO_NETWORK, type NetworkModel } from "@/lib/activity";
import type { CheckDetail, Overview } from "@/lib/api";
import { duration } from "@/lib/format";
import { cn } from "@/lib/utils";

const LEGEND = [
  { label: "High", className: "bg-success" },
  { label: "Medium", className: "bg-amber" },
  { label: "Low", className: "bg-destructive" },
  { label: "Not scored", className: "bg-muted-foreground/60" },
];

const count = (value: number | null) => (value === null ? "—" : String(Math.round(value)));
const percent = (value: number | null) => (value === null ? "—" : `${Math.round(value)}%`);

export function OverviewHero({ data, hero, details, callsComplete }: { data: Overview; hero: CheckDetail | null; details: CheckDetail[] | null; callsComplete: boolean }) {
  const decided = data.clear_count + data.review_count;
  const model = useMemo<NetworkModel>(() => (hero ? buildNetwork(hero) : DEMO_NETWORK), [hero]);
  const calls = details && details.length ? countCalls(details) : null;
  return (
    <section aria-labelledby="hero-title" className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)]">
      <div className="flex flex-col justify-center">
        <h2 id="hero-title" className="fx-rise max-w-xl text-2xl leading-tight font-semibold tracking-tight text-balance sm:text-[1.75rem]">
          Reference checks that call, listen and score themselves
        </h2>
        <p className="fx-rise mt-2 max-w-lg text-sm text-muted-foreground" style={stagger(1)}>
          Each reference is called, heard out, and scored on two separate axes before the result goes back to the ATS.
        </p>
        <dl className="mt-6 grid grid-cols-2 gap-3">
          <HeroKpi index={2} primary label="Checks completed" value={decided} format={count} note={`${data.completed_today} today`} />
          <HeroKpi index={3} label="Clear rate" value={decided ? (data.clear_count / decided) * 100 : null} format={percent} note={decided ? `${data.clear_count} of ${decided} cleared` : "no results yet"} />
          <HeroKpi index={4} label="Avg time to clear" value={data.avg_time_to_clear_seconds} format={duration} note={data.clear_count ? "from start to Clear" : "no clear results yet"} />
          <HeroKpi index={5} label="Calls placed" value={calls} format={count} note={calls === null ? "loading recent checks" : callsComplete ? "across all checks" : "across recent checks"} />
        </dl>
      </div>
      <figure
        className="fx-rise relative min-h-[340px] overflow-hidden rounded-2xl border bg-card shadow-surface"
        style={stagger(2)}
        aria-label={`Trust network for ${model.candidate}: ${model.refs.length} references`}
      >
        <TrustNetwork model={model} className="absolute inset-0" />
        <figcaption className="pointer-events-none absolute inset-x-0 top-0 flex items-start justify-between gap-3 p-4">
          <div className="min-w-0">
            <p className="truncate text-sm font-medium">{model.candidate}</p>
            <p className="text-xs text-muted-foreground">{model.demo ? "Sample network until a check has references" : `${model.refs.length} references · ${model.checkId}`}</p>
          </div>
          <div className="pointer-events-auto flex shrink-0 items-center gap-2">
            {!model.demo && <StateBadge state={model.state} />}
            {model.checkId && (
              <Link href={`/checks/${model.checkId}`} className="inline-flex size-7 items-center justify-center rounded-md border bg-card/80 text-muted-foreground transition-colors hover:text-foreground" aria-label={`Open ${model.checkId}`}>
                <ArrowUpRight className="size-4" aria-hidden />
              </Link>
            )}
          </div>
        </figcaption>
        <ul className="pointer-events-none absolute inset-x-0 bottom-0 flex flex-wrap items-center gap-x-4 gap-y-1 p-4 text-xs text-muted-foreground" aria-label="Node colour shows source confidence">
          {LEGEND.map((item) => (
            <li key={item.label} className="flex items-center gap-1.5">
              <span aria-hidden className={cn("size-2 rounded-full", item.className)} />
              {item.label}
            </li>
          ))}
          {model.refs.some((ref) => ref.calling) && (
            <li className="flex items-center gap-1.5 text-teal">
              <span aria-hidden className="fx-live-dot size-2 rounded-full bg-teal" />
              On a call now
            </li>
          )}
        </ul>
      </figure>
    </section>
  );
}

function HeroKpi({ index, label, value, format, note, primary }: { index: number; label: string; value: number | null; format: (value: number | null) => string; note: string; primary?: boolean }) {
  return (
    <TiltCard className={cn("fx-rise rounded-xl border bg-card px-4 py-3.5 shadow-surface", primary && "fx-beam")} style={stagger(index)}>
      <dt className="text-xs font-medium text-muted-foreground">{label}</dt>
      <dd className="mt-1 text-2xl font-semibold tracking-tight tabular sm:text-3xl">
        <CountUp value={value} format={format} />
      </dd>
      <dd className="mt-0.5 text-xs text-muted-foreground">{note}</dd>
    </TiltCard>
  );
}
