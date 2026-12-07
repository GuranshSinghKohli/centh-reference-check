import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import { SourceBadge } from "@/components/status";
import { CheckDetailPage } from "@/features/checks/check-detail";
import { quoteLine } from "@/features/checks/quote-focus";
import type { CheckDetail } from "@/lib/api";

import { checkDetail, reference } from "../fixtures";
import { META, mockApi, renderWithProviders } from "../utils";

const ID = "CHK-04C6DDCE";

function setup(detail: CheckDetail = checkDetail()) {
  mockApi([{ path: "/api/meta", body: META }, { path: `/api/checks/${ID}`, body: detail }]);
  return renderWithProviders(<CheckDetailPage id={ID} />);
}

const TRANSCRIPT = [
  { t_seconds: 2, speaker: "agent", text: "How long did you work together?" },
  { t_seconds: 8, speaker: "reference", text: "We worked together from January 2016 until June 2018." },
  { t_seconds: 15, speaker: "agent", text: "Thanks." },
  { t_seconds: 55, speaker: "agent", text: "Would you rehire her?" },
  { t_seconds: 60, speaker: "reference", text: "Absolutely, I would rehire her tomorrow." },
];

beforeEach(() => sessionStorage.clear());

describe("check detail motion and scoring visuals", () => {
  it("labels the source and signal gauges and the result dial for screen readers", async () => {
    setup();
    expect(await screen.findByRole("img", { name: "Source score 41 of 100" })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Candidate signal positive" })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Result review" })).toBeInTheDocument();
  });

  it("shows a Live call pill only while interviewing", async () => {
    setup(checkDetail({ check: { state: "interviewing", terminal: false, overall_recommendation: null } }));
    expect(await screen.findByText("Live call")).toBeInTheDocument();
  });

  it("reveals a completed result once per check per session", async () => {
    const first = setup(checkDetail({ check: { overall_recommendation: "clear" } }));
    const box = () => screen.getByText("Result", { selector: "header p" }).parentElement!;
    await screen.findByRole("heading", { name: "Priya Shah", level: 1 });
    expect(box()).toHaveClass("fx-reveal");
    first.unmount();

    setup(checkDetail({ check: { overall_recommendation: "clear" } }));
    await screen.findByRole("heading", { name: "Priya Shah", level: 1 });
    expect(box()).not.toHaveClass("fx-reveal");
  });

  it("finds a quote's transcript line by its words, else by its timestamp", () => {
    expect(quoteLine(TRANSCRIPT, "We worked together from January 2016 until June 2018.", 99)).toBe(1);
    expect(quoteLine(TRANSCRIPT, "something paraphrased", 9)).toBe(1);
  });

  it("opens the transcript at a finding's quote and highlights it", async () => {
    const user = userEvent.setup();
    setup(checkDetail({ references: [reference({ transcript: TRANSCRIPT })] }));
    const evidence = (await screen.findByRole("heading", { name: "Evidence" })).closest("section")!;
    expect(screen.queryByText("How long did you work together?")).not.toBeInTheDocument();

    const finding = within(evidence).getByText("Recalled dates do not overlap the dates the candidate claimed.").closest("li")!;
    await user.click(within(finding).getByRole("button", { name: "Show in transcript" }));
    const line = (await screen.findByText("How long did you work together?")).closest("li")!.nextElementSibling!;
    expect(line).toHaveTextContent("(quoted in evidence)");
    expect(line).toHaveClass("bg-teal-soft/60");
  });

  it("shows positive evidence on a clean report and links it to the transcript", async () => {
    const user = userEvent.setup();
    setup(checkDetail({ references: [reference({ transcript: TRANSCRIPT })] }));
    const evidence = (await screen.findByRole("heading", { name: "Evidence" })).closest("section")!;
    const list = within(evidence).getByText("Strongest positive evidence").parentElement!;
    const item = within(list).getByText("Would rehire").closest("li")!;
    expect(item).toHaveTextContent("Absolutely, I would rehire her tomorrow.");
    expect(item).toHaveTextContent("Dana Cole");

    await user.click(within(item).getByRole("button", { name: "Show in transcript" }));
    const line = (await screen.findByText("Would you rehire her?")).closest("li")!.nextElementSibling!;
    await waitFor(() => expect(line).toHaveClass("fx-flash"));
  });

  it("colours a low source rose, matching the hero network", () => {
    render(<SourceBadge level="low" />);
    expect(screen.getByText("Source low").className).toMatch(/text-destructive/);
  });
});
