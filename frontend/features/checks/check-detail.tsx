"use client";

import { motion, useReducedMotion } from "framer-motion";
import { Ban, Check, FileQuestion, RefreshCw } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { EmptyState, ErrorState } from "@/components/empty-state";
import { Panel } from "@/components/panel";
import { Pill, StateBadge } from "@/components/status";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { ApiError, api, type CheckDetail, type Stage } from "@/lib/api";
import { duration, humanize, stateLabel } from "@/lib/format";
import { useAction, useCheck, useMeta } from "@/lib/queries";
import { cn } from "@/lib/utils";

import { AtsUpdates, Evidence, MessageThread } from "./evidence";
import { ReferenceCard } from "./reference-card";

const DANGER_FLAGS = new Set(["identity_mismatch", "wrong_person"]);
const RESCORABLE = new Set(["completed", "needs_review"]);

export function CheckDetailPage({ id }: { id: string }) {
  const { data, error, isPending, refetch } = useCheck(id);
  if (error) {
    if (error instanceof ApiError && error.status === 404) {
      return (
        <EmptyState icon={FileQuestion} title={`No check ${id}`} action={<Button asChild variant="outline"><Link href="/checks">Back to checks</Link></Button>}>
          It may have been made against a different database.
        </EmptyState>
      );
    }
    return <ErrorState error={error} onRetry={() => refetch()} />;
  }
  if (isPending) return <DetailSkeleton />;
  return <CheckDetailBody data={data} />;
}

function CheckDetailBody({ data }: { data: CheckDetail }) {
  const { check, candidate, client } = data;
  const meta = useMeta();
  const simulated = meta.data?.mode === "simulated";
  return (
    <div className="space-y-6">
      <nav aria-label="Breadcrumb" className="text-sm text-muted-foreground">
        <Link href="/checks" className="hover:text-foreground">
          Checks
        </Link>
        <span aria-hidden> / </span>
        <span className="text-foreground">{check.check_id}</span>
      </nav>
      <header className="flex flex-wrap items-start justify-between gap-6">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="text-2xl font-semibold tracking-tight">{candidate.full_name}</h1>
            <StateBadge state={check.state} />
          </div>
          <p className="mt-1.5 text-sm text-muted-foreground">
            {candidate.candidate_id} · {candidate.role} · {client.display_name}
          </p>
          {check.state_reason && <p className="mt-1 text-sm text-muted-foreground">{humanize(check.state_reason)}</p>}
        </div>
        <div className="flex items-center gap-4">
          {!check.terminal && <CancelCheck checkId={check.check_id} name={candidate.full_name} />}
          {RESCORABLE.has(check.state) && <RescoreCheck checkId={check.check_id} />}
          <ResultBlock data={data} />
        </div>
      </header>

      <div className="grid gap-6 lg:grid-cols-3">
        <ScoresCard data={data} />
        <ThisCheck data={data} />
      </div>

      <Panel id="timeline" title="Progress" description="Each stage, with how long the check spent in it.">
        <Timeline stages={data.stages} state={check.state} />
      </Panel>

      {simulated && check.state === "awaiting_references" && <CandidateReply checkId={check.check_id} sample={data.sample_reply} />}

      <section aria-labelledby="references-title" className="space-y-4">
        <h2 id="references-title" className="text-base font-semibold">
          References
        </h2>
        {data.references.length === 0 ? (
          <p className="rounded-xl border border-dashed px-5 py-8 text-center text-sm text-muted-foreground">No references yet. The candidate still has to send them.</p>
        ) : (
          data.references.map((ref) => <ReferenceCard key={ref.ref_id} reference={ref} terminal={check.terminal} windowOpen={data.window_open} />)
        )}
      </section>

      <Evidence findings={data.findings} redactions={data.redactions} unconfirmed={data.unconfirmed_names} references={data.references} />

      <div className="grid gap-6 xl:grid-cols-5">
        <MessageThread messages={data.messages} className="xl:col-span-3" />
        <AtsUpdates updates={data.ats_updates} atsType={client.ats_type} className="xl:col-span-2" />
      </div>
    </div>
  );
}

function ResultBlock({ data }: { data: CheckDetail }) {
  const result = data.check.overall_recommendation;
  const text = result === "clear" ? "Clear" : result === "review" ? "Review" : data.check.terminal ? stateLabel(data.check.state) : "In progress";
  return (
    <div
      className={cn(
        "min-w-36 rounded-xl border px-5 py-3",
        result === "clear" && "border-success/20 bg-success-soft",
        result === "review" && "border-amber/20 bg-amber-soft",
      )}
    >
      <p className="text-xs font-medium text-muted-foreground">Result</p>
      <p className={cn("text-2xl font-semibold tracking-tight", result === "clear" && "text-success", result === "review" && "text-amber", !result && "text-muted-foreground")}>{text}</p>
    </div>
  );
}

function ScoresCard({ data }: { data: CheckDetail }) {
  const { check } = data;
  const assessed = data.references.filter((ref) => ref.assessment);
  const weakest = assessed.reduce<(typeof assessed)[number] | null>((low, ref) => (!low || ref.assessment!.source_percent < low.assessment!.source_percent ? ref : low), null);
  return (
    <Panel id="scores" title="Two scores, kept apart" className="lg:col-span-2">
      <p className="-mt-2 mb-4 text-sm text-muted-foreground">
        Source is how far to trust the references; signal is what they said. The result is Review if any reference is a low source or a concerning signal, otherwise Clear.
      </p>
      <dl className="grid grid-cols-3 gap-px overflow-hidden rounded-lg border bg-border">
        <Score label="Source" value={check.source_confidence ? humanize(check.source_confidence) : "—"} tone={check.source_confidence === "low" ? "amber" : check.source_confidence === "high" ? "success" : undefined}>
          {weakest?.assessment ? `${weakest.assessment.source_percent}% of achievable (${weakest.assessment.source_score} of ${weakest.assessment.source_achievable})` : "Not scored yet"}
        </Score>
        <Score label="Signal" value={check.candidate_signal ? humanize(check.candidate_signal) : "—"} tone={check.candidate_signal === "concerning" ? "danger" : check.candidate_signal === "positive" ? "success" : undefined}>
          {assessed.length > 1 ? "From the weakest reference" : assessed.length ? "From the one scored reference" : "Not scored yet"}
        </Score>
        <Score label="Result" value={check.overall_recommendation ? humanize(check.overall_recommendation) : "—"} tone={check.overall_recommendation === "review" ? "amber" : check.overall_recommendation === "clear" ? "success" : undefined}>
          {check.overall_recommendation ? (check.overall_recommendation === "review" ? "A person should look" : "Nothing to follow up") : "Waiting on the calls"}
        </Score>
      </dl>
      {check.narrative && <p className="mt-4 max-w-prose text-sm leading-relaxed">{check.narrative}</p>}
      {check.reasons.length > 0 && (
        <ul className="mt-3 list-disc space-y-1 pl-5 text-sm text-muted-foreground">
          {check.reasons.map((reason) => (
            <li key={reason}>{reason}</li>
          ))}
        </ul>
      )}
      {check.flags.length > 0 && (
        <div className="mt-3 flex flex-wrap gap-1.5">
          {check.flags.map((flag) => (
            <Pill key={flag} tone={DANGER_FLAGS.has(flag) ? "danger" : "amber"}>
              {humanize(flag)}
            </Pill>
          ))}
        </div>
      )}
    </Panel>
  );
}

function Score({ label, value, tone, children }: { label: string; value: string; tone?: "success" | "amber" | "danger"; children: React.ReactNode }) {
  return (
    <div className="bg-card px-4 py-3">
      <dt className="text-xs font-medium text-muted-foreground">{label}</dt>
      <dd className={cn("mt-0.5 text-xl font-semibold tabular", tone === "success" && "text-success", tone === "amber" && "text-amber", tone === "danger" && "text-destructive")}>{value}</dd>
      <dd className="mt-0.5 text-xs text-muted-foreground">{children}</dd>
    </div>
  );
}

function ThisCheck({ data }: { data: CheckDetail }) {
  const { candidate, client } = data;
  const meta = useMeta();
  const zoneNote = candidate.time_zone_source === "area_code" ? " (from area code, not confirmed)" : candidate.time_zone_source === "candidate" ? " (confirmed by candidate)" : "";
  return (
    <Panel id="this-check" title="This check">
      <dl className="space-y-2.5 text-sm">
        <Row label="Phone">{candidate.phone ?? <span className="text-amber">missing</span>}</Row>
        <Row label="Email">{candidate.email ?? <span className="text-amber">missing</span>}</Row>
        <Row label="Time zone">
          {candidate.time_zone ? `${candidate.time_zone}${zoneNote}` : <span className="text-amber">missing, calls use {data.zone_name}</span>}
        </Row>
        <Row label="Call window">
          {client.call_window} in {data.zone_name}
          <span className={cn("ml-1.5", data.window_open ? "text-success" : "text-muted-foreground")}>· {data.window_open ? "open now" : "closed now"}</span>
        </Row>
      </dl>
      <p className="mt-4 border-t pt-3 text-xs text-muted-foreground">
        Outbound SMS and calls go to {meta.data?.test_phone ?? "the test phone"}. The intended number is kept on each message.
      </p>
    </Panel>
  );
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="min-w-0 [overflow-wrap:anywhere]">{children}</dd>
    </div>
  );
}

export function Timeline({ stages, state }: { stages: Stage[]; state: string }) {
  const reduce = useReducedMotion();
  const offPipeline = !stages.some((stage) => stage.state === state);
  return (
    <div>
      <ol className="grid gap-y-4" style={{ gridTemplateColumns: `repeat(${stages.length}, minmax(0, 1fr))` }} aria-label="Check progress">
        {stages.map((stage, index) => {
          const last = index === stages.length - 1;
          return (
            <li key={stage.state} className="relative flex flex-col items-center text-center" aria-current={stage.status === "current" ? "step" : undefined}>
              {!last && (
                <span aria-hidden className="absolute top-3 left-1/2 h-px w-full bg-border">
                  {stage.status === "done" && (
                    <motion.span
                      className="absolute inset-0 origin-left bg-teal"
                      initial={reduce ? false : { scaleX: 0 }}
                      animate={{ scaleX: 1 }}
                      transition={{ duration: 0.4, delay: index * 0.08, ease: [0.22, 1, 0.36, 1] }}
                    />
                  )}
                </span>
              )}
              <span
                className={cn(
                  "relative z-10 flex size-6 items-center justify-center rounded-full border bg-card",
                  stage.status === "done" && "border-teal bg-teal text-white dark:text-background",
                  stage.status === "current" && "border-teal",
                )}
              >
                {stage.status === "done" && <Check className="size-3.5" strokeWidth={3} aria-hidden />}
                {stage.status === "current" && (
                  <motion.span
                    className="size-2 rounded-full bg-teal"
                    animate={reduce ? undefined : { opacity: [1, 0.35, 1] }}
                    transition={{ duration: 1.8, repeat: Infinity, ease: "easeInOut" }}
                  />
                )}
              </span>
              <span className={cn("mt-2 px-1 text-xs", stage.status === "upcoming" ? "text-muted-foreground" : "font-medium")}>{stateLabel(stage.state)}</span>
              <span className="text-xs text-muted-foreground tabular">
                <span className="sr-only">{stage.status}, </span>
                {stage.status === "upcoming" ? "—" : duration(stage.seconds)}
              </span>
            </li>
          );
        })}
      </ol>
      {offPipeline && (
        <p className="mt-4 text-sm">
          Stopped: <StateBadge state={state} />
        </p>
      )}
    </div>
  );
}

function CancelCheck({ checkId, name }: { checkId: string; name: string }) {
  const cancel = useAction(() => api.cancelCheck(checkId));
  return (
    <AlertDialog>
      <AlertDialogTrigger asChild>
        <Button variant="outline" disabled={cancel.isPending}>
          <Ban aria-hidden /> Cancel check
        </Button>
      </AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>Cancel this check?</AlertDialogTitle>
          <AlertDialogDescription>
            No more messages or calls go out for {name}. The check stays in the list as cancelled. This cannot be undone.
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>Keep it running</AlertDialogCancel>
          <AlertDialogAction variant="destructive" onClick={() => cancel.mutate(undefined)}>
            Cancel check
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}

function RescoreCheck({ checkId }: { checkId: string }) {
  const rescore = useAction(() => api.rescoreCheck(checkId));
  return (
    <AlertDialog>
      <AlertDialogTrigger asChild>
        <Button variant="outline" disabled={rescore.isPending}>
          <RefreshCw aria-hidden /> Re-score from transcript
        </Button>
      </AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>Re-score from the stored transcripts?</AlertDialogTitle>
          <AlertDialogDescription>
            Extraction, scoring and the report run again on the calls already recorded, and the ATS gets the new result. No one is called or texted.
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>Keep the current scores</AlertDialogCancel>
          <AlertDialogAction onClick={() => rescore.mutate(undefined)}>Re-score</AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}

function CandidateReply({ checkId, sample }: { checkId: string; sample: string }) {
  const [body, setBody] = useState("");
  const reply = useAction((input: { body?: string; sample?: boolean }) => api.candidateReply(checkId, input), () => setBody(""));
  return (
    <Panel id="candidate-reply" title="Simulate the candidate's reply" description="Simulated mode only. Paste pipe-separated references, or send a set that meets this client's rules.">
      <Textarea value={body} onChange={(event) => setBody(event.target.value)} rows={4} placeholder={sample} aria-label="Candidate reply" className="font-mono text-xs" />
      <div className="mt-3 flex flex-wrap gap-2">
        <Button disabled={!body.trim() || reply.isPending} onClick={() => reply.mutate({ body })}>
          Record reply
        </Button>
        <Button variant="outline" disabled={reply.isPending} onClick={() => reply.mutate({ sample: true })}>
          Use a valid sample
        </Button>
      </div>
    </Panel>
  );
}

function DetailSkeleton() {
  return (
    <div className="space-y-6" aria-busy="true" aria-label="Loading check">
      <Skeleton className="h-5 w-48" />
      <Skeleton className="h-14 w-80" />
      <div className="grid gap-6 lg:grid-cols-3">
        <Skeleton className="h-56 rounded-xl lg:col-span-2" />
        <Skeleton className="h-56 rounded-xl" />
      </div>
      <Skeleton className="h-28 rounded-xl" />
      <Skeleton className="h-72 rounded-xl" />
    </div>
  );
}
