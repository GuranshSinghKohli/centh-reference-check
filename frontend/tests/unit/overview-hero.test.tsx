import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { CountUp } from "@/components/fx/count-up";
import { TrustNetwork } from "@/components/fx/trust-network";
import { OverviewPage } from "@/features/overview/overview-page";
import { activityFeed, buildNetwork, countCalls, DEMO_NETWORK, describeEvent, MAX_NODES, nodeCount, pickHeroCheck } from "@/lib/activity";
import type { CheckRow, EventRow } from "@/lib/api";
import { ago } from "@/lib/format";

import { CHECK_ROWS, checkDetail, OVERVIEW, reference } from "../fixtures";
import { mockApi, renderWithProviders } from "../utils";

const row = (overrides: Partial<CheckRow>): CheckRow => ({ ...CHECK_ROWS[0], ...overrides });
const event = (id: number, type: string, payload: Record<string, unknown>, at: string): EventRow => ({ id, type, payload, created_at: at });

describe("hero data", () => {
  it("prefers a check on a live call, then the most recently touched active or finished check", () => {
    const done = row({ check_id: "A", state: "completed", updated_at: "2026-12-04T16:00:00Z" });
    const scheduled = row({ check_id: "B", state: "scheduled", updated_at: "2026-12-04T17:00:00Z" });
    const calling = row({ check_id: "C", state: "interviewing", updated_at: "2026-12-04T10:00:00Z" });
    const waiting = row({ check_id: "D", state: "awaiting_references", updated_at: "2026-12-04T18:00:00Z" });
    expect(pickHeroCheck([done, scheduled, calling, waiting])?.check_id).toBe("C");
    expect(pickHeroCheck([done, scheduled, waiting])?.check_id).toBe("B");
    expect(pickHeroCheck([waiting])).toBeNull();
  });

  it("colours references by source level, pulses the one on a call, and never exceeds 40 nodes", () => {
    const model = buildNetwork(checkDetail({ references: [reference({}), reference({ ref_id: "r2", name: "Sam Lee", status: "calling", assessment: null })] }));
    expect(model.refs.map((ref) => [ref.name, ref.level, ref.calling])).toEqual([
      ["Dana Cole", "low", false],
      ["Sam Lee", null, true],
    ]);
    expect(model.refs[0].evidence).toEqual([true, false, false, true, false]);

    const many = buildNetwork(checkDetail({ references: Array.from({ length: 12 }, (_, i) => reference({ ref_id: `r${i}` })) }));
    expect(nodeCount(many)).toBeLessThanOrEqual(MAX_NODES);
    expect(nodeCount(DEMO_NETWORK)).toBeLessThanOrEqual(MAX_NODES);
  });

  it("describes events with the reference's name and drops bookkeeping", () => {
    const detail = checkDetail();
    expect(describeEvent(event(1, "call_started", { ref_id: "ref-dana" }, "2026-12-04T15:00:00Z"), detail)).toEqual({ who: "Dana Cole", what: "call started" });
    expect(describeEvent(event(2, "state_changed", { from: "scheduled", to: "interviewing" }, "2026-12-04T15:00:00Z"), detail)).toEqual({ who: "Priya Shah", what: "moved to Interviewing" });
    expect(describeEvent(event(3, "assessment_recorded", { ref_id: "ref-dana", source_level: "low" }, "2026-12-04T15:00:00Z"), detail)?.what).toBe("call scored · Low source");
    expect(describeEvent(event(4, "ats_enqueued", {}, "2026-12-04T15:00:00Z"), detail)).toBeNull();
  });

  it("keeps the newest six feed items and counts placed calls", () => {
    const events = Array.from({ length: 9 }, (_, i) => event(i + 1, "call_started", { ref_id: "ref-dana" }, `2026-12-04T15:0${i}:00Z`));
    const detail = { ...checkDetail(), events };
    const feed = activityFeed([detail]);
    expect(feed).toHaveLength(6);
    expect(feed[0].at).toBe("2026-12-04T15:08:00Z");
    expect(countCalls([detail])).toBe(9);
  });

  it("formats coarse relative times", () => {
    const now = Date.parse("2026-12-04T15:00:00Z");
    expect(ago("2026-12-04T14:59:50Z", now)).toBe("just now");
    expect(ago("2026-12-04T14:58:00Z", now)).toBe("2m ago");
    expect(ago("2026-12-04T12:00:00Z", now)).toBe("3h ago");
  });
});

describe("hero rendering", () => {
  it("falls back to the static SVG when WebGL is unavailable", () => {
    const { container } = render(<TrustNetwork model={DEMO_NETWORK} />);
    expect(container.firstElementChild).toHaveAttribute("data-renderer", "svg");
    expect(container.querySelector("svg")).not.toBeNull();
    expect(container.querySelector("canvas")).toBeNull();
  });

  it("shows the final number at once when it cannot animate", () => {
    render(<CountUp value={71.4} format={(value) => `${Math.round(value ?? 0)}%`} />);
    expect(screen.getByText("71%")).toBeInTheDocument();
  });

  it("drives the hero from the most recent check and lists its activity", async () => {
    const detail = { ...checkDetail(), events: [event(7, "call_started", { ref_id: "ref-dana" }, "2026-12-04T15:00:00Z"), event(8, "state_changed", { to: "reporting" }, "2026-12-04T15:05:00Z")] };
    mockApi([
      { path: "/api/overview", body: OVERVIEW },
      { path: "/api/checks", body: CHECK_ROWS },
      { path: "/api/checks/CHK-04C6DDCE", body: detail },
      { path: "/api/checks/CHK-STUCK001", body: { ...checkDetail({ check: { check_id: "CHK-STUCK001", state: "awaiting_references" }, references: [] }), events: [] } },
    ]);
    renderWithProviders(<OverviewPage />);
    const hero = await screen.findByRole("figure", { name: "Trust network for Priya Shah: 2 references" });
    expect(within(hero).getByText("2 references · CHK-04C6DDCE")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Reference checks that call, listen and score themselves" })).toBeInTheDocument();
    const feed = await screen.findByRole("list", { name: "Recent activity" });
    expect(within(feed).getAllByRole("listitem").map((item) => item.textContent)).toEqual([expect.stringMatching(/^Priya Shah · moved to Reporting/), expect.stringMatching(/^Dana Cole · call started/)]);
    const calls = screen.getByText("Calls placed").closest("div")!;
    expect(await within(calls).findByText("1")).toBeInTheDocument();
  });
});
