import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

import { EmptyIllustration } from "@/components/fx/empty-illustration";

export function EmptyState({ icon, title, children, action }: { icon: LucideIcon; title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="fx-rise flex flex-col items-center rounded-xl border border-dashed bg-card/60 px-6 py-12 text-center">
      <EmptyIllustration icon={icon} />
      <h2 className="mt-5 text-base font-medium">{title}</h2>
      {children && <p className="mt-1 max-w-md text-sm text-muted-foreground">{children}</p>}
      {action && <div className="mt-5">{action}</div>}
    </div>
  );
}

export function ErrorState({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const message = error instanceof Error ? error.message : "Something went wrong.";
  return (
    <div role="alert" className="rounded-xl border border-destructive/30 bg-danger-soft px-5 py-4 text-sm">
      <p className="font-medium text-destructive">Could not load this page</p>
      <p className="mt-1 text-foreground/80">{message}</p>
      {onRetry && (
        <button type="button" onClick={onRetry} className="mt-3 text-sm font-medium underline">
          Try again
        </button>
      )}
    </div>
  );
}
