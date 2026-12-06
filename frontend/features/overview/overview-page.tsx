"use client";

import { ArrowRight, Inbox, TriangleAlert } from "lucide-react";
import Link from "next/link";
import { Bar, BarChart, CartesianGrid, Cell, XAxis, YAxis } from "recharts";

import { EmptyState, ErrorState } from "@/components/empty-state";
import { PageHeader } from "@/components/page-header";
import { Panel } from "@/components/panel";
import { StateBadge } from "@/components/status";
import { Button } from "@/components/ui/button";
import { ChartContainer, ChartTooltip, ChartTooltipContent, type ChartConfig } from "@/components/ui/chart";
import { Skeleton } from "@/components/ui/skeleton";
import type { Overview } from "@/lib/api";
import { duration, humanize, shortDuration, stateLabel } from "@/lib/format";
import { useOverview } from "@/lib/queries";

const STATE_ORDER = ["awaiting_references", "contacting_references", "scheduled", "interviewing", "reporting", "completed", "needs_review", "failed", "cancelled"];

function stateFill(state: string) {
  if (state === "needs_review") return "var(--chart-4)";
  if (state === "failed" || state === "cancelled") return "var(--chart-3)";
  if (state === "completed") return "var(--chart-1)";
  return "var(--chart-2)";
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
      Import a client&apos;s candidate export and start a check. Checks, charts, and anything that needs a person will show up here.
    </EmptyState>
  );
}

function OverviewSkeleton() {
  return (
    <div className="space-y-6" aria-busy="true" aria-label="Loading overview">
      <Skeleton className="h-28 rounded-xl" />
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
  return (
    <div className="space-y-6">
      <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-xl border bg-border lg:grid-cols-4">
        <Kpi label="Active checks" value={String(data.active_checks)} note={`${data.total_checks} in total`} />
        <Kpi label="Completed today" value={String(data.completed_today)} note={`${decided} with a result`} />
        <Kpi label="Avg time to clear" value={duration(data.avg_time_to_clear_seconds)} note={data.clear_count ? `across ${data.clear_count} clear` : "no clear results yet"} />
        <Kpi label="Sent to review" value={data.review_percent === null ? "—" : `${data.review_percent}%`} note={decided ? `${data.review_count} of ${decided} results` : "no results yet"} />
      </dl>
      <div className="grid gap-6 lg:grid-cols-3">
        <StateChart data={data} />
        <NeedsAttention data={data} />
      </div>
      <div className="grid gap-6 lg:grid-cols-2">
        <StageChart data={data} />
        <ConfidenceChart data={data} />
      </div>
    </div>
  );
}

function Kpi({ label, value, note }: { label: string; value: string; note: string }) {
  return (
    <div className="bg-card px-5 py-4">
      <dt className="text-xs font-medium text-muted-foreground">{label}</dt>
      <dd className="mt-1 text-3xl font-semibold tracking-tight tabular">{value}</dd>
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

function StateChart({ data }: { data: Overview }) {
  const rows = STATE_ORDER.filter((state) => data.checks_by_state[state]).map((state) => ({ state, label: stateLabel(state), count: data.checks_by_state[state] }));
  return (
    <Panel id="by-state" title="Checks by state" description="In pipeline order, top to bottom." className="lg:col-span-2">
      <ChartContainer config={countConfig} className="aspect-auto h-64 w-full" role="img" aria-label="Bar chart of checks by state">
        <BarChart data={rows} layout="vertical" margin={{ left: 8, right: 16 }}>
          <CartesianGrid horizontal={false} />
          <XAxis type="number" allowDecimals={false} tickLine={false} axisLine={false} />
          <YAxis type="category" dataKey="label" width={150} tickLine={false} axisLine={false} />
          <ChartTooltip cursor={{ fill: "var(--muted)" }} content={<ChartTooltipContent hideIndicator />} />
          <Bar dataKey="count" radius={4} barSize={18}>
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

function NeedsAttention({ data }: { data: Overview }) {
  return (
    <Panel id="attention" title="Needs attention" description="Waiting on a person, or stuck in one stage too long.">
      {data.needs_attention.length === 0 ? (
        <p className="py-8 text-center text-sm text-muted-foreground">Nothing is waiting on you.</p>
      ) : (
        <ul className="-mx-2 divide-y">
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
                <StateBadge state={item.state} />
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

function StageChart({ data }: { data: Overview }) {
  const rows = data.time_in_stage.filter((row) => row.state !== "completed").map((row) => ({ ...row, label: stateLabel(row.state) }));
  return (
    <Panel id="time-in-stage" title="Time in stage" description="Average time a check spends in each stage.">
      {rows.length === 0 ? (
        <p className="py-8 text-center text-sm text-muted-foreground">No stage history yet.</p>
      ) : (
        <ChartContainer config={stageConfig} className="aspect-auto h-56 w-full" role="img" aria-label="Bar chart of average time in each stage">
          <BarChart data={rows} layout="vertical" margin={{ left: 8, right: 16 }}>
            <CartesianGrid horizontal={false} />
            <XAxis type="number" tickFormatter={(value: number) => shortDuration(value)} tickLine={false} axisLine={false} />
            <YAxis type="category" dataKey="label" width={150} tickLine={false} axisLine={false} interval={0} />
            <ChartTooltip cursor={{ fill: "var(--muted)" }} content={<ChartTooltipContent hideIndicator formatter={(value) => duration(Number(value))} />} />
            <Bar dataKey="seconds" fill="var(--color-seconds)" radius={4} barSize={16} />
          </BarChart>
        </ChartContainer>
      )}
      <DataTable caption="Average time in stage" rows={rows.map((row) => [row.label, duration(row.seconds)])} />
    </Panel>
  );
}

const LEVEL_FILL: Record<string, string> = { high: "var(--chart-1)", medium: "var(--chart-3)", low: "var(--chart-4)", positive: "var(--chart-1)", mixed: "var(--chart-3)", concerning: "var(--chart-5)" };

type LevelRow = { key: string; label: string; count: number };

function ConfidenceChart({ data }: { data: Overview }) {
  const source: LevelRow[] = (["high", "medium", "low"] as const).map((level) => ({ key: level, label: humanize(level), count: data.confidence_distribution[level] ?? 0 }));
  const signal: LevelRow[] = (["positive", "mixed", "concerning"] as const).map((level) => ({ key: level, label: humanize(level), count: data.signal_distribution[level] ?? 0 }));
  return (
    <Panel id="confidence" title="Confidence distribution" description="Two scores, kept apart: how far to trust the sources, and what they said.">
      <div className="grid gap-4 sm:grid-cols-2">
        {[
          { title: "Source confidence", rows: source },
          { title: "Candidate signal", rows: signal },
        ].map(({ title, rows }) => (
          <figure key={title}>
            <figcaption className="mb-2 text-xs font-medium text-muted-foreground">{title}</figcaption>
            <ChartContainer config={countConfig} className="aspect-auto h-44 w-full" role="img" aria-label={`Bar chart of ${title.toLowerCase()}`}>
              <BarChart data={rows} margin={{ top: 8, right: 16 }}>
                <CartesianGrid vertical={false} />
                <XAxis dataKey="label" tickLine={false} axisLine={false} interval={0} tick={{ fontSize: 11 }} />
                <YAxis allowDecimals={false} tickLine={false} axisLine={false} width={24} />
                <ChartTooltip cursor={{ fill: "var(--muted)" }} content={<ChartTooltipContent hideIndicator />} />
                <Bar dataKey="count" radius={4} barSize={28}>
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
