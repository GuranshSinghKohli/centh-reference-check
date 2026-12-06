"use client";

import { Building2, ExternalLink, LayoutDashboard, ListChecks, Moon, Sun, Users } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useTheme } from "next-themes";
import { useSyncExternalStore, type ReactNode } from "react";

import { CommandPalette } from "@/components/command-palette";
import { AmbientBackdrop } from "@/components/fx/ambient-backdrop";
import { Button } from "@/components/ui/button";
import { StateToasts } from "@/components/state-toasts";
import { Skeleton } from "@/components/ui/skeleton";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { useMeta } from "@/lib/queries";
import { cn } from "@/lib/utils";

const NAV = [
  { href: "/", label: "Overview", icon: LayoutDashboard },
  { href: "/checks", label: "Checks", icon: ListChecks },
  { href: "/candidates", label: "Candidates", icon: Users },
  { href: "/clients", label: "Clients", icon: Building2 },
];

function isActive(pathname: string, href: string) {
  return href === "/" ? pathname === "/" : pathname === href || pathname.startsWith(`${href}/`);
}

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname() || "/";
  const meta = useMeta();
  return (
    <div className="relative isolate flex min-h-screen">
      <AmbientBackdrop />
      <StateToasts />
      <aside className="sticky top-0 z-10 hidden h-screen w-60 shrink-0 flex-col border-r border-sidebar-border bg-sidebar px-3 py-5 md:flex">
        <Link href="/" className="mb-8 flex items-baseline gap-2 px-3">
          <span className="text-lg font-semibold tracking-tight text-foreground">Centh</span>
          <span className="text-sm text-muted-foreground">Reference checks</span>
        </Link>
        <nav aria-label="Main" className="flex flex-col gap-0.5">
          {NAV.map(({ href, label, icon: Icon }) => {
            const active = isActive(pathname, href);
            return (
              <Link
                key={href}
                href={href}
                aria-current={active ? "page" : undefined}
                className={cn(
                  "flex items-center gap-3 rounded-md border px-3 py-2 text-sm transition-colors duration-150",
                  active ? "border-border bg-card font-medium text-sidebar-accent-foreground shadow-surface" : "border-transparent text-sidebar-foreground hover:bg-sidebar-accent/60",
                )}
              >
                <Icon className={cn("size-4", active ? "text-teal" : "text-muted-foreground")} aria-hidden />
                {label}
              </Link>
            );
          })}
          <a
            href={meta.data?.mock_ats_url ?? "http://127.0.0.1:8001"}
            target="_blank"
            rel="noreferrer"
            className="mt-4 flex items-center gap-3 rounded-md border border-transparent px-3 py-2 text-sm text-sidebar-foreground transition-colors hover:bg-sidebar-accent/60"
          >
            <ExternalLink className="size-4 text-muted-foreground" aria-hidden />
            Mock ATS
          </a>
        </nav>
        <div className="mt-auto px-3 text-xs leading-relaxed text-muted-foreground">
          Every SMS and call goes to the test phone{meta.data ? ` ${meta.data.test_phone}` : ""}.
          <a href={meta.data?.desk_url ?? "http://127.0.0.1:8000"} className="mt-2 block underline hover:text-foreground">
            Classic desk
          </a>
        </div>
      </aside>
      <div className="relative z-10 flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 flex h-14 items-center gap-3 border-b bg-background/80 px-4 backdrop-blur-md md:px-8">
          <nav aria-label="Main" className="-mx-1 flex min-w-0 gap-1 overflow-x-auto px-1 md:hidden">
            {NAV.map(({ href, label }) => (
              <Link key={href} href={href} aria-current={isActive(pathname, href) ? "page" : undefined} className={cn("rounded-md px-2 py-1 text-sm", isActive(pathname, href) ? "bg-secondary font-medium" : "text-muted-foreground")}>
                {label}
              </Link>
            ))}
          </nav>
          <div className="ml-auto flex shrink-0 items-center gap-2">
            <CommandPalette />
            <div className="hidden sm:block">
              <ModeBadge />
            </div>
            <ThemeToggle />
          </div>
        </header>
        <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-8 md:px-8">{children}</main>
      </div>
    </div>
  );
}

export function ModeBadge() {
  const meta = useMeta();
  if (meta.isError) {
    return (
      <span role="status" className="inline-flex h-7 items-center gap-1.5 rounded-full border border-destructive/30 bg-danger-soft px-3 text-xs font-medium text-destructive">
        Backend unreachable
      </span>
    );
  }
  if (!meta.data) return <Skeleton className="h-7 w-28 rounded-full" aria-hidden />;
  const live = meta.data.mode === "live";
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <span
          role="status"
          tabIndex={0}
          className={cn(
            "inline-flex h-7 items-center gap-1.5 rounded-full border px-3 text-xs font-medium",
            live ? "border-transparent bg-teal-soft text-teal" : "border-border text-muted-foreground",
          )}
        >
          <span aria-hidden className={cn("size-1.5 rounded-full", live ? "bg-teal" : "bg-muted-foreground/60")} />
          {live ? "Live mode" : "Simulated mode"}
        </span>
      </TooltipTrigger>
      <TooltipContent>
        {live ? `Twilio and Vapi are live. Everything rings ${meta.data.test_phone}.` : "SMS and calls are stored locally; nothing is sent."}
      </TooltipContent>
    </Tooltip>
  );
}

export function ThemeToggle() {
  const { resolvedTheme, setTheme } = useTheme();
  // The theme is only known in the browser; render the server's icon until hydration.
  const mounted = useSyncExternalStore(
    () => () => {},
    () => true,
    () => false,
  );
  const dark = mounted && resolvedTheme === "dark";
  return (
    <Button variant="ghost" size="icon" aria-label={dark ? "Switch to light theme" : "Switch to dark theme"} onClick={() => setTheme(dark ? "light" : "dark")}>
      {dark ? <Sun className="size-4" /> : <Moon className="size-4" />}
    </Button>
  );
}
