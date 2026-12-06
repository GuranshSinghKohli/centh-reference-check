import { defineConfig, devices } from "@playwright/test";

// Ports stay clear of the usual desk (8000), mock ATS (8001), and Next dev (3000) so a smoke run never touches them.
const API_PORT = Number(process.env.E2E_API_PORT || 8010);
const WEB_PORT = Number(process.env.E2E_WEB_PORT || 3010);
const API_BASE = `http://127.0.0.1:${API_PORT}`;
const WEB_BASE = `http://localhost:${WEB_PORT}`;

// The backend runs simulated on the scripts/demo.py database: nothing reaches Twilio, Vapi, or OpenAI.
const backend = [
  "cd ..",
  "OPENAI_API_KEY= .venv/bin/python scripts/demo.py",
  `MESSAGING_MODE=simulated DATABASE_URL=sqlite:///data/refcheck.db SCHEDULER_ENABLED=0 OPENAI_API_KEY= FRONTEND_ORIGIN=${WEB_BASE} .venv/bin/uvicorn app.main:app --port ${API_PORT}`,
].join(" && ");

export default defineConfig({
  testDir: "./e2e",
  timeout: 30_000,
  expect: { timeout: 10_000 },
  fullyParallel: false,
  reporter: [["list"]],
  use: { baseURL: WEB_BASE, trace: "retain-on-failure" },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"], viewport: { width: 1280, height: 800 } } }],
  webServer: [
    { command: backend, url: `${API_BASE}/api/meta`, reuseExistingServer: !process.env.CI, timeout: 120_000 },
    { command: `NEXT_PUBLIC_API_BASE=${API_BASE} npx next dev --port ${WEB_PORT}`, url: WEB_BASE, reuseExistingServer: !process.env.CI, timeout: 120_000 },
  ],
});
