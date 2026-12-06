"use client";

import { Search, Users } from "lucide-react";
import Link from "next/link";
import { useDeferredValue, useState } from "react";

import { EmptyState, ErrorState } from "@/components/empty-state";
import { stagger } from "@/components/fx/stagger";
import { TableSkeleton } from "@/components/table-skeleton";
import { PageHeader } from "@/components/page-header";
import { Pill } from "@/components/status";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { api, type CandidateRow, type ClientSummary } from "@/lib/api";
import { issueLabel, stateLabel } from "@/lib/format";
import { useAction, useCandidates, useClients } from "@/lib/queries";
import { useHashTarget } from "@/lib/use-hash-target";

export function CandidatesPage() {
  const candidates = useCandidates();
  const clients = useClients();
  useHashTarget(!!candidates.data && !!clients.data);
  const [q, setQ] = useState("");
  const search = useDeferredValue(q.trim().toLowerCase());
  const rows = (candidates.data ?? []).filter(
    (row) => !search || row.full_name.toLowerCase().includes(search) || row.candidate_id.toLowerCase().includes(search) || row.role.toLowerCase().includes(search),
  );
  const clientList = clients.data ?? [];

  return (
    <>
      <PageHeader
        title="Candidates"
        description="Everyone imported from the client workbooks. Start a check for anyone at an eligible hiring stage."
        actions={clientList.length > 0 && <ImportWorkbook clients={clientList} />}
      />
      {candidates.error ? (
        <ErrorState error={candidates.error} onRetry={() => candidates.refetch()} />
      ) : candidates.isPending ? (
        <TableSkeleton label="Loading candidates" />
      ) : candidates.data.length === 0 ? (
        <EmptyState icon={Users} title="No candidates yet">
          Import a client&apos;s workbook with the button above to list its candidates.
        </EmptyState>
      ) : (
        <>
          <div className="mb-4 flex flex-wrap items-center gap-2">
            <div className="relative w-full max-w-xs">
              <Search className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
              <Input type="search" value={q} onChange={(event) => setQ(event.target.value)} placeholder="Search name, ID or role" aria-label="Search candidates" className="pl-8" />
            </div>
            <p className="ml-auto text-sm text-muted-foreground tabular">
              {rows.length} of {candidates.data.length}
            </p>
          </div>
          {rows.length === 0 ? (
            <p className="rounded-xl border border-dashed px-5 py-10 text-center text-sm text-muted-foreground">No candidate matches “{q}”.</p>
          ) : (
            <CandidatesTable rows={rows} clients={clientList} />
          )}
        </>
      )}
    </>
  );
}

function CandidatesTable({ rows, clients }: { rows: CandidateRow[]; clients: ClientSummary[] }) {
  const nameOf = (clientId: string) => clients.find((client) => client.client_id === clientId)?.display_name ?? clientId;
  return (
    <div className="overflow-hidden rounded-xl border bg-card shadow-surface">
      <Table>
        <TableHeader>
          <TableRow className="bg-surface-2 hover:bg-surface-2">
            <TableHead className="pl-5">Candidate</TableHead>
            <TableHead className="hidden xl:table-cell">Stage</TableHead>
            <TableHead className="hidden xl:table-cell">Contact</TableHead>
            <TableHead>Issues</TableHead>
            <TableHead>Checks</TableHead>
            <TableHead className="pr-5 text-right">Start a check</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {rows.map((row, index) => (
            <TableRow key={row.candidate_id} id={row.candidate_id} data-candidate={row.candidate_id} className="fx-rise fx-anchor" style={stagger(index)}>
              <TableCell className="py-3 pl-5 whitespace-normal">
                <p className="font-medium">{row.full_name}</p>
                <p className="text-xs text-muted-foreground">
                  {row.candidate_id} · {row.role}
                  <span className="xl:hidden"> · {row.hiring_stage}</span>
                </p>
              </TableCell>
              <TableCell className="hidden text-sm xl:table-cell">{row.hiring_stage}</TableCell>
              <TableCell className="hidden text-xs text-muted-foreground xl:table-cell">
                <p>{row.phone ?? "no phone"}</p>
                <p>{row.email ?? "no email"}</p>
              </TableCell>
              <TableCell>
                <div className="flex max-w-64 flex-wrap gap-1">
                  {row.issues.length === 0 ? (
                    <span className="text-xs text-muted-foreground">None</span>
                  ) : (
                    row.issues.map((issue) => (
                      <Pill key={issue} tone={issue === "ineligible_stage" ? "neutral" : "amber"}>
                        {issueLabel(issue)}
                      </Pill>
                    ))
                  )}
                </div>
              </TableCell>
              <TableCell>
                {row.checks.length === 0 ? (
                  <span className="text-xs text-muted-foreground">None</span>
                ) : (
                  <ul className="space-y-0.5">
                    {row.checks.map((check) => (
                      <li key={check.check_id} className="text-xs whitespace-nowrap">
                        <Link href={`/checks/${check.check_id}`} className="font-mono hover:underline" title={nameOf(check.client_id)}>
                          {check.check_id}
                        </Link>
                        <span className="text-muted-foreground"> · {stateLabel(check.state)}</span>
                      </li>
                    ))}
                  </ul>
                )}
              </TableCell>
              <TableCell className="pr-5">
                <StartCheck candidate={row} clients={clients} />
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}

export function StartCheck({ candidate, clients }: { candidate: CandidateRow; clients: ClientSummary[] }) {
  const eligible = clients.filter((client) => candidate.eligible_for.includes(client.client_id));
  const [clientId, setClientId] = useState(eligible[0]?.client_id ?? "");
  const selected = eligible.some((client) => client.client_id === clientId) ? clientId : (eligible[0]?.client_id ?? "");
  const start = useAction((id: string) => api.startCheck(id, candidate.candidate_id));
  const ineligible = eligible.length === 0;
  return (
    <div className="flex items-center justify-end gap-2">
      {ineligible ? (
        <span className="text-right text-xs text-muted-foreground">{candidate.hiring_stage} is not eligible</span>
      ) : (
        <Select value={selected} onValueChange={setClientId}>
          <SelectTrigger size="sm" className="w-38" aria-label={`Client for ${candidate.full_name}`}>
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {eligible.map((client) => (
              <SelectItem key={client.client_id} value={client.client_id}>
                {client.display_name}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      )}
      <Button size="sm" disabled={ineligible || start.isPending} onClick={() => start.mutate(selected)} aria-label={`Start check for ${candidate.full_name}`}>
        Start check
      </Button>
    </div>
  );
}

function ImportWorkbook({ clients }: { clients: ClientSummary[] }) {
  const [clientId, setClientId] = useState(clients[0].client_id);
  const importer = useAction((id: string) => api.importClient(id));
  return (
    <div className="flex items-center gap-2">
      <Select value={clientId} onValueChange={setClientId}>
        <SelectTrigger className="w-48" aria-label="Client workbook to import">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {clients.map((client) => (
            <SelectItem key={client.client_id} value={client.client_id}>
              {client.display_name}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      <Button variant="outline" disabled={importer.isPending} onClick={() => importer.mutate(clientId)}>
        Import workbook
      </Button>
    </div>
  );
}
