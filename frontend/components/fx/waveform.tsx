import { cn } from "@/lib/utils";

const BARS = [0.45, 0.9, 0.6, 1, 0.5];

/** A tiny animated audio level meter; bars rest at fixed heights under reduced motion. */
export function Waveform({ className }: { className?: string }) {
  return (
    <span aria-hidden className={cn("inline-flex h-3 items-center gap-[2px]", className)}>
      {BARS.map((height, i) => (
        <span key={i} className="fx-wave w-[2px] rounded-full bg-current" style={{ height: `${height * 100}%`, animationDelay: `${i * -0.18}s` }} />
      ))}
    </span>
  );
}
