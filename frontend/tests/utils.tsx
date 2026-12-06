import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactElement } from "react";
import { vi } from "vitest";

import { Toaster } from "@/components/ui/sonner";
import { TooltipProvider } from "@/components/ui/tooltip";
import type { Meta } from "@/lib/api";

export const META: Meta = {
  mode: "simulated",
  test_phone: "+15555550199",
  mock_ats_url: "http://127.0.0.1:8001",
  desk_url: "http://127.0.0.1:8000",
  pipeline: ["awaiting_references", "contacting_references", "scheduled", "interviewing", "reporting", "completed"],
  scenarios: [{ value: "strong", label: "Strong corroboration" }],
};

type Route = { method?: string; path: string | RegExp; status?: number; body: unknown };

/** Answers fetch calls from a route table. Unmatched calls fail the test loudly. */
export function mockApi(routes: Route[]) {
  const calls: { method: string; path: string; body?: unknown }[] = [];
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input));
    const method = (init?.method || "GET").toUpperCase();
    const path = url.pathname + url.search;
    calls.push({ method, path, body: init?.body ? JSON.parse(String(init.body)) : undefined });
    const route = routes.find(
      (item) => (item.method || "GET") === method && (typeof item.path === "string" ? item.path === path || item.path === url.pathname : item.path.test(path)),
    );
    if (!route) throw new Error(`Unmocked ${method} ${path}`);
    return new Response(JSON.stringify(route.body), { status: route.status ?? 200, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetchMock);
  return { calls, fetchMock };
}

export function renderWithProviders(ui: ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, refetchInterval: false } } });
  return render(
    <QueryClientProvider client={client}>
      <TooltipProvider>
        {ui}
        <Toaster />
      </TooltipProvider>
    </QueryClientProvider>,
  );
}
