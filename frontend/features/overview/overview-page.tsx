"use client";

import { useReducedMotion } from "framer-motion";
import { useMemo } from "react";
import { ArrowRight, Inbox, TriangleAlert } from "lucide-react";
import Link from "next/link";
import { Bar, BarChart, CartesianGrid, Cell, XAxis, YAxis } from "recharts";

import { EmptyState, ErrorState } from "@/components/empty-state";
import { stagger } from "@/components/fx/stagger";
import { PageHeader } from "@/components/page-header";
import { Panel } from "@/components/panel";
import { isActiveState, StateBadge } from "@/components/status";
import { Button } from "@/components/ui/button";
import { ChartContainer, ChartTooltip, ChartTooltipContent, type ChartConfig } from "@/components/ui/chart";
import { Skeleton } from "@/components/ui/skeleton";
import type { Overview } from "@/lib/api";
import { duration, humanize, shortDuration, stateLabel } from "@/lib/format";
import { activityFeed, detailIds, pickHeroCheck } from "@/lib/activity";
import { useCheckDetails, useChecks, useOverview } from "@/lib/queries";

import { ActivityFeed } from "./activity-feed";
import { OverviewHero } from "./overview-hero";

const STATE_ORDER = ["awaiting_references", "contacting_references", "scheduled", "interviewing", "reporting", "completed", "needs_review", "failed", "cancelled"];

function stateFill(state: string) {
  if (state === "completed") return "var(--chart-2)";
  if (state === "needs_review") return "var(--chart-4)";
  if (state === "failed") return "var(--chart-5)";
  if (state === "cancelled") return "var(--chart-3)";
  return "var(--chart-1)";
}

export function OverviewPage() {
  const { data, error, isPending, refetch } = useOverview();
  return (
    <>
      <PageHeader
        title="Overview"
        description="Every reference check across clients. Refreshes every few seconds."
        actions={
          <Button asChild variant="outline">
            <Link href="/candidates">Start a check</Link>
          </Button>
        }
      />
      {error ? <ErrorState error={error} onRetry={() => refetch()} /> : isPending ? <OverviewSkeleton /> : data.total_checks === 0 ? <NoChecks /> : <OverviewBody data={data} />}
    </>
  );
}

function NoChecks() {
  return (
    <EmptyState
      icon={Inbox}
      title="No checks yet"
      action={
        <Button asChild>
          <Link href="/candidates">Import candidates</Link>
        </Button>
      }
    >
      Import a client&apos;s candidates, then start a check to see live progress here.
    </EmptyState>
  );
}

function OverviewSkeleton() {
  return (
    <div className="space-y-6" aria-busy="true" aria-label="Loading overview">
      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)]">
        <div className="flex flex-col justify-center gap-3">
          <Skeleton className="h-7 w-4/5" />
          <Skeleton className="h-4 w-3/5" />
          <div className="mt-3 grid grid-cols-2 gap-3">
            {[0, 1, 2, 3].map((i) => (
              <div key={i} className="space-y-2.5 rounded-xl border bg-card px-4 py-3.5">
                <Skeleton className="h-3 w-24" />
                <Skeleton className="h-8 w-16" />
                <Skeleton className="h-3 w-28" />
              </div>
            ))}
          </div>
        </div>
        <Skeleton className="min-h-[340px] rounded-2xl" />
      </div>
      <Skeleton className="h-20 rounded-xl" />
      <div className="grid gap-6 lg:grid-cols-3">
        <Skeleton className="h-72 rounded-xl lg:col-span-2" />
        <Skeleton className="h-72 rounded-xl" />
      </div>
      <div className="grid gap-6 lg:grid-cols-2">
        <Skeleton className="h-64 rounded-xl" />
        <Skeleton className="h-64 rounded-xl" />
      </div>
    </div>
  );
}

function OverviewBody({ data }: { data: Overview }) {
  const decided = data.clear_count + data.review_count;
  const checks = useChecks({});
  const rows = useMemo(() => checks.data ?? [], [checks.data]);
  const heroRow = useMemo(() => pickHeroCheck(rows), [rows]);
  const ids = useMemo(() => {
    const recent = detailIds(rows);
    return heroRow && !recent.includes(heroRow.check_id) ? [heroRow.check_id, ...recent] : recent;
  }, [rows, heroRow]);
  const details = useCheckDetails(ids);
  const hero = details.data.find((detail) => detail.check.check_id === heroRow?.check_id) ?? null;
  const withCalls = rows.filter((row) => row.state !== "awaiting_references" && row.state !== "cancelled");
  const callsComplete = withCalls.every((row) => ids.includes(row.check_id));
  const feed = useMemo(() => activityFeed(details.data), [details.data]);
  return (
    <div className="space-y-6">
      <OverviewHero data={data} hero={hero} details={checks.isSuccess && !details.pending ? details.data : null} callsComplete={callsComplete} />
      <dl className="fx-rise grid grid-cols-2 gap-px overflow-hidden rounded-xl border bg-border shadow-surface lg:grid-cols-4" style={stagger(6)}>
        <Kpi label="Active checks" value={String(data.active_checks)} note={`${data.total_checks} in total`} />
        <Kpi label="Completed today" value={String(data.completed_today)} note={`${decided} with a result`} />
        <Kpi label="Sent to review" value={data.review_percent === null ? "—" : `${data.review_percent}%`} note={decided ? `${data.review_count} of ${decided} results` : "no results yet"} />
        <Kpi label="Waiting on a person" value={String(data.needs_attention.length)} note={data.needs_attention.length ? "see Needs attention" : "nothing waiting"} />
      </dl>
      <div className="grid gap-6 lg:grid-cols-3">
        <StateChart data={data} index={7} />
        <ActivityFeed items={feed} loading={checks.isPending || details.pending} index={8} />
      </div>
      <div className="grid gap-6 lg:grid-cols-3">
        <NeedsAttention data={data} index={9} />
        <StageChart data={data} index={10} />
        <ConfidenceChart data={data} index={10} />
      </div>
    </div>
  );
}

function Kpi({ label, value, note }: { label: string; value: string; note: string }) {
  return (
    <div className="bg-card px-5 py-3.5">
      <dt className="text-xs font-medium text-muted-foreground">{label}</dt>
      <dd className="mt-1 text-xl font-semibold tracking-tight tabular">{value}</dd>
      <dd className="mt-0.5 text-xs text-muted-foreground">{note}</dd>
    </div>
  );
}

function DataTable({ caption, rows }: { caption: string; rows: [string, string][] }) {
  return (
    <table className="sr-only">
      <caption>{caption}</caption>
      <tbody>
        {rows.map(([label, value]) => (
          <tr key={label}>
            <th scope="row">{label}</th>
            <td>{value}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

const countConfig = { count: { label: "Checks", color: "var(--chart-1)" } } satisfies ChartConfig;

function StateChart({ data, index }: { data: Overview; index: number }) {
  const animate = !useReducedMotion();
  const rows = STATE_ORDER.filter((state) => data.checks_by_state[state]).map((state) => ({ state, label: stateLabel(state), count: data.checks_by_state[state] }));
  return (
    <Panel id="by-state" title="Checks by state" description="In pipeline order, top to bottom." className="fx-rise lg:col-span-2" style={stagger(index)}>
      <ChartContainer config={countConfig} className="aspect-auto h-64 w-full" role="img" aria-label="Bar chart of checks by state">
        <BarChart data={rows} layout="vertical" margin={{ left: 8, right: 16 }}>
          <CartesianGrid horizontal={false} />
          <XAxis type="number" allowDecimals={false} tickLine={false} axisLine={false} />
          <YAxis type="category" dataKey="label" width={150} tickLine={false} axisLine={false} />
          <ChartTooltip cursor={{ fill: "var(--muted)" }} content={<ChartTooltipContent hideIndicator />} />
          <Bar dataKey="count" radius={4} barSize={18} isAnimationActive={animate}>
            {rows.map((row) => (
              <Cell key={row.state} fill={stateFill(row.state)} />
            ))}
          </Bar>
        </BarChart>
      </ChartContainer>
      <DataTable caption="Checks by state" rows={rows.map((row) => [row.label, String(row.count)])} />
    </Panel>
  );
}

function NeedsAttention({ data, index }: { data: Overview; index: number }) {
  return (
    <Panel id="attention" title="Needs attention" description="Waiting on a person, or stuck in one stage too long." className="fx-rise" style={stagger(index)}>
      {data.needs_attention.length === 0 ? (
        <p className="py-8 text-center text-sm text-muted-foreground">Nothing is waiting on you.</p>
      ) : (
        <ul className="-mx-2 max-h-[17rem] divide-y overflow-y-auto overscroll-contain" tabIndex={0} aria-label={`${data.needs_attention.length} checks need attention`}>
          {data.needs_attention.map((item) => (
            <li key={item.check_id}>
              <Link href={`/checks/${item.check_id}`} className="group flex items-center gap-3 rounded-md px-2 py-2.5 hover:bg-muted/60">
                <TriangleAlert className="size-4 shrink-0 text-amber" aria-hidden />
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-sm font-medium">{item.candidate_name}</span>
                  <span className="block truncate text-xs text-muted-foreground">
                    {humanize(item.state_reason) || stateLabel(item.state)} · {duration(item.age_seconds)} in stage
                  </span>
                </span>
                {!isActiveState(item.state) && <StateBadge state={item.state} />}
                <ArrowRight className="size-4 text-muted-foreground opacity-0 transition-opacity group-hover:opacity-100" aria-hidden />
              </Link>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

const stageConfig = { seconds: { label: "Average", color: "var(--chart-2)" } } satisfies ChartConfig;

function StageChart({ data, index }: { data: Overview; index: number }) {
  const animate = !useReducedMotion();
  const rows = data.time_in_stage.filter((row) => row.state !== "completed").map((row) => ({ ...row, label: stateLabel(row.state) }));
  return (
    <Panel id="time-in-stage" title="Time in stage" description="Average time a check spends in each stage." className="fx-rise" style={stagger(index)}>
      {rows.length === 0 ? (
        <p className="py-8 text-center text-sm text-muted-foreground">No stage history yet.</p>
      ) : (
        <ChartContainer config={stageConfig} className="aspect-auto h-56 w-full" role="img" aria-label="Bar chart of average time in each stage">
          <BarChart data={rows} layout="vertical" margin={{ left: 8, right: 16 }}>
            <CartesianGrid horizontal={false} />
            <XAxis type="number" tickFormatter={(value: number) => shortDuration(value)} tickLine={false} axisLine={false} />
            <YAxis type="category" dataKey="label" width={150} tickLine={false} axisLine={false} interval={0} />
            <ChartTooltip cursor={{ fill: "var(--muted)" }} content={<ChartTooltipContent hideIndicator formatter={(value) => duration(Number(value))} />} />
            <Bar dataKey="seconds" fill="var(--color-seconds)" radius={4} barSize={16} isAnimationActive={animate} />
          </BarChart>
        </ChartContainer>
      )}
      <DataTable caption="Average time in stage" rows={rows.map((row) => [row.label, duration(row.seconds)])} />
    </Panel>
  );
}

const LEVEL_FILL: Record<string, string> = { high: "var(--chart-success)", medium: "var(--chart-3)", low: "var(--chart-4)", positive: "var(--chart-success)", mixed: "var(--chart-3)", concerning: "var(--chart-5)" };

type LevelRow = { key: string; label: string; count: number };

function ConfidenceChart({ data, index }: { data: Overview; index: number }) {
  const animate = !useReducedMotion();
  const source: LevelRow[] = (["high", "medium", "low"] as const).map((level) => ({ key: level, label: humanize(level), count: data.confidence_distribution[level] ?? 0 }));
  const signal: LevelRow[] = (["positive", "mixed", "concerning"] as const).map((level) => ({ key: level, label: humanize(level), count: data.signal_distribution[level] ?? 0 }));
  return (
    <Panel id="confidence" title="Confidence distribution" description="Two scores, kept apart: how far to trust the sources, and what they said." className="fx-rise" style={stagger(index)}>
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-1">
        {[
          { title: "Source confidence", rows: source },
          { title: "Candidate signal", rows: signal },
        ].map(({ title, rows }) => (
          <figure key={title}>
            <figcaption className="mb-2 text-xs font-medium text-muted-foreground">{title}</figcaption>
            <ChartContainer config={countConfig} className="aspect-auto h-44 w-full lg:h-32" role="img" aria-label={`Bar chart of ${title.toLowerCase()}`}>
              <BarChart data={rows} margin={{ top: 8, right: 16 }}>
                <CartesianGrid vertical={false} />
                <XAxis dataKey="label" tickLine={false} axisLine={false} interval={0} tick={{ fontSize: 11 }} />
                <YAxis allowDecimals={false} tickLine={false} axisLine={false} width={24} />
                <ChartTooltip cursor={{ fill: "var(--muted)" }} content={<ChartTooltipContent hideIndicator />} />
                <Bar dataKey="count" radius={4} barSize={28} isAnimationActive={animate}>
                  {rows.map((row) => (
                    <Cell key={row.key} fill={LEVEL_FILL[row.key]} />
                  ))}
                </Bar>
              </BarChart>
            </ChartContainer>
            <DataTable caption={title} rows={rows.map((row) => [row.label, String(row.count)])} />
          </figure>
        ))}
      </div>
    </Panel>
  );
}
