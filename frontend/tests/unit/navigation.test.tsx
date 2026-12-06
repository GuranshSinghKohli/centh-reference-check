import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { CommandPalette } from "@/components/command-palette";
import { StateToasts, stateTransitions } from "@/components/state-toasts";
import { Toaster } from "@/components/ui/sonner";
import type { CheckRow } from "@/lib/api";

import { CANDIDATES, CHECK_ROWS, CLIENTS } from "../fixtures";
import { META, mockApi, renderWithProviders } from "../utils";

/** Lets React Query hand its latest result to components before the next step. */
const settle = () => act(() => new Promise((resolve) => setTimeout(resolve, 20)));

const moved = (state: string): CheckRow[] => CHECK_ROWS.map((row, index) => (index === 1 ? { ...row, state } : row));

describe("state change toasts", () => {
  it("reports only checks whose state changed since the last poll", () => {
    const previous = new Map(CHECK_ROWS.map((row) => [row.check_id, row.state]));
    expect(stateTransitions(previous, CHECK_ROWS)).toEqual([]);
    expect(stateTransitions(previous, moved("scheduled"))).toEqual([{ checkId: "CHK-STUCK001", name: "Marcus Reed", from: "awaiting_references", to: "scheduled" }]);
    expect(stateTransitions(new Map(), CHECK_ROWS)).toEqual([]);
  });

  it("stays quiet on the first load, then toasts once per transition", async () => {
    const route = { path: "/api/checks", body: CHECK_ROWS };
    mockApi([route]);
    const client = new QueryClient({ defaultOptions: { queries: { retry: false, refetchInterval: false } } });
    render(
      <QueryClientProvider client={client}>
        <StateToasts />
        <Toaster />
      </QueryClientProvider>,
    );
    await settle();
    expect(screen.queryByText(/moved to/)).not.toBeInTheDocument();

    route.body = moved("scheduled");
    await act(() => client.refetchQueries());
    await settle();
    expect(await screen.findByText("CHK-STUCK001 moved to Scheduled")).toBeInTheDocument();

    await act(() => client.refetchQueries());
    await settle();
    expect(screen.getAllByText("CHK-STUCK001 moved to Scheduled")).toHaveLength(1);
  });
});

describe("command palette", () => {
  function setup() {
    mockApi([
      { path: "/api/meta", body: META },
      { path: "/api/checks", body: CHECK_ROWS },
      { path: "/api/candidates", body: CANDIDATES },
      { path: "/api/clients", body: CLIENTS },
    ]);
    return renderWithProviders(<CommandPalette />);
  }

  it("opens with Cmd+K and finds checks, candidates and clients by name or ID", async () => {
    const user = userEvent.setup();
    setup();
    await user.keyboard("{Meta>}k{/Meta}");
    const dialog = await screen.findByRole("dialog");
    for (const action of ["Start new check", "Open mock ATS", "Toggle theme"]) {
      expect(within(dialog).getByRole("option", { name: new RegExp(action) })).toBeInTheDocument();
    }

    await user.type(within(dialog).getByRole("combobox"), "CHK-STUCK001");
    expect(await within(dialog).findByRole("option", { name: /Marcus Reed/ })).toBeInTheDocument();
    expect(within(dialog).queryByRole("option", { name: /Start new check/ })).not.toBeInTheDocument();

    await user.clear(within(dialog).getByRole("combobox"));
    await user.type(within(dialog).getByRole("combobox"), "Metro Health");
    expect(await within(dialog).findByRole("option", { name: /Metro Health VMS/ })).toBeInTheDocument();
  });

  it("opens from the header button and closes when an item is chosen", async () => {
    const user = userEvent.setup();
    setup();
    await user.click(screen.getByRole("button", { name: "Search checks, candidates and clients" }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("option", { name: /Start new check/ }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});
