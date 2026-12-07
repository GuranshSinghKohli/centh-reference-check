"use client";

import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";

import type { Finding, TranscriptLine } from "@/lib/api";

export interface QuoteTarget {
  refId: string;
  quote: string;
  t: number;
  /** Changes on every request, so asking for the same quote twice flashes it again. */
  nonce: number;
}

type Quoted = Pick<Finding, "ref_id" | "quote" | "t_seconds">;

const QuoteFocus = createContext<{ target: QuoteTarget | null; focus: (finding: Quoted) => void }>({ target: null, focus: () => {} });

export function QuoteFocusProvider({ children }: { children: ReactNode }) {
  const [target, setTarget] = useState<QuoteTarget | null>(null);
  const focus = useCallback((finding: Quoted) => {
    if (finding.ref_id) setTarget({ refId: finding.ref_id, quote: finding.quote, t: finding.t_seconds, nonce: Date.now() });
  }, []);
  const value = useMemo(() => ({ target, focus }), [target, focus]);
  return <QuoteFocus.Provider value={value}>{children}</QuoteFocus.Provider>;
}

export const useQuoteFocus = () => useContext(QuoteFocus);

const normalize = (text: string) =>
  text
    .toLowerCase()
    .replace(/[^a-z0-9 ]+/g, " ")
    .replace(/\s+/g, " ")
    .trim();

/** The transcript line a quote came from: the reference line containing it, else the line nearest its timestamp. */
export function quoteLine(lines: TranscriptLine[], quote: string, t: number): number {
  const wanted = normalize(quote);
  const exact = lines.findIndex((line) => {
    const text = normalize(line.text);
    return line.speaker !== "agent" && !!wanted && (text.includes(wanted) || (text.length > 12 && wanted.includes(text)));
  });
  if (exact >= 0) return exact;
  let best = -1;
  let distance = Infinity;
  lines.forEach((line, index) => {
    const gap = Math.abs(line.t_seconds - t);
    if (line.speaker !== "agent" && gap < distance) {
      best = index;
      distance = gap;
    }
  });
  return best;
}
