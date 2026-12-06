import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { ChecksPage } from "@/features/checks/checks-page";

import { CHECK_ROWS } from "../fixtures";
import { mockApi, renderWithProviders } from "../utils";

const CLIENTS = [{ client_id: "sunrise_staffing", display_name: "Sunrise Staffing" }];

describe("checks list", () => {
  it("lists checks with badges, each linking to its detail page", async () => {
    mockApi([{ path: "/api/checks", body: CHECK_ROWS }, { path: "/api/clients", body: CLIENTS }]);
    renderWithProviders(<ChecksPage />);
    expect(await screen.findByRole("link", { name: "Priya Shah" })).toHaveAttribute("href", "/checks/CHK-04C6DDCE");
    expect(screen.getByRole("link", { name: "Marcus Reed" })).toHaveAttribute("href", "/checks/CHK-STUCK001");
    const priya = screen.getByRole("link", { name: "Priya Shah" }).closest("tr")!;
    expect(within(priya).getByText("Completed")).toBeInTheDocument();
    expect(within(priya).getByText("Review")).toBeInTheDocument();
    const marcus = screen.getByRole("link", { name: "Marcus Reed" }).closest("tr")!;
    expect(within(marcus).getByText("Stuck")).toBeInTheDocument();
    expect(within(marcus).getByText("Pending")).toBeInTheDocument();
    expect(screen.getByText("2 checks")).toBeInTheDocument();
  });

  it("sends the search to the API", async () => {
    const user = userEvent.setup();
    const { calls } = mockApi([{ path: /^\/api\/checks/, body: CHECK_ROWS }, { path: "/api/clients", body: CLIENTS }]);
    renderWithProviders(<ChecksPage />);
    await screen.findByRole("link", { name: "Priya Shah" });
    await user.type(screen.getByRole("searchbox", { name: "Search checks" }), "Priya");
    await waitFor(() => expect(calls.some((call) => call.path === "/api/checks?q=Priya")).toBe(true));
  });

  it("offers to clear filters when nothing matches", async () => {
    const user = userEvent.setup();
    mockApi([{ path: "/api/checks?q=nobody", body: [] }, { path: /^\/api\/checks/, body: CHECK_ROWS }, { path: "/api/clients", body: CLIENTS }]);
    renderWithProviders(<ChecksPage />);
    await screen.findByRole("link", { name: "Priya Shah" });
    await user.type(screen.getByRole("searchbox", { name: "Search checks" }), "nobody");
    expect(await screen.findByText("No checks match")).toBeInTheDocument();
    await user.click(screen.getAllByRole("button", { name: "Clear filters" })[0]);
    expect(await screen.findByRole("link", { name: "Priya Shah" })).toBeInTheDocument();
  });

  it("shows an empty state before any check exists", async () => {
    mockApi([{ path: "/api/checks", body: [] }, { path: "/api/clients", body: CLIENTS }]);
    renderWithProviders(<ChecksPage />);
    expect(await screen.findByText("No checks yet")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Start a check" })).toHaveAttribute("href", "/candidates");
  });
});
