import type { NetworkModel } from "@/lib/activity";
import { cn } from "@/lib/utils";

import { evidencePosition, LEVEL_VAR, refPosition } from "./layout";

const CX = 200;
const CY = 150;
const SCALE_X = 74;
const SCALE_Z = 34;

/** The 3D orbit seen from slightly above, flattened. Shown for reduced motion, without WebGL, and while the scene loads. */
export function TrustNetworkSvg({ model, className }: { model: NetworkModel; className?: string }) {
  const n = model.refs.length;
  const project = ([x, y, z]: [number, number, number]) => [CX + x * SCALE_X, CY + z * SCALE_Z - y * 40] as const;
  return (
    <svg viewBox="0 0 400 300" className={cn("size-full", className)} aria-hidden fill="none">
      <defs>
        <radialGradient id="tn-core-glow">
          <stop offset="0%" stopColor="var(--teal)" stopOpacity="0.35" />
          <stop offset="100%" stopColor="var(--teal)" stopOpacity="0" />
        </radialGradient>
      </defs>
      <ellipse cx={CX} cy={CY} rx={2.05 * SCALE_X} ry={2.05 * SCALE_Z} stroke="var(--border)" strokeDasharray="2 4" />
      {model.refs.map((ref, i) => {
        const [x, y] = project(refPosition(i, n));
        const color = LEVEL_VAR[ref.level ?? "pending"];
        return (
          <g key={ref.id}>
            <line x1={CX} y1={CY} x2={x} y2={y} stroke="var(--muted-foreground)" strokeOpacity="0.35" />
            {ref.evidence.map((earned, j) => {
              const [ex, , ez] = evidencePosition(j, ref.evidence.length);
              const sx = x + ex * 46;
              const sy = y + ez * 46;
              return (
                <g key={j}>
                  <line x1={x} y1={y} x2={sx} y2={sy} stroke="var(--border)" />
                  <circle cx={sx} cy={sy} r="2.4" fill={earned ? color : "var(--border)"} />
                </g>
              );
            })}
            <circle cx={x} cy={y} r="14" fill={color} fillOpacity="0.14" />
            <circle cx={x} cy={y} r="7" fill={color} />
            {ref.calling && <circle cx={(CX + x) / 2} cy={(CY + y) / 2} r="3" fill="var(--teal)" />}
          </g>
        );
      })}
      <circle cx={CX} cy={CY} r="46" fill="url(#tn-core-glow)" />
      <circle cx={CX} cy={CY} r="15" fill="var(--teal)" />
      <circle cx={CX} cy={CY} r="15" stroke="var(--card)" strokeOpacity="0.6" strokeWidth="2" />
    </svg>
  );
}
