import { defineConfig } from "@playwright/test";
import { existsSync } from "node:fs";

const edgePath = "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe";

export default defineConfig({
  testDir: "./tests",
  timeout: 45000,
  fullyParallel: false,
  workers: 1,
  outputDir: "../outputs/qa_campaign_20261116/playwright/artifacts",
  reporter: [["list"], ["json", { outputFile: "../outputs/qa_campaign_20261116/playwright/results.json" }]],
  use: {
    baseURL: "http://127.0.0.1:15173",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    // The QA host already provides Edge.  Pinning this executable keeps the
    // browser test reproducible while avoiding a second, large browser cache.
    launchOptions: existsSync(edgePath) ? { executablePath: edgePath } : {},
  },
});
