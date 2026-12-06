import { expect, test } from "@playwright/test";

test("overview loads with KPIs and charts", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Overview", level: 1 })).toBeVisible();
  await expect(page.getByText("Simulated mode")).toBeVisible();
  await expect(page.getByText("Active checks")).toBeVisible();
  await expect(page.getByText("Sent to review")).toBeVisible();
  await expect(page.getByRole("img", { name: "Bar chart of checks by state" })).toBeVisible();
  await expect(page.getByRole("img", { name: "Bar chart of source confidence" })).toBeVisible();
});

test("open a check and see its scores and evidence", async ({ page }) => {
  await page.goto("/checks");
  const review = page.getByRole("row").filter({ hasText: "Priya Shah" }).filter({ hasText: "Review" });
  await review.getByRole("link", { name: "Priya Shah" }).click();

  await expect(page).toHaveURL(/\/checks\/CHK-/);
  await expect(page.getByRole("heading", { name: "Priya Shah", level: 1 })).toBeVisible();
  const scores = page.locator("section").filter({ has: page.getByRole("heading", { name: "Two scores, kept apart" }) });
  await expect(scores.getByText("Low", { exact: true })).toBeVisible();
  await expect(scores.getByText(/% of achievable/)).toBeVisible();
  await expect(page.getByRole("table", { name: "Score breakdown for Dana Cole" })).toBeVisible();

  const evidence = page.locator("section").filter({ has: page.getByRole("heading", { name: "Evidence" }) });
  await expect(evidence.getByText("“We worked together from January 2016 until June 2018.”").first()).toBeVisible();
  await expect(evidence.getByText(/Verify: /).first()).toBeVisible();
});

test("candidates cannot start a check from an ineligible stage", async ({ page }) => {
  await page.goto("/candidates");
  await expect(page.getByRole("button", { name: "Start check for Devon Price" })).toBeDisabled();
  await expect(page.getByRole("button", { name: "Start check for Elena Park" })).toBeEnabled();
});
