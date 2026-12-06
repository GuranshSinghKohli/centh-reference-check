/** A check mark; inside an `.fx-reveal` parent its stroke draws itself in. */
export function DrawnCheck({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" aria-hidden className={className}>
      <path className="fx-draw" pathLength={1} d="M5 12.5l4.5 4.5L19 7.5" stroke="currentColor" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

const SEEN_PREFIX = "centh:result-revealed:";

/** True the first time this check's result is revealed in this browser session. */
export function claimReveal(checkId: string): boolean {
  try {
    const key = SEEN_PREFIX + checkId;
    if (sessionStorage.getItem(key)) return false;
    sessionStorage.setItem(key, "1");
    return true;
  } catch {
    return false;
  }
}
