"use client";

import { motion, useReducedMotion } from "framer-motion";
import { Check, ChevronRight, Link2, Minus, Phone, RotateCcw, TriangleAlert, X } from "lucide-react";
import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";

import { CountUp } from "@/components/fx/count-up";
import { stagger } from "@/components/fx/stagger";
import { prefersReducedMotion } from "@/components/fx/use-active";
import { Pill, SignalBadge, SourceBadge } from "@/components/status";
import { Button } from "@/components/ui/button";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { api, type Assessment, type Finding, type IdentityField, type ReferenceDetail, type Rule } from "@/lib/api";
import { clock, humanize, localDateTime } from "@/lib/format";
import { useAction, useMeta } from "@/lib/queries";
import { cn } from "@/lib/utils";

import { quoteLine, useQuoteFocus } from "./quote-focus";

const CALLABLE = new Set(["scheduled", "contacted", "collected"]);

export function ReferenceCard({ reference: ref, terminal, windowOpen, findings = [] }: { reference: ReferenceDetail; terminal: boolean; windowOpen: boolean; findings?: Finding[] }) {
  const reduce = useReducedMotion();
  const meta = useMeta();
  const simulated = meta.data?.mode === "simulated";
  const placement = [ref.reference_title, ref.organization, ref.unit].filter(Boolean).join(" · ");
  return (
    <motion.article
      initial={reduce ? false : { opacity: 0, y: 6 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.25, ease: [0.22, 1, 0.36, 1] }}
      aria-labelledby={`ref-${ref.ref_id}`}
      className="rounded-xl border bg-card shadow-surface"
    >
      <div className="flex flex-wrap items-start justify-between gap-3 p-5">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h3 id={`ref-${ref.ref_id}`} className="text-base font-semibold">
              {ref.name}
            </h3>
            {ref.identity && <IdentityBadge label="Name" field={ref.identity.reference_name} />}
          </div>
          <p className="mt-1 text-sm text-muted-foreground">
            {humanize(ref.relationship) || "Relationship not stated"}
            {ref.is_supervisor && !ref.relationship?.includes("supervisor") ? " · supervisor" : ""}
            {placement ? ` · ${placement}` : ""}
          </p>
          <p className="mt-1 text-xs text-muted-foreground">
            Candidate claims {ref.claimed_title || "no title"}, {ref.claimed_from || "?"} to {ref.claimed_to || "?"} · {ref.phone || "no phone"} · {ref.email || "no email"}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          {ref.assessment && <SourceBadge level={ref.assessment.source_level} />}
          {ref.assessment && <SignalBadge signal={ref.assessment.candidate_signal} />}
          <Pill tone="quiet">{humanize(ref.status)}</Pill>
        </div>
      </div>

      {ref.ring.length > 0 && (
        <div className="mx-5 mb-4 flex gap-2.5 rounded-lg bg-amber-soft px-3.5 py-2.5 text-sm">
          <Link2 className="mt-0.5 size-4 shrink-0 text-amber" aria-hidden />
          <p>
            <span className="font-medium">Same contact used by </span>
            {ref.ring.map((other, index) => (
              <span key={`${other.candidate_id}-${other.check_id}`}>
                {other.check_id ? (
                  <Link href={`/checks/${other.check_id}`} className="font-medium underline underline-offset-2">
                    {other.candidate_name}
                  </Link>
                ) : (
                  <span className="font-medium">{other.candidate_name}</span>
                )}
                <span className="text-muted-foreground">
                  {" "}
                  as {other.used_as}, same {other.matched}
                </span>
                {index < ref.ring.length - 1 ? "; " : ""}
              </span>
            ))}
          </p>
        </div>
      )}

      <div className="grid gap-px border-t bg-border md:grid-cols-2">
        <div className="bg-card p-5">
          <h4 className="mb-3 text-xs font-medium text-muted-foreground">Last call</h4>
          {ref.last_call ? (
            <dl className="space-y-1.5 text-sm">
              <Fact label="Outcome">{humanize(ref.last_call.outcome)}</Fact>
              {ref.last_call.ended_reason && (
                <Fact label="Ended reason">
                  <code className="rounded bg-muted px-1.5 py-0.5 font-mono text-xs">{ref.last_call.ended_reason}</code>
                </Fact>
              )}
              {ref.last_call.override && <Fact label="Override">Rang outside the call window ({humanize(ref.last_call.override)})</Fact>}
              <Fact label="Attempt">{ref.last_call.attempts}</Fact>
              <Fact label="Started">{localDateTime(ref.last_call.started_at_utc)}</Fact>
              {ref.last_call.next_retry_utc && <Fact label="Next retry">{localDateTime(ref.last_call.next_retry_utc)}</Fact>}
              {ref.identity && (
                <>
                  <Fact label="Name">
                    <SpelledValue field={ref.identity.reference_name} listed={ref.name} />
                  </Fact>
                  <Fact label="Organization">
                    <SpelledValue field={ref.identity.organization} listed={ref.organization} />
                  </Fact>
                </>
              )}
            </dl>
          ) : (
            <p className="text-sm text-muted-foreground">Not called yet.</p>
          )}
          <CallAction reference={ref} terminal={terminal} windowOpen={windowOpen} live={meta.data?.mode === "live"} testPhone={meta.data?.test_phone} />
          <CallAgain reference={ref} />
        </div>
        <div className="bg-card p-5">
          <h4 className="mb-3 text-xs font-medium text-muted-foreground">Score breakdown</h4>
          {ref.assessment ? <Breakdown assessment={ref.assessment} name={ref.name} /> : <p className="text-sm text-muted-foreground">Scored after the reference call.</p>}
        </div>
      </div>

      {ref.transcript.length > 0 && <Transcript reference={ref} findings={findings} />}
      {simulated && !terminal && (ref.can_reply || ref.can_interview) && <SimulatedActions reference={ref} />}
    </motion.article>
  );
}

function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-[6.5rem_1fr] gap-2">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="min-w-0">{children}</dd>
    </div>
  );
}

export function IdentityBadge({ label, field }: { label: string; field: IdentityField }) {
  const tone = field.status === "confirmed" ? "success" : field.status === "mismatch" ? "danger" : "amber";
  return (
    <Pill tone={tone}>
      {field.status === "confirmed" && <Check className="size-3" aria-hidden />}
      {field.status === "mismatch" && <TriangleAlert className="size-3" aria-hidden />}
      {label} {field.status}
    </Pill>
  );
}

function SpelledValue({ field, listed }: { field: IdentityField; listed: string | null }) {
  return (
    <span className="inline-flex flex-wrap items-center gap-x-2 gap-y-1">
      <span>{field.value || "—"}</span>
      <span className={cn("text-xs", field.status === "confirmed" && "text-success", field.status === "unconfirmed" && "font-medium text-amber", field.status === "mismatch" && "font-medium text-destructive")}>
        {field.status}
      </span>
      {field.spelled && (
        <span className="font-mono text-xs tracking-wide text-muted-foreground">
          <span className="sr-only">spelled </span>
          {field.spelled}
        </span>
      )}
      {field.status === "mismatch" && <span className="basis-full text-xs text-muted-foreground">Candidate listed {listed || "nothing"}</span>}
    </span>
  );
}

function CallAgain({ reference: ref }: { reference: ReferenceDetail }) {
  const again = useAction((refId: string) => api.callAgain(refId));
  if (!ref.can_call_again) return null;
  return (
    <div className="mt-4 flex flex-wrap items-center gap-2">
      <Button variant="outline" size="sm" onClick={() => again.mutate(ref.ref_id)} disabled={again.isPending}>
        <RotateCcw aria-hidden /> {again.isPending ? "Calling…" : "Call again"}
      </Button>
      <span className="text-xs text-muted-foreground">
        Operator override: one more call{ref.status === "interrupted" ? ", resuming where it stopped" : ""}. Retry limits stay the same.
      </span>
    </div>
  );
}

function CallAction({ reference: ref, terminal, windowOpen, live, testPhone }: { reference: ReferenceDetail; terminal: boolean; windowOpen: boolean; live: boolean; testPhone?: string }) {
  const call = useAction((refId: string) => api.placeCall(refId));
  if (terminal || !CALLABLE.has(ref.status)) return null;
  if (!ref.can_call && !live) {
    return (
      <div className="mt-4 flex flex-wrap items-center gap-2">
        <Button variant="outline" size="sm" disabled>
          <Phone aria-hidden /> Place live call now
        </Button>
        <span className="text-xs text-muted-foreground">Live calls need live mode.</span>
      </div>
    );
  }
  return (
    <div className="mt-4 flex flex-wrap items-center gap-2">
      <Button size="sm" onClick={() => call.mutate(ref.ref_id)} disabled={call.isPending}>
        <Phone aria-hidden /> {call.isPending ? "Placing call…" : "Place live call now"}
      </Button>
      <span className="text-xs text-muted-foreground">
        Rings {testPhone ?? "the test phone"} through Vapi{windowOpen ? "" : ", outside the call window"}.
      </span>
    </div>
  );
}

function Points({ rule }: { rule: Rule }) {
  if (rule.status === "not_applicable") return <>N/A</>;
  if (rule.status === "penalty") return <>−{Math.abs(rule.earned)}</>;
  if (rule.status === "earned") return <CountUp value={rule.earned} format={(value) => `${Math.round(value ?? 0)}/${rule.possible}`} duration={600} />;
  return <>{`${rule.earned}/${rule.possible}`}</>;
}

const RULE_ICON = { earned: Check, missed: X, not_applicable: Minus, penalty: X } as const;

function Breakdown({ assessment, name }: { assessment: Assessment; name: string }) {
  return (
    <div>
      <table className="w-full text-sm">
        <caption className="sr-only">Score breakdown for {name}</caption>
        <tbody>
          {assessment.breakdown.map((rule, index) => {
            const Icon = RULE_ICON[rule.status];
            return (
              <tr key={rule.id} className="fx-rise align-top" style={stagger(index)}>
                <td className="w-6 py-1">
                  <Icon
                    className={cn("mt-0.5 size-3.5", rule.status === "earned" && "text-success", rule.status === "missed" && "text-muted-foreground", rule.status === "penalty" && "text-destructive", rule.status === "not_applicable" && "text-muted-foreground/60")}
                    aria-label={humanize(rule.status)}
                  />
                </td>
                <th scope="row" className={cn("py-1 pr-3 text-left font-normal", rule.status === "not_applicable" && "text-muted-foreground")}>
                  {rule.label}
                  {rule.note && <span className="block text-xs text-muted-foreground">{rule.note}</span>}
                </th>
                <td className={cn("py-1 text-right font-mono text-xs tabular whitespace-nowrap", rule.status === "earned" && "text-success", rule.status === "penalty" && "text-destructive", rule.status !== "earned" && rule.status !== "penalty" && "text-muted-foreground")}>
                  <Points rule={rule} />
                </td>
              </tr>
            );
          })}
        </tbody>
        <tfoot>
          <tr className="border-t">
            <td />
            <th scope="row" className="pt-2 text-left font-medium">
              Source score
            </th>
            <td className="pt-2 text-right font-mono text-xs font-medium tabular whitespace-nowrap">
              <CountUp value={assessment.source_score} format={(value) => `${Math.round(value ?? 0)}/${assessment.source_achievable}`} duration={900} />
            </td>
          </tr>
        </tfoot>
      </table>
      <p className="mt-1 text-right text-xs text-muted-foreground">{assessment.source_percent}% of achievable</p>
      {assessment.signal_reasons.length > 0 && (
        <div className="mt-4">
          <h5 className="text-xs font-medium text-muted-foreground">Signal reasons</h5>
          <ul className="mt-1 list-disc space-y-0.5 pl-5 text-sm">
            {assessment.signal_reasons.map((reason) => (
              <li key={reason}>{reason}</li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

function Transcript({ reference: ref, findings }: { reference: ReferenceDetail; findings: Finding[] }) {
  const [open, setOpen] = useState(false);
  const list = useRef<HTMLOListElement>(null);
  const { target } = useQuoteFocus();
  const quoted = useMemo(() => new Set(findings.filter((finding) => finding.ref_id === ref.ref_id).map((finding) => quoteLine(ref.transcript, finding.quote, finding.t_seconds))), [findings, ref.ref_id, ref.transcript]);

  const [handled, setHandled] = useState<number | null>(null);
  if (target && target.refId === ref.ref_id && target.nonce !== handled) {
    setHandled(target.nonce);
    setOpen(true);
  }

  useEffect(() => {
    if (!target || target.refId !== ref.ref_id || handled !== target.nonce) return;
    const frame = requestAnimationFrame(() => {
      const line = list.current?.querySelector<HTMLElement>(`[data-line="${quoteLine(ref.transcript, target.quote, target.t)}"]`);
      if (!line) return;
      line.scrollIntoView({ block: "center", behavior: prefersReducedMotion() ? "auto" : "smooth" });
      line.classList.remove("fx-flash");
      void line.offsetWidth;
      line.classList.add("fx-flash");
    });
    return () => cancelAnimationFrame(frame);
  }, [target, handled, ref.ref_id, ref.transcript]);

  return (
    <Collapsible className="border-t" open={open} onOpenChange={setOpen}>
      <CollapsibleTrigger className="group flex w-full items-center gap-2 px-5 py-3 text-left text-sm text-muted-foreground transition-colors hover:text-foreground">
        <ChevronRight className="size-4 transition-transform group-data-[state=open]:rotate-90" aria-hidden />
        Transcript ({ref.transcript.length} lines)
      </CollapsibleTrigger>
      <CollapsibleContent>
        <ol ref={list} className="space-y-0.5 px-3 pb-5 text-sm">
          {ref.transcript.map((line, index) => (
            <li key={index} data-line={index} className={cn("grid scroll-mt-24 grid-cols-[3rem_5.5rem_1fr] gap-2 rounded-md px-2 py-1", quoted.has(index) && "bg-teal-soft/60")}>
              <span className="font-mono text-xs leading-5 text-muted-foreground">{clock(line.t_seconds)}</span>
              <span className="font-medium">{line.speaker === "agent" ? "Agent" : "Reference"}</span>
              {line.text.trim() === "[redacted]" ? (
                <span className="text-muted-foreground italic">Redacted</span>
              ) : (
                <span>
                  {line.text}
                  {quoted.has(index) && <span className="sr-only"> (quoted in evidence)</span>}
                </span>
              )}
            </li>
          ))}
        </ol>
      </CollapsibleContent>
    </Collapsible>
  );
}

function SimulatedActions({ reference: ref }: { reference: ReferenceDetail }) {
  const meta = useMeta();
  const scenarios = meta.data?.scenarios ?? [];
  const [scenario, setScenario] = useState(scenarios[0]?.value ?? "");
  const reply = useAction((body: string) => api.referenceReply(ref.ref_id, body));
  const interview = useAction((value: string) => api.interview(ref.ref_id, value));
  return (
    <div className="flex flex-wrap items-center gap-2 border-t bg-muted/40 px-5 py-3 text-sm">
      <span className="mr-1 text-xs font-medium text-muted-foreground">Simulate</span>
      {ref.can_reply && (
        <>
          <Button size="sm" variant="outline" disabled={reply.isPending} onClick={() => reply.mutate("I'm free now")}>
            They are free now
          </Button>
          <Button size="sm" variant="outline" disabled={reply.isPending} onClick={() => reply.mutate("Wednesday at 10:00")}>
            Wednesday at 10:00
          </Button>
        </>
      )}
      {ref.can_interview && scenarios.length > 0 && (
        <>
          <Select value={scenario || scenarios[0].value} onValueChange={setScenario}>
            <SelectTrigger size="sm" className="w-56" aria-label="Interview scenario">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {scenarios.map((item) => (
                <SelectItem key={item.value} value={item.value}>
                  {item.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Button size="sm" disabled={interview.isPending} onClick={() => interview.mutate(scenario || scenarios[0].value)}>
            Run interview
          </Button>
        </>
      )}
    </div>
  );
}
