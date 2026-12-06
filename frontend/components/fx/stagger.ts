import type { CSSProperties } from "react";

const MAX_STEPS = 10;

/** Inline style for an `.fx-rise` item; the delay stops growing after MAX_STEPS so long lists settle quickly. */
export function stagger(index: number): CSSProperties {
  return { "--fx-i": Math.min(index, MAX_STEPS) } as CSSProperties;
}
