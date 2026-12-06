import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { AppShell } from "@/components/app-shell";

import { META, mockApi, renderWithProviders } from "../utils";

describe("app shell", () => {
  it("renders the navigation and the messaging mode from the API", async () => {
    mockApi([{ path: "/api/meta", body: META }]);
    renderWithProviders(
      <AppShell>
        <p>Page body</p>
      </AppShell>,
    );
    for (const label of ["Overview", "Checks", "Candidates", "Clients", "Mock ATS"]) {
      expect(screen.getAllByRole("link", { name: label }).length).toBeGreaterThan(0);
    }
    expect(await screen.findByText("Simulated mode")).toBeInTheDocument();
    expect(screen.getByText("Page body")).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "Overview" })[0]).toHaveAttribute("aria-current", "page");
  });

  it("says so when the backend is unreachable", async () => {
    mockApi([]);
    renderWithProviders(
      <AppShell>
        <p>Page body</p>
      </AppShell>,
    );
    expect(await screen.findByText("Backend unreachable")).toBeInTheDocument();
  });
});
