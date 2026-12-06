"use client";

import { Building2, ChevronRight } from "lucide-react";
import type { ReactNode } from "react";

import { EmptyState, ErrorState } from "@/components/empty-state";
import { stagger } from "@/components/fx/stagger";
import { PageHeader } from "@/components/page-header";
import { Pill } from "@/components/status";
import { Button } from "@/components/ui/button";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { Skeleton } from "@/components/ui/skeleton";
import { api, type ClientSummary } from "@/lib/api";
import { atsLabel, humanize } from "@/lib/format";
import { useAction, useClients } from "@/lib/queries";
import { useHashTarget } from "@/lib/use-hash-target";
import { cn } from "@/lib/utils";

const CHANNEL: Record<string, string> = { sms: "SMS", email: "Email", voice: "Voice" };
const channels = (list: string[]) => list.map((item) => CHANNEL[item] ?? humanize(item)).join(", ") || "None";
const hour = (value: number) => `${value}:00`;

type RuleRow = { key: string; label: string; value: (client: ClientSummary) => ReactNode; compare: (client: ClientSummary) => string };

const RULES: RuleRow[] = [
  { key: "refs", label: "References required", value: (c) => c.references_required, compare: (c) => String(c.references_required) },
  { key: "supervisor", label: "Supervisor", value: (c) => (c.require_supervisor ? "Required" : "Not required"), compare: (c) => String(c.require_supervisor) },
  {
    key: "recency",
    label: "Recency",
    value: (c) => (c.max_years_since_worked_together ? `Worked together within ${c.max_years_since_worked_together} years` : "Any time"),
    compare: (c) => String(c.max_years_since_worked_together),
  },
  { key: "candidate_channels", label: "Candidate channels", value: (c) => channels(c.candidate_channels), compare: (c) => c.candidate_channels.join() },
  { key: "reference_channels", label: "Reference channels", value: (c) => channels(c.reference_channels), compare: (c) => c.reference_channels.join() },
  {
    key: "window",
    label: "Call window",
    value: (c) => `${hour(c.call_window.start_hour)}–${hour(c.call_window.end_hour)}${c.call_window.weekdays_only ? ", weekdays" : ", every day"}`,
    compare: (c) => JSON.stringify(c.call_window),
  },
  {
    key: "attempts",
    label: "Attempts",
    value: (c) => `${c.max_collect_attempts} to collect, ${c.max_contact_attempts} to contact, ${c.max_call_attempts} calls, ${c.retry_delay_minutes} min apart`,
    compare: (c) => [c.max_collect_attempts, c.max_contact_attempts, c.max_call_attempts, c.retry_delay_minutes].join(),
  },
  { key: "stages", label: "Eligible stages", value: (c) => c.eligible_stages.join(", "), compare: (c) => c.eligible_stages.join() },
  { key: "confidence", label: "Confidence bands", value: (c) => `High ≥ ${c.confidence.high_min}, medium ≥ ${c.confidence.medium_min}`, compare: (c) => JSON.stringify(c.confidence) },
  { key: "ats", label: "ATS", value: (c) => `${atsLabel(c.ats.type)} · on ${c.ats.send_on.map(humanize).join(", ").toLowerCase()}`, compare: (c) => `${c.ats.type}|${c.ats.send_on.join()}` },
];

export function ClientsPage() {
  const { data, error, isPending, refetch } = useClients();
  useHashTarget(!!data);
  return (
    <>
      <PageHeader title="Clients" description="Each client's rules for reference checks. A teal dot marks a rule that differs between clients." />
      {error ? (
        <ErrorState error={error} onRetry={() => refetch()} />
      ) : isPending ? (
        <div className="grid gap-6 lg:grid-cols-2" aria-busy="true" aria-label="Loading clients">
          <Skeleton className="h-96 rounded-xl" />
          <Skeleton className="h-96 rounded-xl" />
        </div>
      ) : data.length === 0 ? (
        <EmptyState icon={Building2} title="No clients configured">
          Add a client config under clients/ to see its rules here.
        </EmptyState>
      ) : (
        <ClientGrid clients={data} />
      )}
    </>
  );
}

function ClientGrid({ clients }: { clients: ClientSummary[] }) {
  const differs = new Set(RULES.filter((rule) => new Set(clients.map(rule.compare)).size > 1).map((rule) => rule.key));
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      {clients.map((client, index) => (
        <ClientCard key={client.client_id} client={client} differs={differs} index={index} />
      ))}
    </div>
  );
}

function ClientCard({ client, differs, index }: { client: ClientSummary; differs: Set<string>; index: number }) {
  const importer = useAction(() => api.importClient(client.client_id));
  return (
    <article id={client.client_id} aria-labelledby={`client-${client.client_id}`} className="fx-rise fx-anchor flex flex-col rounded-xl border bg-card shadow-surface" style={stagger(index)}>
      <header className="flex items-start justify-between gap-3 p-5">
        <div>
          <h2 id={`client-${client.client_id}`} className="text-base font-semibold">
            {client.display_name}
          </h2>
          <p className="mt-0.5 font-mono text-xs text-muted-foreground">{client.client_id}</p>
        </div>
        <div className="text-right text-sm">
          <p className="font-semibold tabular">{client.active_checks} active</p>
          <p className="text-xs text-muted-foreground tabular">{client.total_checks} total</p>
        </div>
      </header>
      <dl className="divide-y border-t text-sm">
        {RULES.map((rule) => {
          const marked = differs.has(rule.key);
          return (
            <div key={rule.key} className="grid grid-cols-[10rem_1fr] gap-3 px-5 py-2.5" data-rule={rule.key}>
              <dt className="text-muted-foreground">{rule.label}</dt>
              <dd className={cn("flex items-start gap-2", marked && "font-medium")}>
                <span className="min-w-0 flex-1">{rule.value(client)}</span>
                {marked && (
                  <span className="mt-1.5 size-1.5 shrink-0 rounded-full bg-teal" title="Differs between clients">
                    <span className="sr-only">Differs between clients</span>
                  </span>
                )}
              </dd>
            </div>
          );
        })}
        <div className="grid grid-cols-[10rem_1fr] gap-3 px-5 py-2.5">
          <dt className="text-muted-foreground">Disclosure</dt>
          <dd>{client.disclose_ai_and_recording ? "Says it is an AI and the call is recorded" : "No AI or recording disclosure"}</dd>
        </div>
        <div className="grid grid-cols-[10rem_1fr] gap-3 px-5 py-2.5">
          <dt className="text-muted-foreground">ATS endpoint</dt>
          <dd className="font-mono text-xs leading-5 [overflow-wrap:anywhere]">{client.ats.endpoint}</dd>
        </div>
      </dl>
      <Collapsible className="border-t">
        <CollapsibleTrigger className="group flex w-full items-center gap-2 px-5 py-3 text-left text-sm text-muted-foreground hover:text-foreground">
          <ChevronRight className="size-4 transition-transform group-data-[state=open]:rotate-90" aria-hidden />
          Interview questions ({client.questions.length})
        </CollapsibleTrigger>
        <CollapsibleContent>
          <ol className="space-y-3 px-5 pb-5 text-sm">
            {client.questions.map((question, index) => (
              <li key={question.id} className="grid grid-cols-[1.5rem_1fr] gap-1">
                <span className="text-muted-foreground tabular">{index + 1}.</span>
                <div>
                  <p>
                    {question.text} {question.required && <Pill tone="quiet" className="ml-1 h-5 px-2">Required</Pill>}
                  </p>
                  {question.follow_up_hint && <p className="mt-0.5 text-xs text-muted-foreground">Follow-up: {question.follow_up_hint}</p>}
                </div>
              </li>
            ))}
          </ol>
        </CollapsibleContent>
      </Collapsible>
      <footer className="mt-auto flex items-center justify-between gap-3 border-t px-5 py-3">
        <p className="text-xs text-muted-foreground">Loads this client&apos;s candidate workbook.</p>
        <Button size="sm" variant="outline" disabled={importer.isPending} onClick={() => importer.mutate(undefined)}>
          Import workbook
        </Button>
      </footer>
    </article>
  );
}
