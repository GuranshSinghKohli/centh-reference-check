import { defineConfig, devices } from "@playwright/test";

// Ports stay clear of the usual desk (8000), mock ATS (8001), and Next dev (3000) so a smoke run never touches them.
const API_PORT = Number(process.env.E2E_API_PORT || 8010);
const WEB_PORT = Number(process.env.E2E_WEB_PORT || 3010);
const API_BASE = `http://127.0.0.1:${API_PORT}`;
const WEB_BASE = `http://localhost:${WEB_PORT}`;
const MOCK_ATS = "http://127.0.0.1:8011";

// The e2e mock ATS keeps its own inbox file, so the live inbox only ever holds real updates.
const mockAts = "cd .. && MOCK_ATS_STORE=data/ats_updates.e2e.json .venv/bin/uvicorn mock_ats.server:app --port 8011";

// The backend runs simulated on the scripts/demo.py database: nothing reaches Twilio, Vapi, or OpenAI.
const backend = [
  "cd ..",
  `(curl -s -X POST ${MOCK_ATS}/ats/clear > /dev/null || true)`,
  `OPENAI_API_KEY= DEMO_MOCK_ATS_URL=${MOCK_ATS} .venv/bin/python scripts/demo.py`,
  `MESSAGING_MODE=simulated DATABASE_URL=sqlite:///data/refcheck.db SCHEDULER_ENABLED=0 OPENAI_API_KEY= MOCK_ATS_URL=${MOCK_ATS} FRONTEND_ORIGIN=${WEB_BASE} .venv/bin/uvicorn app.main:app --port ${API_PORT}`,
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
    { command: mockAts, url: `${MOCK_ATS}/`, reuseExistingServer: !process.env.CI, timeout: 60_000 },
    { command: backend, url: `${API_BASE}/api/meta`, reuseExistingServer: !process.env.CI, timeout: 120_000 },
    { command: `NEXT_DIST_DIR=.next-e2e NEXT_PUBLIC_API_BASE=${API_BASE} npx next dev --port ${WEB_PORT}`, url: WEB_BASE, reuseExistingServer: !process.env.CI, timeout: 120_000 },
  ],
});
