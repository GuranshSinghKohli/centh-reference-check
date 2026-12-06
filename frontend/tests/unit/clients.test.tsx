import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ClientsPage } from "@/features/clients/clients-page";

import { CLIENTS } from "../fixtures";
import { mockApi, renderWithProviders } from "../utils";

function rule(card: HTMLElement, label: string) {
  return within(card).getByText(label, { selector: "dt" }).nextElementSibling as HTMLElement;
}

describe("clients page", () => {
  it("renders each client's own rules, and marks the ones that differ", async () => {
    mockApi([{ path: "/api/clients", body: CLIENTS }]);
    renderWithProviders(<ClientsPage />);
    const sunrise = await screen.findByRole("article", { name: "Sunrise Staffing" });
    const metro = screen.getByRole("article", { name: "Metro Health VMS" });

    expect(rule(sunrise, "References required")).toHaveTextContent("2");
    expect(rule(metro, "References required")).toHaveTextContent("3");
    expect(rule(sunrise, "Supervisor")).toHaveTextContent("Not required");
    expect(rule(metro, "Supervisor")).toHaveTextContent("Required");
    expect(rule(sunrise, "Recency")).toHaveTextContent("Any time");
    expect(rule(metro, "Recency")).toHaveTextContent("Worked together within 2 years");
    expect(rule(sunrise, "Call window")).toHaveTextContent("9:00–17:00, weekdays");
    expect(rule(metro, "Call window")).toHaveTextContent("8:00–18:00, weekdays");
    expect(rule(sunrise, "ATS")).toHaveTextContent("Bullhorn · on completed");
    expect(rule(metro, "ATS")).toHaveTextContent("VMS · on completed, needs review");

    expect(rule(metro, "References required")).toHaveTextContent("Differs between clients");
    expect(rule(metro, "Candidate channels")).not.toHaveTextContent("Differs between clients");
    expect(within(metro).getByText("0 active")).toBeInTheDocument();
    expect(within(sunrise).getByText("Interview questions (1)")).toBeInTheDocument();
  });

  it("shows an empty state with no clients", async () => {
    mockApi([{ path: "/api/clients", body: [] }]);
    renderWithProviders(<ClientsPage />);
    expect(await screen.findByText("No clients configured")).toBeInTheDocument();
  });
});
