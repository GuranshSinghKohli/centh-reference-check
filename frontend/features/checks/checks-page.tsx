"use client";

import { Inbox, Search, SearchX } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useDeferredValue, useState } from "react";

import { EmptyState, ErrorState } from "@/components/empty-state";
import { PageHeader } from "@/components/page-header";
import { Pill, ResultBadge, SignalBadge, SourceBadge, StateBadge } from "@/components/status";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import type { CheckRow } from "@/lib/api";
import { duration, stateLabel } from "@/lib/format";
import { useChecks, useClients } from "@/lib/queries";

const ALL = "all";
const STATES = ["awaiting_references", "contacting_references", "scheduled", "interviewing", "reporting", "completed", "needs_review", "failed", "cancelled"];

export function ChecksPage() {
  const [q, setQ] = useState("");
  const [state, setState] = useState(ALL);
  const [client, setClient] = useState(ALL);
  const search = useDeferredValue(q.trim());
  const filters = { q: search || undefined, state: state === ALL ? undefined : state, client: client === ALL ? undefined : client };
  const filtered = Boolean(filters.q || filters.state || filters.client);
  const checks = useChecks(filters);
  const clients = useClients();

  const clear = () => {
    setQ("");
    setState(ALL);
    setClient(ALL);
  };

  return (
    <>
      <PageHeader title="Checks" description="Every reference check across clients. Open one to see the scores, the evidence, and every message." />
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <div className="relative w-full max-w-xs">
          <Search className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
          <Input type="search" value={q} onChange={(event) => setQ(event.target.value)} placeholder="Search name, candidate or check ID" aria-label="Search checks" className="pl-8" />
        </div>
        <Select value={state} onValueChange={setState}>
          <SelectTrigger className="w-48" aria-label="Filter by state">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={ALL}>All states</SelectItem>
            {STATES.map((value) => (
              <SelectItem key={value} value={value}>
                {stateLabel(value)}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <Select value={client} onValueChange={setClient}>
          <SelectTrigger className="w-48" aria-label="Filter by client">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={ALL}>All clients</SelectItem>
            {clients.data?.map((item) => (
              <SelectItem key={item.client_id} value={item.client_id}>
                {item.display_name}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        {filtered && (
          <Button variant="ghost" onClick={clear}>
            Clear filters
          </Button>
        )}
        {checks.data && (
          <p className="ml-auto text-sm text-muted-foreground tabular" aria-live="polite">
            {checks.data.length} {checks.data.length === 1 ? "check" : "checks"}
          </p>
        )}
      </div>
      {checks.error ? (
        <ErrorState error={checks.error} onRetry={() => checks.refetch()} />
      ) : checks.isPending ? (
        <TableSkeleton />
      ) : checks.data.length === 0 ? (
        filtered ? (
          <EmptyState icon={SearchX} title="No checks match" action={<Button variant="outline" onClick={clear}>Clear filters</Button>}>
            Nothing matches these filters. Try a different name or state.
          </EmptyState>
        ) : (
          <EmptyState icon={Inbox} title="No checks yet" action={<Button asChild><Link href="/candidates">Start a check</Link></Button>}>
            Start a check from the candidate list and it will show up here.
          </EmptyState>
        )
      ) : (
        <ChecksTable rows={checks.data} />
      )}
    </>
  );
}

function ChecksTable({ rows }: { rows: CheckRow[] }) {
  const router = useRouter();
  return (
    <div className="overflow-hidden rounded-xl border bg-card">
      <Table>
        <TableHeader>
          <TableRow className="hover:bg-transparent">
            <TableHead className="pl-5">Candidate</TableHead>
            <TableHead>Client</TableHead>
            <TableHead>State</TableHead>
            <TableHead>Result</TableHead>
            <TableHead className="hidden xl:table-cell">Source</TableHead>
            <TableHead className="hidden xl:table-cell">Signal</TableHead>
            <TableHead className="pr-5 text-right">In state</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {rows.map((row) => (
            <TableRow key={row.check_id} className="cursor-pointer" onClick={() => router.push(`/checks/${row.check_id}`)}>
              <TableCell className="py-3 pl-5">
                <Link href={`/checks/${row.check_id}`} className="font-medium hover:underline" onClick={(event) => event.stopPropagation()}>
                  {row.candidate_name}
                </Link>
                <p className="text-xs text-muted-foreground">
                  {row.candidate_id} · {row.role}
                </p>
              </TableCell>
              <TableCell className="text-sm">{row.client_name}</TableCell>
              <TableCell>
                <div className="flex items-center gap-1.5">
                  <StateBadge state={row.state} />
                  {row.stuck && <Pill tone="amber">Stuck</Pill>}
                </div>
              </TableCell>
              <TableCell>
                <ResultBadge result={row.overall_recommendation} />
              </TableCell>
              <TableCell className="hidden xl:table-cell">
                <SourceBadge level={row.source_confidence} />
              </TableCell>
              <TableCell className="hidden xl:table-cell">
                <SignalBadge signal={row.candidate_signal} />
              </TableCell>
              <TableCell className="pr-5 text-right text-sm text-muted-foreground tabular">{duration(row.age_seconds)}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}

function TableSkeleton() {
  return (
    <div className="space-y-2 rounded-xl border bg-card p-5" aria-busy="true" aria-label="Loading checks">
      {Array.from({ length: 6 }, (_, index) => (
        <Skeleton key={index} className="h-10" />
      ))}
    </div>
  );
}
