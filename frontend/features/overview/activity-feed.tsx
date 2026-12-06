"use client";

import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import Link from "next/link";

import { Panel } from "@/components/panel";
import { stagger } from "@/components/fx/stagger";
import type { ActivityItem } from "@/lib/activity";
import { ago } from "@/lib/format";

export function ActivityFeed({ items, loading, index }: { items: ActivityItem[]; loading: boolean; index: number }) {
  const reduce = useReducedMotion();
  return (
    <Panel
      id="activity"
      title="Live activity"
      description="The latest texts, calls and state changes."
      className="fx-rise"
      style={stagger(index)}
      action={
        <span className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <span aria-hidden className="fx-live-dot size-1.5 rounded-full bg-teal" />
          Live
        </span>
      }
    >
      {items.length === 0 ? (
        <p className="py-8 text-center text-sm text-muted-foreground">{loading ? "Loading activity…" : "No activity yet."}</p>
      ) : (
        <ol className="-mx-2" aria-live="polite" aria-label="Recent activity">
          <AnimatePresence initial={false}>
            {items.map((item) => (
              <motion.li
                key={item.key}
                layout={!reduce}
                initial={reduce ? false : { opacity: 0, y: -10 }}
                animate={{ opacity: 1, y: 0 }}
                exit={reduce ? { opacity: 0, transition: { duration: 0 } } : { opacity: 0, transition: { duration: 0.15 } }}
                transition={{ duration: 0.28, ease: [0.16, 1, 0.3, 1] }}
              >
                <Link href={`/checks/${item.checkId}`} className="flex items-baseline gap-2 rounded-md px-2 py-2 text-sm transition-colors hover:bg-muted/60">
                  <span className="min-w-0 flex-1 truncate">
                    <span className="font-medium">{item.who}</span>
                    <span className="text-muted-foreground"> · {item.what}</span>
                  </span>
                  <time dateTime={item.at} className="shrink-0 text-xs text-muted-foreground">
                    {ago(item.at)}
                  </time>
                </Link>
              </motion.li>
            ))}
          </AnimatePresence>
        </ol>
      )}
    </Panel>
  );
}
