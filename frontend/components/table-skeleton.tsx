import { Skeleton } from "@/components/ui/skeleton";

/** Row-shaped placeholder sized like a real table row, so the page doesn't jump when data lands. */
export function TableSkeleton({ label, rows = 6 }: { label: string; rows?: number }) {
  return (
    <div className="overflow-hidden rounded-xl border bg-card shadow-surface" aria-busy="true" aria-label={label}>
      <div className="h-10 border-b bg-surface-2" />
      {Array.from({ length: rows }, (_, index) => (
        <div key={index} className="flex items-center gap-6 border-b px-5 py-3 last:border-0">
          <div className="w-48 space-y-1.5">
            <Skeleton className="h-3.5 w-32" />
            <Skeleton className="h-3 w-44" />
          </div>
          <Skeleton className="h-3.5 w-24" />
          <Skeleton className="h-6 w-28 rounded-full" />
          <Skeleton className="h-6 w-16 rounded-full" />
          <Skeleton className="ml-auto h-3.5 w-12" />
        </div>
      ))}
    </div>
  );
}
