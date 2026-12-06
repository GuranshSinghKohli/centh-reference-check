import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { CheckDetailPage } from "@/features/checks/check-detail";

import { checkDetail, reference } from "../fixtures";
import { META, mockApi, renderWithProviders } from "../utils";

const ID = "CHK-04C6DDCE";

function setup(detail = checkDetail(), extra: Parameters<typeof mockApi>[0] = [], mode: "live" | "simulated" = "simulated") {
  const api = mockApi([{ path: "/api/meta", body: { ...META, mode } }, { path: `/api/checks/${ID}`, body: detail }, ...extra]);
  renderWithProviders(<CheckDetailPage id={ID} />);
  return api;
}

describe("check detail", () => {
  it("shows the two scores apart, with the result and the weakest source's share of achievable", async () => {
    setup();
    const scores = (await screen.findByRole("heading", { name: "Two scores, kept apart" })).closest("section")!;
    expect(within(scores).getByText("Source").nextSibling).toHaveTextContent("Low");
    expect(within(scores).getByText("41% of achievable (35 of 85)")).toBeInTheDocument();
    expect(within(scores).getByText("Signal").nextSibling).toHaveTextContent("Positive");
    expect(within(scores).getByText("Result").nextSibling).toHaveTextContent("Review");
    expect(within(scores).getByText(/Source is how far to trust the references/)).toBeInTheDocument();
    expect(screen.getByText("Result", { selector: "header p" }).nextSibling).toHaveTextContent("Review");
  });

  it("breaks the source score into earned and possible points, with N/A rules", async () => {
    setup();
    const table = await screen.findByRole("table", { name: "Score breakdown for Dana Cole" });
    const points = (label: string) => within(table).getByRole("rowheader", { name: new RegExp(label) }).nextSibling;
    expect(points("Relationship confirmed")).toHaveTextContent("20/20");
    expect(points("Recalled dates overlap")).toHaveTextContent("0/20");
    expect(points("Recalled title matches")).toHaveTextContent("N/A");
    expect(points("Source score")).toHaveTextContent("35/85");
    expect(within(table.closest("article")!).getByText("no red flag, and they would rehire")).toBeInTheDocument();
  });

  it("ties each finding to its quote, timestamp, and verify flag", async () => {
    setup();
    const evidence = (await screen.findByRole("heading", { name: "Evidence" })).closest("section")!;
    expect(within(evidence).getByText("Recalled dates do not overlap the dates the candidate claimed.")).toBeInTheDocument();
    expect(within(evidence).getByText("“We worked together from January 2016 until June 2018.”")).toBeInTheDocument();
    expect(within(evidence).getByText("00:08")).toBeInTheDocument();
    expect(within(evidence).getByText(/Verify: the reference's recall disagrees/)).toBeInTheDocument();
  });

  it("shows a redaction as a placeholder, never the redacted words", async () => {
    const user = userEvent.setup();
    setup();
    const evidence = (await screen.findByRole("heading", { name: "Evidence" })).closest("section")!;
    expect(within(evidence).getByText((_, el) => el?.tagName === "SPAN" && el.textContent === "1 item redacted: medical @ 01:42")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Transcript \(2 lines\)/ }));
    expect(screen.getByText("Anything else we should know?")).toBeInTheDocument();
    expect(screen.getByText("Redacted")).toBeInTheDocument();
    expect(document.body.textContent).not.toContain("[redacted]");
  });

  it("badges an unconfirmed name with the letters the reference spelled", async () => {
    setup();
    const chris = await screen.findByRole("article", { name: "Chris Hale" });
    expect(within(chris).getByText("Name unconfirmed")).toBeInTheDocument();
    expect(within(chris).getAllByText("C-H-R-I-S H-A-L-L").length).toBeGreaterThan(0);
    const dana = screen.getByRole("article", { name: "Dana Cole" });
    expect(within(dana).getByText("Name confirmed")).toBeInTheDocument();
    expect(within(dana).queryByText("Name unconfirmed")).not.toBeInTheDocument();
  });

  it("shows the API's refusal as an error toast when a live call is refused", async () => {
    const user = userEvent.setup();
    const detail = checkDetail({
      check: { state: "scheduled", terminal: false, overall_recommendation: null },
      references: [reference({ status: "scheduled", can_call: true, assessment: null })],
    });
    const { calls } = setup(detail, [{ method: "POST", path: "/api/references/ref-dana/call", status: 409, body: { detail: "No call placed: the check is completed" } }], "live");
    await user.click(await screen.findByRole("button", { name: "Place live call now" }));
    expect(await screen.findByText("No call placed: the check is completed")).toBeInTheDocument();
    expect(calls.some((call) => call.method === "POST" && call.path === "/api/references/ref-dana/call")).toBe(true);
  });

  it("disables the live call button in simulated mode", async () => {
    setup(checkDetail({ check: { state: "scheduled", terminal: false }, references: [reference({ status: "scheduled", can_call: false, assessment: null })] }));
    expect(await screen.findByRole("button", { name: "Place live call now" })).toBeDisabled();
    expect(screen.getByText("Live calls need live mode.")).toBeInTheDocument();
  });

  it("offers Call again for an unreachable reference and posts it", async () => {
    const user = userEvent.setup();
    const detail = checkDetail({
      check: { state: "needs_review", terminal: false, overall_recommendation: null },
      references: [reference({ status: "unreachable", can_call_again: true, assessment: null })],
    });
    const { calls } = setup(detail, [
      { method: "POST", path: "/api/references/ref-dana/call-again", body: { ok: true, message: "Calling Dana Cole again on TEST_PHONE (Vapi call v-3)", check_id: ID, vapi_call_id: "v-3" } },
    ]);
    expect(screen.queryByRole("button", { name: "Place live call now" })).not.toBeInTheDocument();
    await user.click(await screen.findByRole("button", { name: "Call again" }));
    expect(await screen.findByText("Calling Dana Cole again on TEST_PHONE (Vapi call v-3)")).toBeInTheDocument();
    expect(calls.filter((call) => call.method === "POST").map((call) => call.path)).toEqual(["/api/references/ref-dana/call-again"]);
  });

  it("hides Call again when the API does not allow it", async () => {
    setup(checkDetail({ check: { state: "scheduled", terminal: false }, references: [reference({ status: "scheduled", assessment: null })] }));
    await screen.findByRole("article", { name: "Dana Cole" });
    expect(screen.queryByRole("button", { name: "Call again" })).not.toBeInTheDocument();
  });

  it("cancels only after the confirm dialog", async () => {
    const user = userEvent.setup();
    const { calls } = setup(checkDetail({ check: { state: "scheduled", terminal: false, overall_recommendation: null } }), [
      { method: "POST", path: `/api/checks/${ID}/cancel`, body: { ok: true, message: `Cancelled ${ID}`, check_id: ID, vapi_call_id: null } },
    ]);
    await user.click(await screen.findByRole("button", { name: "Cancel check" }));
    const dialog = await screen.findByRole("alertdialog", { name: "Cancel this check?" });
    expect(calls.some((call) => call.method === "POST")).toBe(false);
    await user.click(within(dialog).getByRole("button", { name: "Cancel check" }));
    expect(await screen.findByText(`Cancelled ${ID}`)).toBeInTheDocument();
    expect(calls.filter((call) => call.method === "POST").map((call) => call.path)).toEqual([`/api/checks/${ID}/cancel`]);
  });

  it.each(["awaiting_references", "contacting_references", "scheduled", "interviewing", "needs_review"])("puts Cancel check in the page header while the check is %s", async (state) => {
    setup(checkDetail({ check: { state, terminal: false, overall_recommendation: null } }));
    const button = await screen.findByRole("button", { name: "Cancel check" });
    const header = button.closest("header")!;
    expect(header).not.toBeNull();
    expect(within(header).getByRole("heading", { level: 1, name: "Priya Shah" })).toBeInTheDocument();
  });

  it("re-scores a finished check only after the confirm dialog, without placing a call", async () => {
    const user = userEvent.setup();
    const { calls } = setup(checkDetail(), [
      { method: "POST", path: `/api/checks/${ID}/rescore`, body: { ok: true, message: "Re-scored from the transcripts: high source, positive signal, CLEAR", check_id: ID, vapi_call_id: null } },
    ]);
    await user.click(await screen.findByRole("button", { name: "Re-score from transcript" }));
    const dialog = await screen.findByRole("alertdialog", { name: "Re-score from the stored transcripts?" });
    expect(within(dialog).getByText(/No one is called or texted/)).toBeInTheDocument();
    expect(calls.some((call) => call.method === "POST")).toBe(false);
    await user.click(within(dialog).getByRole("button", { name: "Re-score" }));
    expect(await screen.findByText("Re-scored from the transcripts: high source, positive signal, CLEAR")).toBeInTheDocument();
    expect(calls.filter((call) => call.method === "POST").map((call) => call.path)).toEqual([`/api/checks/${ID}/rescore`]);
  });

  it("offers re-scoring only once the calls are done", async () => {
    setup(checkDetail({ check: { state: "interviewing", terminal: false, overall_recommendation: null } }));
    await screen.findByRole("heading", { name: "Priya Shah" });
    expect(screen.queryByRole("button", { name: "Re-score from transcript" })).not.toBeInTheDocument();
  });

  it("hides cancel once the check is finished", async () => {
    setup();
    await screen.findByRole("heading", { name: "Priya Shah" });
    expect(screen.queryByRole("button", { name: "Cancel check" })).not.toBeInTheDocument();
  });

  it("shows where each SMS was meant to go and where it went", async () => {
    setup();
    const thread = (await screen.findByRole("heading", { name: "Messages" })).closest("section")!;
    expect(within(thread).getByText("+15555550199")).toBeInTheDocument();
    expect(within(thread).getByText("+1 202-555-0102")).toBeInTheDocument();
  });

  it("links each other check that used the same contact", async () => {
    const ring = [
      { check_id: "CHK-AAAA1111", candidate_id: "CAN-1002", candidate_name: "Marcus Lee", matched: "phone and email", used_as: "reference" },
      { check_id: null, candidate_id: "CAN-1009", candidate_name: "Jordan Reyes", matched: "phone", used_as: "candidate" },
    ];
    setup(checkDetail({ references: [reference({ ring })] }));
    const dana = await screen.findByRole("article", { name: "Dana Cole" });
    expect(within(dana).getByText("Same contact used by")).toBeInTheDocument();
    expect(within(dana).getByRole("link", { name: "Marcus Lee" })).toHaveAttribute("href", "/checks/CHK-AAAA1111");
    expect(within(dana).getByText(/as reference, same phone and email/)).toBeInTheDocument();
    expect(within(dana).queryByRole("link", { name: "Jordan Reyes" })).not.toBeInTheDocument();
    expect(within(dana).getByText("Jordan Reyes")).toBeInTheDocument();
  });

  it("hides the ring box when no other check used the contact", async () => {
    setup();
    const dana = await screen.findByRole("article", { name: "Dana Cole" });
    expect(within(dana).queryByText("Same contact used by")).not.toBeInTheDocument();
  });

  it("shows the reference's own title apart from the candidate's claimed title", async () => {
    setup(checkDetail({ references: [reference({ relationship: "supervisor", is_supervisor: true, reference_title: "charge nurse", organization: "Mercy General", claimed_title: null })] }));
    const dana = await screen.findByRole("article", { name: "Dana Cole" });
    expect(within(dana).getByText("Supervisor · charge nurse · Mercy General", { exact: false })).toBeInTheDocument();
    expect(within(dana).getByText(/Candidate claims no title/)).toBeInTheDocument();
  });

  it("shows the agent's lines as the API sends them, with Centh", async () => {
    const user = userEvent.setup();
    const transcript = [
      { t_seconds: 0, speaker: "agent", text: "Hi Dana, this is an AI assistant from Centh." },
      { t_seconds: 3, speaker: "reference", text: "Oh, Synth? Sure." },
    ];
    setup(checkDetail({ references: [reference({ transcript })] }));
    await user.click(await screen.findByRole("button", { name: /Transcript \(2 lines\)/ }));
    expect(screen.getByText("Hi Dana, this is an AI assistant from Centh.")).toBeInTheDocument();
    expect(screen.getByText("Oh, Synth? Sure.")).toBeInTheDocument();
  });

  it("shows the narrative with its cited findings", async () => {
    const narrative = "Priya Shah (CAN-1001) finished reference checks with a review recommendation. Dana Cole at 00:08: recalled dates do not overlap the dates the candidate claimed.";
    setup(checkDetail({ check: { narrative } }));
    expect(await screen.findByText(narrative)).toBeInTheDocument();
  });

  it("shows an identity mismatch as its own badge, flag, penalty and evidence", async () => {
    const mismatch = reference({
      identity: {
        reference_name: { value: "Jordan Price", status: "mismatch", spelled: "J-O-R-D-A-N P-R-I-C-E", source: "spelled" },
        organization: { value: "Saint Lukes", status: "mismatch", spelled: "S-A-I-N-T L-U-K-E-S", source: "spelled" },
      },
    });
    mismatch.assessment!.breakdown = [
      ...mismatch.assessment!.breakdown,
      { id: "identity", label: "Identity does not match the candidate's listing", possible: 0, earned: -40, status: "penalty", note: null },
    ];
    setup(
      checkDetail({
        check: { flags: ["identity_mismatch"], reasons: ["Dana Cole's identity does not match the candidate's listing (spelled Jordan Price, listed as Dana Cole)"] },
        references: [mismatch],
      }),
    );
    const dana = await screen.findByRole("article", { name: "Dana Cole" });
    expect(within(dana).getByText("Name mismatch")).toBeInTheDocument();
    expect(within(dana).queryByText("Name unconfirmed")).not.toBeInTheDocument();
    expect(within(dana).getByText("Candidate listed Dana Cole")).toBeInTheDocument();
    expect(within(dana).getByText("Candidate listed Mercy General")).toBeInTheDocument();
    const table = within(dana).getByRole("table", { name: "Score breakdown for Dana Cole" });
    expect(within(table).getByRole("rowheader", { name: /Identity does not match/ }).nextSibling).toHaveTextContent("−40");
    expect(screen.getByText("Identity mismatch")).toBeInTheDocument();
    expect(screen.getByText(/spelled Jordan Price, listed as Dana Cole/)).toBeInTheDocument();
  });

  it("shows a wrong-person reference and its flag in the danger tone", async () => {
    const [dana, chris] = checkDetail().references;
    setup(checkDetail({ check: { flags: ["wrong_person"] }, references: [{ ...dana, status: "wrong_person" }, chris] }));
    const dana_card = await screen.findByRole("article", { name: "Dana Cole" });
    expect(within(dana_card).getByText("Wrong person")).toBeInTheDocument();
    const flag = screen.getAllByText("Wrong person").find((element) => !dana_card.contains(element))!;
    expect(flag.className).toMatch(/text-destructive/);
  });

  it("lists a mismatched name under names to verify as not matching the listing", async () => {
    setup(
      checkDetail({
        unconfirmed_names: [{ ref_id: "ref-dana", field: "reference_name", value: "Jordan Price", spelled: "J-O-R-D-A-N P-R-I-C-E", status: "mismatch" }],
      }),
    );
    const evidence = (await screen.findByRole("heading", { name: "Evidence" })).closest("section")!;
    expect(within(evidence).getByText(/reference name does not match the candidate's listing/)).toBeInTheDocument();
  });

  it("explains an unknown check", async () => {
    mockApi([{ path: "/api/meta", body: META }, { path: `/api/checks/${ID}`, status: 404, body: { detail: `No check ${ID}` } }]);
    renderWithProviders(<CheckDetailPage id={ID} />);
    expect(await screen.findByText(`No check ${ID}`)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to checks" })).toHaveAttribute("href", "/checks");
  });
});
