import { expect, test } from "@playwright/test";

test.use({ reducedMotion: "reduce" });

test("reduced motion swaps the 3D hero for the static network and runs no CSS animations", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByText("Checks completed")).toBeVisible();
  await page.waitForTimeout(1500);
  await expect(page.locator("[data-renderer]")).toHaveAttribute("data-renderer", "svg");
  await expect(page.locator("canvas")).toHaveCount(0);
  const running = await page.evaluate(() => document.getAnimations().filter((animation) => animation.playState === "running").length);
  expect(running).toBe(0);
});
