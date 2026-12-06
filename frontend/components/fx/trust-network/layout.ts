import type { Level } from "@/lib/api";

export const ORBIT_RADIUS = 2.05;
export const EVIDENCE_RADIUS = 0.46;

/** Reference i of n on the orbit ring, in the ring's own plane (x, y, z with y up). */
export function refPosition(index: number, count: number): [number, number, number] {
  const angle = -Math.PI / 2 + (index / Math.max(1, count)) * Math.PI * 2 + 0.35;
  const lift = count > 1 ? Math.sin(index * 2.1) * 0.18 : 0;
  return [Math.cos(angle) * ORBIT_RADIUS, lift, Math.sin(angle) * ORBIT_RADIUS];
}

export function evidencePosition(index: number, count: number): [number, number, number] {
  const angle = (index / Math.max(1, count)) * Math.PI * 2;
  return [Math.cos(angle) * EVIDENCE_RADIUS, Math.sin(angle * 2) * 0.06, Math.sin(angle) * EVIDENCE_RADIUS];
}

export interface Palette {
  core: string;
  glow: string;
  high: string;
  medium: string;
  low: string;
  pending: string;
  line: string;
  pulse: string;
  missed: string;
}

export const PALETTES: Record<"light" | "dark", Palette> = {
  light: { core: "#0891b2", glow: "#22d3ee", high: "#059669", medium: "#d97706", low: "#e11d48", pending: "#94a3b8", line: "#64748b", pulse: "#0891b2", missed: "#cbd5e1" },
  dark: { core: "#a5f3fc", glow: "#22d3ee", high: "#34d399", medium: "#fbbf24", low: "#fb7185", pending: "#64748b", line: "#94a3b8", pulse: "#67e8f9", missed: "#334155" },
};

export function levelColor(palette: Palette, level: Level | null): string {
  return level ? palette[level] : palette.pending;
}

/** Theme tokens for the SVG fallback, so it follows the page palette without JavaScript. */
export const LEVEL_VAR: Record<Level | "pending", string> = { high: "var(--success)", medium: "var(--amber)", low: "var(--destructive)", pending: "var(--muted-foreground)" };
