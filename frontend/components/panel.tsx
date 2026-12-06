import type { CSSProperties, ReactNode } from "react";

import { cn } from "@/lib/utils";

/** A titled surface. Pages compose these; they are never nested inside each other. */
export function Panel({ title, description, action, children, className, id, style }: { title?: ReactNode; description?: ReactNode; action?: ReactNode; children: ReactNode; className?: string; id?: string; style?: CSSProperties }) {
  return (
    <section aria-labelledby={title && id ? `${id}-title` : undefined} style={style} className={cn("rounded-xl border bg-card p-5 shadow-surface", className)}>
      {(title || action) && (
        <div className="mb-4 flex items-start justify-between gap-3">
          <div>
            {title && (
              <h2 id={id ? `${id}-title` : undefined} className="text-sm font-semibold">
                {title}
              </h2>
            )}
            {description && <p className="mt-0.5 text-xs text-muted-foreground">{description}</p>}
          </div>
          {action}
        </div>
      )}
      {children}
    </section>
  );
}
