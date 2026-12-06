"use client";

import { useEffect, useRef, useState } from "react";

import { prefersReducedMotion } from "@/components/fx/use-active";

const easeOut = (t: number) => 1 - Math.pow(1 - t, 3);

function canAnimate() {
  return typeof window !== "undefined" && typeof IntersectionObserver !== "undefined" && !prefersReducedMotion();
}

/**
 * A number that counts up the first time it scrolls into view, and eases to new values after that.
 * Without IntersectionObserver or with reduced motion it renders the final value straight away.
 */
export function CountUp({ value, format, duration = 900, className }: { value: number | null; format: (value: number | null) => string; duration?: number; className?: string }) {
  const ref = useRef<HTMLSpanElement>(null);
  const [shown, setShown] = useState<number | null>(() => (value !== null && canAnimate() ? 0 : null));
  const from = useRef(0);
  const seen = useRef(false);
  const frame = useRef(0);

  useEffect(() => {
    if (value === null || !canAnimate()) return;
    const run = () => {
      const start = performance.now();
      const origin = from.current;
      const step = (now: number) => {
        const t = Math.min(1, (now - start) / duration);
        const current = origin + (value - origin) * easeOut(t);
        setShown(t < 1 ? current : null);
        if (t < 1) frame.current = requestAnimationFrame(step);
        else from.current = value;
      };
      cancelAnimationFrame(frame.current);
      frame.current = requestAnimationFrame(step);
    };
    if (seen.current) {
      run();
      return () => cancelAnimationFrame(frame.current);
    }
    const element = ref.current;
    if (!element) return;
    const observer = new IntersectionObserver(([entry]) => {
      if (!entry.isIntersecting) return;
      seen.current = true;
      observer.disconnect();
      run();
    });
    observer.observe(element);
    return () => {
      observer.disconnect();
      cancelAnimationFrame(frame.current);
    };
  }, [value, duration]);

  return (
    <span ref={ref} className={className}>
      {format(shown === null || value === null ? value : shown)}
    </span>
  );
}
