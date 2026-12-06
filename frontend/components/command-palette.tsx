"use client";

import { useQuery } from "@tanstack/react-query";
import { Building2, ExternalLink, FileSearch, LayoutDashboard, ListChecks, Plus, Search, SunMoon, Users } from "lucide-react";
import { usePathname, useRouter } from "next/navigation";
import { useTheme } from "next-themes";
import { useEffect, useState } from "react";

import { StateBadge } from "@/components/status";
import { Command, CommandDialog, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList, CommandSeparator, CommandShortcut } from "@/components/ui/command";
import { api } from "@/lib/api";
import { keys, useChecks, useMeta } from "@/lib/queries";

const PAGES = [
  { href: "/", label: "Overview", icon: LayoutDashboard },
  { href: "/checks", label: "Checks", icon: ListChecks },
  { href: "/candidates", label: "Candidates", icon: Users },
  { href: "/clients", label: "Clients", icon: Building2 },
];

export function CommandPalette() {
  const [open, setOpen] = useState(false);
  const router = useRouter();
  const pathname = usePathname();
  const meta = useMeta();
  const { resolvedTheme, setTheme } = useTheme();
  const checks = useChecks({});
  const candidates = useQuery({ queryKey: keys.candidates, queryFn: api.candidates, enabled: open });
  const clients = useQuery({ queryKey: keys.clients, queryFn: api.clients, enabled: open, staleTime: 10_000 });

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key.toLowerCase() === "k" && (event.metaKey || event.ctrlKey)) {
        event.preventDefault();
        setOpen((value) => !value);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const run = (action: () => void) => {
    setOpen(false);
    action();
  };
  const anchor = (path: string, id: string) => {
    if (pathname !== path) return router.push(`${path}#${id}`);
    window.history.pushState(null, "", `#${id}`);
    window.dispatchEvent(new HashChangeEvent("hashchange"));
  };

  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        aria-label="Search checks, candidates and clients"
        aria-keyshortcuts="Meta+K Control+K"
        className="inline-flex h-8 items-center gap-2 rounded-md border bg-card px-2.5 text-sm text-muted-foreground shadow-surface transition-colors hover:border-foreground/20 hover:text-foreground"
      >
        <Search className="size-4" aria-hidden />
        <span className="hidden lg:inline">Search</span>
        <kbd className="hidden rounded border bg-muted px-1.5 font-mono text-[0.7rem] lg:inline">⌘K</kbd>
      </button>
      <CommandDialog className="sm:max-w-xl" open={open} onOpenChange={setOpen} title="Command palette" description="Jump to a check, candidate or client, or run an action.">
        <Command>
          <CommandInput placeholder="Search by name or ID…" />
          <CommandList className="max-h-96">
            <CommandEmpty>Nothing matches.</CommandEmpty>
            <CommandGroup heading="Actions">
              <CommandItem value="Start new check" onSelect={() => run(() => router.push("/candidates"))}>
                <Plus aria-hidden />
                Start new check
              </CommandItem>
              <CommandItem value="Open mock ATS" onSelect={() => run(() => window.open(meta.data?.mock_ats_url ?? "http://127.0.0.1:8001", "_blank", "noopener"))}>
                <ExternalLink aria-hidden />
                Open mock ATS
              </CommandItem>
              <CommandItem value="Toggle theme" onSelect={() => run(() => setTheme(resolvedTheme === "dark" ? "light" : "dark"))}>
                <SunMoon aria-hidden />
                Toggle theme
                <CommandShortcut>{resolvedTheme === "dark" ? "Light" : "Dark"}</CommandShortcut>
              </CommandItem>
            </CommandGroup>
            <CommandGroup heading="Pages">
              {PAGES.map(({ href, label, icon: Icon }) => (
                <CommandItem key={href} value={`Go to ${label}`} onSelect={() => run(() => router.push(href))}>
                  <Icon aria-hidden />
                  {label}
                </CommandItem>
              ))}
            </CommandGroup>
            {!!checks.data?.length && (
              <>
                <CommandSeparator />
                <CommandGroup heading="Checks">
                  {checks.data.map((row) => (
                    <CommandItem key={row.check_id} value={`${row.check_id} ${row.candidate_name} ${row.candidate_id} ${row.client_name}`} onSelect={() => run(() => router.push(`/checks/${row.check_id}`))}>
                      <FileSearch aria-hidden />
                      <span className="truncate">{row.candidate_name}</span>
                      <span className="font-mono text-xs whitespace-nowrap text-muted-foreground">{row.check_id}</span>
                      <span className="ml-auto">
                        <StateBadge state={row.state} />
                      </span>
                    </CommandItem>
                  ))}
                </CommandGroup>
              </>
            )}
            {!!candidates.data?.length && (
              <CommandGroup heading="Candidates">
                {candidates.data.map((row) => (
                  <CommandItem key={row.candidate_id} value={`${row.full_name} ${row.candidate_id}`} onSelect={() => run(() => anchor("/candidates", row.candidate_id))}>
                    <Users aria-hidden />
                    <span className="truncate">{row.full_name}</span>
                    <span className="font-mono text-xs whitespace-nowrap text-muted-foreground">{row.candidate_id}</span>
                  </CommandItem>
                ))}
              </CommandGroup>
            )}
            {!!clients.data?.length && (
              <CommandGroup heading="Clients">
                {clients.data.map((row) => (
                  <CommandItem key={row.client_id} value={`${row.display_name} ${row.client_id}`} onSelect={() => run(() => anchor("/clients", row.client_id))}>
                    <Building2 aria-hidden />
                    <span className="truncate">{row.display_name}</span>
                    <span className="font-mono text-xs whitespace-nowrap text-muted-foreground">{row.client_id}</span>
                  </CommandItem>
                ))}
              </CommandGroup>
            )}
          </CommandList>
        </Command>
      </CommandDialog>
    </>
  );
}
