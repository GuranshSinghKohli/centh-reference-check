"use client";

import { useRef, type CSSProperties, type ReactNode } from "react";

import { cn } from "@/lib/utils";

const MAX_DEG = 6;

/** A surface that leans a few degrees toward the pointer. CSS turns the lean off under reduced motion. */
export function TiltCard({ children, className, style }: { children: ReactNode; className?: string; style?: CSSProperties }) {
  const ref = useRef<HTMLDivElement>(null);
  const lean = (event: React.PointerEvent) => {
    const element = ref.current;
    if (!element || event.pointerType !== "mouse") return;
    const box = element.getBoundingClientRect();
    const x = (event.clientX - box.left) / box.width - 0.5;
    const y = (event.clientY - box.top) / box.height - 0.5;
    element.style.setProperty("--ry", `${(x * 2 * MAX_DEG).toFixed(2)}deg`);
    element.style.setProperty("--rx", `${(-y * 2 * MAX_DEG).toFixed(2)}deg`);
  };
  const reset = () => {
    ref.current?.style.setProperty("--rx", "0deg");
    ref.current?.style.setProperty("--ry", "0deg");
  };
  return (
    <div ref={ref} onPointerMove={lean} onPointerLeave={reset} className={cn("fx-tilt", className)} style={style}>
      {children}
    </div>
  );
}
