import base from "./playwright.config";

// Same servers as the e2e run; writes the review screenshots to ./screenshots.
const config = { ...base, testDir: "./e2e-screens", timeout: 120_000 };

export default config;
