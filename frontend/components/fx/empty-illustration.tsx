import type { LucideIcon } from "lucide-react";

/** Two stacked record sheets with the page's icon in a badge; drawn in theme tokens so it works in both themes. */
export function EmptyIllustration({ icon: Icon }: { icon: LucideIcon }) {
  return (
    <div aria-hidden className="relative h-[84px] w-[112px]">
      <svg viewBox="0 0 112 84" className="absolute inset-0 size-full" fill="none">
        <g fill="var(--dot)">
          {[10, 22, 34, 46, 58, 70].map((y) =>
            [6, 18, 94, 106].map((x) => <circle key={`${x}-${y}`} cx={x} cy={y} r="1" />),
          )}
        </g>
        <rect x="30" y="8" width="52" height="64" rx="7" transform="rotate(-6 56 40)" fill="var(--surface-2)" stroke="var(--border)" />
        <rect x="28" y="12" width="56" height="66" rx="7" fill="var(--card)" stroke="var(--input)" />
        <rect x="37" y="23" width="22" height="4" rx="2" fill="var(--muted-foreground)" opacity="0.45" />
        <rect x="37" y="34" width="38" height="3" rx="1.5" fill="var(--border)" />
        <rect x="37" y="42" width="32" height="3" rx="1.5" fill="var(--border)" />
        <rect x="37" y="50" width="26" height="3" rx="1.5" fill="var(--border)" />
      </svg>
      <span className="absolute right-3 bottom-0 grid size-8 place-items-center rounded-full border border-teal/20 bg-teal-soft text-teal shadow-surface">
        <Icon className="size-4" />
      </span>
    </div>
  );
}
