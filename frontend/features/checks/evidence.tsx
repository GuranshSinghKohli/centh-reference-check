"use client";

import { ChevronRight, EyeOff, TextSearch, TriangleAlert } from "lucide-react";

import { Panel } from "@/components/panel";
import { Pill } from "@/components/status";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import type { AtsUpdate, Finding, MessageRow, PositiveEvidence, Redaction, ReferenceDetail, UnconfirmedName } from "@/lib/api";
import { atsLabel, clock, humanize, localDateTime } from "@/lib/format";
import { cn } from "@/lib/utils";

import { useQuoteFocus } from "./quote-focus";

const FIELD_LABEL: Record<UnconfirmedName["field"], string> = {
  reference_name: "reference name",
  organization: "organization",
  mentioned_name: "name mentioned on the call",
};

const POSITIVE_LABEL: Record<PositiveEvidence["kind"], string> = { example: "Example", rehire: "Would rehire" };

export function Evidence({
  findings,
  positive = [],
  redactions,
  unconfirmed,
  references,
}: {
  findings: Finding[];
  positive?: PositiveEvidence[];
  redactions: Redaction[];
  unconfirmed: UnconfirmedName[];
  references: ReferenceDetail[];
}) {
  const nameOf = (refId: string | null) => references.find((ref) => ref.ref_id === refId)?.name;
  const hasTranscript = (refId: string | null) => !!references.find((ref) => ref.ref_id === refId)?.transcript.length;
  const { focus } = useQuoteFocus();
  const empty = findings.length === 0 && positive.length === 0 && redactions.length === 0 && unconfirmed.length === 0;
  return (
    <Panel id="evidence" title="Evidence" description="Every finding is tied to the words that support it.">
      {empty ? (
        <p className="py-6 text-center text-sm text-muted-foreground">No evidence yet. Findings appear once a reference call is scored.</p>
      ) : (
        <div className="space-y-5">
          {findings.length > 0 && (
            <ul className="divide-y">
              {findings.map((finding, index) => {
                const linked = hasTranscript(finding.ref_id);
                return (
                  <li key={index} className={cn("-mx-2 rounded-lg px-2 py-4 first:pt-2 last:pb-2", linked && "cursor-pointer transition-colors hover:bg-muted/50")} onClick={linked ? () => focus(finding) : undefined}>
                    <p className="text-sm font-medium">{finding.claim}</p>
                    <blockquote className="mt-2 border-l border-teal/50 pl-3 text-sm text-foreground/90">&ldquo;{finding.quote}&rdquo;</blockquote>
                    <div className="mt-2 flex flex-wrap items-center gap-x-2 gap-y-1.5 text-xs text-muted-foreground">
                      <span>{finding.ref_name || "Reference"}</span>
                      <span aria-hidden>·</span>
                      <span className="font-mono tabular">{clock(finding.t_seconds)}</span>
                      <span aria-hidden>·</span>
                      <span>{humanize(finding.sentiment)}</span>
                      {finding.verify.map((reason) => (
                        <Pill key={reason} tone="amber" className="ml-1">
                          <TriangleAlert className="size-3" aria-hidden />
                          Verify: {reason}
                        </Pill>
                      ))}
                      {linked && (
                        <button
                          type="button"
                          onClick={(event) => {
                            event.stopPropagation();
                            focus(finding);
                          }}
                          className="ml-auto inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 font-medium text-teal transition-colors hover:bg-teal-soft"
                        >
                          <TextSearch className="size-3.5" aria-hidden />
                          Show in transcript
                        </button>
                      )}
                    </div>
                  </li>
                );
              })}
            </ul>
          )}
          {positive.length > 0 && (
            <div>
              <h3 className="text-xs font-medium text-muted-foreground">Strongest positive evidence</h3>
              <ul className="mt-1 divide-y">
                {positive.map((item, index) => {
                  const linked = hasTranscript(item.ref_id);
                  return (
                    <li key={index} className="py-3 last:pb-0">
                      <blockquote className="border-l border-teal/50 pl-3 text-sm text-foreground/90">&ldquo;{item.quote}&rdquo;</blockquote>
                      <div className="mt-2 flex flex-wrap items-center gap-x-2 gap-y-1.5 text-xs text-muted-foreground">
                        <span>{item.ref_name}</span>
                        <span aria-hidden>·</span>
                        <span className="font-mono tabular">{clock(item.t_seconds)}</span>
                        <span aria-hidden>·</span>
                        <span>{POSITIVE_LABEL[item.kind]}</span>
                        {linked && (
                          <button
                            type="button"
                            onClick={() => focus(item)}
                            className="ml-auto inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 font-medium text-teal transition-colors hover:bg-teal-soft"
                          >
                            <TextSearch className="size-3.5" aria-hidden />
                            Show in transcript
                          </button>
                        )}
                      </div>
                    </li>
                  );
                })}
              </ul>
            </div>
          )}
          {redactions.length > 0 && (
            <div className="rounded-lg border border-dashed px-4 py-3">
              <h3 className="text-xs font-medium text-muted-foreground">Redacted from the record</h3>
              <ul className="mt-1.5 space-y-1 text-sm">
                {redactions.map((item, index) => (
                  <li key={index} className="flex items-center gap-2">
                    <EyeOff className="size-3.5 text-muted-foreground" aria-hidden />
                    <span>
                      1 item redacted: {item.category} @ <span className="font-mono tabular">{clock(item.t_seconds)}</span>
                    </span>
                    {nameOf(item.ref_id) && <span className="text-xs text-muted-foreground">· {nameOf(item.ref_id)}</span>}
                  </li>
                ))}
              </ul>
            </div>
          )}
          {unconfirmed.length > 0 && (
            <div className="rounded-lg bg-amber-soft px-4 py-3">
              <h3 className="text-xs font-medium">Names to verify</h3>
              <ul className="mt-1.5 space-y-1 text-sm">
                {unconfirmed.map((item, index) => (
                  <li key={index}>
                    <span className="font-medium">{item.value || "Unknown"}</span>
                    <span className="text-muted-foreground">
                      {" "}
                      · {FIELD_LABEL[item.field]} {item.status === "mismatch" ? "does not match the candidate's listing" : "unconfirmed"}
                      {nameOf(item.ref_id) ? ` (${nameOf(item.ref_id)})` : ""}
                    </span>
                    {item.spelled && <span className="ml-2 font-mono text-xs tracking-wide text-muted-foreground">{item.spelled}</span>}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </Panel>
  );
}

export function MessageThread({ messages, className }: { messages: MessageRow[]; className?: string }) {
  return (
    <Panel id="messages" title="Messages" description="SMS and email in order. Outbound messages show where they were meant to go and where they went." className={className}>
      {messages.length === 0 ? (
        <p className="py-6 text-center text-sm text-muted-foreground">No messages yet.</p>
      ) : (
        <ol className="space-y-3">
          {messages.map((message) => {
            const outbound = message.direction === "outbound";
            return (
              <li key={message.id} className={cn("flex", outbound ? "justify-end" : "justify-start")}>
                <div className={cn("max-w-[85%] rounded-xl px-3.5 py-2.5 text-sm", outbound ? "bg-secondary" : "border")}>
                  <p className="text-xs text-muted-foreground">
                    {outbound ? `To ${message.party_label.toLowerCase()}` : `From ${message.party_label.toLowerCase()}`} · {message.channel.toUpperCase()} · {localDateTime(message.created_at)}
                  </p>
                  <p className="mt-1 whitespace-pre-wrap break-words">{message.body}</p>
                  {outbound && (
                    <p className="mt-1.5 text-xs text-muted-foreground">
                      Sent to <span className="font-mono">{message.address_sent_to || "—"}</span>
                      {message.intended_address && message.intended_address !== message.address_sent_to && (
                        <>
                          {" "}
                          · intended <span className="font-mono">{message.intended_address}</span>
                        </>
                      )}{" "}
                      · {message.status}
                    </p>
                  )}
                </div>
              </li>
            );
          })}
        </ol>
      )}
    </Panel>
  );
}

export function AtsUpdates({ updates, atsType, className }: { updates: AtsUpdate[]; atsType: string; className?: string }) {
  return (
    <Panel id="ats" title="ATS updates" description={`Status written back to the client's ${atsLabel(atsType)} ATS.`} className={className}>
      {updates.length === 0 ? (
        <p className="py-6 text-center text-sm text-muted-foreground">Nothing sent to the ATS yet.</p>
      ) : (
        <ol className="divide-y">
          {updates.map((update) => (
            <li key={update.id} className="py-3 first:pt-0 last:pb-0">
              <Collapsible>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-sm font-medium">{humanize(update.event)}</span>
                  <Pill tone={update.delivered ? "success" : update.last_error ? "danger" : "quiet"}>{update.delivered ? "Delivered" : update.last_error ? "Failed" : "Pending"}</Pill>
                </div>
                <p className="mt-0.5 text-xs text-muted-foreground">
                  {localDateTime(update.created_at)} · {update.attempts} {update.attempts === 1 ? "attempt" : "attempts"}
                </p>
                {update.last_error && <p className="mt-1 text-xs text-destructive">{update.last_error}</p>}
                <CollapsibleTrigger className="group mt-1.5 flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground">
                  <ChevronRight className="size-3.5 transition-transform group-data-[state=open]:rotate-90" aria-hidden />
                  Payload
                </CollapsibleTrigger>
                <CollapsibleContent>
                  <pre className="mt-2 overflow-x-auto rounded-md bg-muted p-3 font-mono text-xs leading-relaxed">{JSON.stringify(update.payload, null, 2)}</pre>
                </CollapsibleContent>
              </Collapsible>
            </li>
          ))}
        </ol>
      )}
    </Panel>
  );
}
