import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { CandidatesPage } from "@/features/candidates/candidates-page";

import { CANDIDATES, CLIENTS } from "../fixtures";
import { mockApi, renderWithProviders } from "../utils";

const row = (name: string) => screen.getByText(name, { selector: "p" }).closest("tr")!;

describe("candidates page", () => {
  it("disables Start check for Withdrawn and Interviewing candidates", async () => {
    mockApi([{ path: "/api/candidates", body: CANDIDATES }, { path: "/api/clients", body: CLIENTS }]);
    renderWithProviders(<CandidatesPage />);
    expect(await screen.findByRole("button", { name: "Start check for Avery Cole" })).toBeDisabled();
    expect(within(row("Avery Cole")).getByText("Interviewing is not eligible")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Start check for Devon Price" })).toBeDisabled();
    expect(within(row("Devon Price")).getByText("Withdrawn is not eligible")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Start check for Elena Park" })).toBeEnabled();
  });

  it("badges each kind of import issue", async () => {
    mockApi([{ path: "/api/candidates", body: CANDIDATES }, { path: "/api/clients", body: CLIENTS }]);
    renderWithProviders(<CandidatesPage />);
    await screen.findByText("Nadia Flores");
    expect(within(row("Nadia Flores")).getByText("Missing time zone")).toBeInTheDocument();
    expect(within(row("Alex Morgan")).getByText("Duplicate name")).toBeInTheDocument();
    expect(within(row("Noah Patel")).getByText("No phone")).toBeInTheDocument();
    expect(within(row("Noah Patel")).getByText("No email")).toBeInTheDocument();
    expect(within(row("Avery Cole")).getByText("Ineligible stage")).toBeInTheDocument();
    expect(within(row("Elena Park")).getByRole("link", { name: "CHK-A03A49DA" })).toHaveAttribute("href", "/checks/CHK-A03A49DA");
  });

  it("starts a check for the chosen client and reports the result", async () => {
    const user = userEvent.setup();
    const { calls } = mockApi([
      { path: "/api/candidates", body: CANDIDATES },
      { path: "/api/clients", body: CLIENTS },
      { method: "POST", path: "/api/checks", status: 201, body: { ok: true, message: "Started CHK-NEW00001 (awaiting references)", check_id: "CHK-NEW00001", vapi_call_id: null } },
    ]);
    renderWithProviders(<CandidatesPage />);
    await user.click(await screen.findByRole("button", { name: "Start check for Nadia Flores" }));
    expect(await screen.findByText("Started CHK-NEW00001 (awaiting references)")).toBeInTheDocument();
    expect(calls.find((call) => call.method === "POST")?.body).toEqual({ client_id: "sunrise_staffing", candidate_id: "CAN-1006" });
  });

  it("shows the API's refusal when a check cannot start", async () => {
    const user = userEvent.setup();
    mockApi([
      { path: "/api/candidates", body: CANDIDATES },
      { path: "/api/clients", body: CLIENTS },
      { method: "POST", path: "/api/checks", status: 409, body: { detail: "No check started: CAN-1001 already has an active check" } },
    ]);
    renderWithProviders(<CandidatesPage />);
    await user.click(await screen.findByRole("button", { name: "Start check for Elena Park" }));
    expect(await screen.findByText("No check started: CAN-1001 already has an active check")).toBeInTheDocument();
  });

  it("filters by name and shows an empty state with no candidates", async () => {
    const user = userEvent.setup();
    mockApi([{ path: "/api/candidates", body: CANDIDATES }, { path: "/api/clients", body: CLIENTS }]);
    const { unmount } = renderWithProviders(<CandidatesPage />);
    await user.type(await screen.findByRole("searchbox", { name: "Search candidates" }), "nadia");
    expect(screen.getByText("Nadia Flores")).toBeInTheDocument();
    expect(screen.queryByText("Elena Park")).not.toBeInTheDocument();
    unmount();

    mockApi([{ path: "/api/candidates", body: [] }, { path: "/api/clients", body: CLIENTS }]);
    renderWithProviders(<CandidatesPage />);
    expect(await screen.findByText("No candidates yet")).toBeInTheDocument();
  });
});
