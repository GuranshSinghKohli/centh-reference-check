"use client";

import { motion, useReducedMotion } from "framer-motion";
import type { ReactNode } from "react";

const START = 150;
const SWEEP = 240;
const GAP = 7;

function polar(cx: number, cy: number, r: number, deg: number) {
  const rad = (deg * Math.PI) / 180;
  return [cx + r * Math.cos(rad), cy + r * Math.sin(rad)] as const;
}

function arc(from: number, to: number, r = 40) {
  const [x1, y1] = polar(50, 50, r, from);
  const [x2, y2] = polar(50, 50, r, to);
  return `M ${x1.toFixed(2)} ${y1.toFixed(2)} A ${r} ${r} 0 ${to - from > 180 ? 1 : 0} 1 ${x2.toFixed(2)} ${y2.toFixed(2)}`;
}

/**
 * A 240° dial. `fraction` fills a continuous arc; with `segments`, the arc splits into that many
 * steps and the first `filled` light up. The arc draws in on mount unless motion is reduced.
 */
export function RadialGauge({ label, color, fraction, segments, filled = 0, children }: { label: string; color: string; fraction?: number; segments?: number; filled?: number; children?: ReactNode }) {
  const reduce = useReducedMotion();
  const parts = segments
    ? Array.from({ length: segments }, (_, i) => {
        const step = SWEEP / segments;
        return { d: arc(START + i * step + (i ? GAP / 2 : 0), START + (i + 1) * step - (i < segments - 1 ? GAP / 2 : 0)), on: i < filled, delay: i * 0.12 };
      })
    : null;
  return (
    <div className="relative mx-auto size-24 shrink-0">
      <svg viewBox="0 0 100 100" className="size-full" role="img" aria-label={label}>
        {parts ? (
          parts.map((part, i) => (
            <g key={i}>
              <path d={part.d} stroke="var(--muted)" strokeWidth="7" strokeLinecap="round" fill="none" />
              {part.on && (
                <motion.path
                  d={part.d}
                  stroke={color}
                  strokeWidth="7"
                  strokeLinecap="round"
                  fill="none"
                  initial={reduce ? false : { pathLength: 0 }}
                  animate={{ pathLength: 1 }}
                  transition={{ duration: 0.45, delay: 0.15 + part.delay, ease: [0.16, 1, 0.3, 1] }}
                />
              )}
            </g>
          ))
        ) : (
          <>
            <path d={arc(START, START + SWEEP)} stroke="var(--muted)" strokeWidth="7" strokeLinecap="round" fill="none" />
            {(fraction ?? 0) > 0 && (
              <motion.path
                d={arc(START, START + SWEEP)}
                stroke={color}
                strokeWidth="7"
                strokeLinecap="round"
                fill="none"
                initial={reduce ? false : { pathLength: 0 }}
                animate={{ pathLength: Math.min(1, fraction ?? 0) }}
                transition={{ duration: 0.9, delay: 0.15, ease: [0.16, 1, 0.3, 1] }}
              />
            )}
          </>
        )}
      </svg>
      <div className="absolute inset-0 flex flex-col items-center justify-center pt-1">{children}</div>
    </div>
  );
}
