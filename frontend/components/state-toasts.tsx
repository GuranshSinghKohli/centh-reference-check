"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef } from "react";
import { toast } from "sonner";

import type { CheckRow } from "@/lib/api";
import { stateLabel } from "@/lib/format";
import { useChecks } from "@/lib/queries";

export type Transition = { checkId: string; name: string; from: string; to: string };

/** State changes between two polls. A check seen for the first time is not a transition. */
export function stateTransitions(previous: ReadonlyMap<string, string>, rows: CheckRow[]): Transition[] {
  return rows.flatMap((row) => {
    const from = previous.get(row.check_id);
    return from && from !== row.state ? [{ checkId: row.check_id, name: row.candidate_name, from, to: row.state }] : [];
  });
}

/** Toasts once when a check changes state between polls; the first load only records the baseline. */
export function StateToasts() {
  const checks = useChecks({});
  const router = useRouter();
  const seen = useRef<Map<string, string> | null>(null);

  useEffect(() => {
    const rows = checks.data;
    if (!rows) return;
    const previous = seen.current;
    seen.current = new Map(rows.map((row) => [row.check_id, row.state]));
    if (!previous) return;
    for (const change of stateTransitions(previous, rows)) {
      toast(`${change.checkId} moved to ${stateLabel(change.to)}`, {
        id: `${change.checkId}:${change.to}`,
        description: change.name,
        action: { label: "Open", onClick: () => router.push(`/checks/${change.checkId}`) },
      });
    }
  }, [checks.data, router]);

  return null;
}
