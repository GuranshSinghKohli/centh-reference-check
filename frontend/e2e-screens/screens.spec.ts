import { test, type Page } from "@playwright/test";
import path from "node:path";

const OUT = path.join(__dirname, "..", "screenshots");
const API = `http://127.0.0.1:${process.env.E2E_API_PORT || 8010}`;
const SIZES = [
  { width: 1440, height: 900 },
  { width: 1280, height: 800 },
];

async function clearCheckId(page: Page) {
  const rows = (await (await page.request.get(`${API}/api/checks`)).json()) as { check_id: string; state: string; overall_recommendation: string | null }[];
  const clear = rows.find((row) => row.state === "completed" && row.overall_recommendation === "clear");
  if (!clear) throw new Error("The demo data has no completed Clear check");
  return clear.check_id;
}

async function shoot(page: Page, url: string, ready: string, file: string) {
  await page.goto(url);
  await page.getByText(ready, { exact: true }).first().waitFor();
  await page.waitForTimeout(1500);
  await page.screenshot({ path: path.join(OUT, file) });
}

for (const theme of ["light", "dark"]) {
  for (const size of SIZES) {
    test(`${theme} ${size.width}x${size.height}`, async ({ page }) => {
      await page.setViewportSize(size);
      await page.addInitScript((value) => localStorage.setItem("theme", value), theme);
      const suffix = `${theme}-${size.width}x${size.height}.png`;
      await shoot(page, "/", "Checks completed", `overview-${suffix}`);
      await shoot(page, "/checks", "Candidate", `checks-${suffix}`);
      await shoot(page, `/checks/${await clearCheckId(page)}`, "Two scores, kept apart", `check-detail-${suffix}`);
      await shoot(page, "/clients", "Clients", `clients-${suffix}`);
    });
  }
}

test("mobile 390px", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await shoot(page, "/", "Checks completed", "overview-light-390.png");
});
