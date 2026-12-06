import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { OverviewPage } from "@/features/overview/overview-page";

import { EMPTY_OVERVIEW, OVERVIEW } from "../fixtures";
import { mockApi, renderWithProviders } from "../utils";

describe("overview page", () => {
  it("renders the KPIs from the API", async () => {
    mockApi([{ path: "/api/overview", body: OVERVIEW }]);
    renderWithProviders(<OverviewPage />);
    const kpi = (label: string) => screen.getByText(label).closest("div")!;
    expect(within(await screen.findByText("Active checks").then((el) => el.closest("div")!)).getByText("3")).toBeInTheDocument();
    expect(within(kpi("Completed today")).getByText("2")).toBeInTheDocument();
    expect(within(kpi("Avg time to clear")).getByText("1h 30m")).toBeInTheDocument();
    expect(within(kpi("Sent to review")).getByText("50%")).toBeInTheDocument();
    expect(within(kpi("Sent to review")).getByText("1 of 2 results")).toBeInTheDocument();
  });

  it("renders each chart with its data", async () => {
    mockApi([{ path: "/api/overview", body: OVERVIEW }]);
    renderWithProviders(<OverviewPage />);
    expect(await screen.findByRole("img", { name: "Bar chart of checks by state" })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Bar chart of average time in each stage" })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Bar chart of source confidence" })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Bar chart of candidate signal" })).toBeInTheDocument();

    const byState = screen.getByRole("table", { name: "Checks by state" });
    expect(within(byState).getByRole("rowheader", { name: "Awaiting references" }).nextSibling).toHaveTextContent("2");
    expect(within(byState).getByRole("rowheader", { name: "Needs review" }).nextSibling).toHaveTextContent("1");
    const stages = screen.getByRole("table", { name: "Average time in stage" });
    expect(within(stages).getByRole("rowheader", { name: "Awaiting references" }).nextSibling).toHaveTextContent("1h 0m");
    const source = screen.getByRole("table", { name: "Source confidence" });
    expect(within(source).getByRole("rowheader", { name: "Low" }).nextSibling).toHaveTextContent("1");
  });

  it("links checks that need attention", async () => {
    mockApi([{ path: "/api/overview", body: OVERVIEW }]);
    renderWithProviders(<OverviewPage />);
    const link = await screen.findByRole("link", { name: /Taylor Kim/ });
    expect(link).toHaveAttribute("href", "/checks/CHK-REVIEW01");
    expect(link).toHaveTextContent("Missing contact · 2h 0m in stage");
  });

  it("shows an empty state when there are no checks", async () => {
    mockApi([{ path: "/api/overview", body: EMPTY_OVERVIEW }]);
    renderWithProviders(<OverviewPage />);
    expect(await screen.findByText("No checks yet")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Import candidates" })).toHaveAttribute("href", "/candidates");
    expect(screen.queryByRole("img", { name: /Bar chart/ })).not.toBeInTheDocument();
  });

  it("explains a failed load", async () => {
    mockApi([{ path: "/api/overview", status: 500, body: { detail: "database is locked" } }]);
    renderWithProviders(<OverviewPage />);
    expect(await screen.findByRole("alert")).toHaveTextContent("database is locked");
  });
});
