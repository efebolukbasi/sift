import { defineConfig } from "@playwright/test";
const live =
  !process.env.CI &&
  (process.env.SIFT_LIVE_STUDIES === "1" ||
    process.argv.some(
      (arg) => arg.includes("@live-study") || arg.includes("@panel-study"),
    ));
if (live) process.env.SIFT_LIVE_STUDIES = "1";
const port = live ? 1420 : 1431;
const url = "http://127.0.0.1:" + port;
export default defineConfig({
  testDir: "./tests/ui",
  outputDir: live ? ".sift/acceptance" : "test-results",
  fullyParallel: false,
  workers: 1,
  use: {
    baseURL: url,
    viewport: { width: 1440, height: 900 },
    reducedMotion: "reduce",
    trace: live ? "off" : "retain-on-failure",
  },
  webServer: {
    command:
      "pnpm --filter @sift/desktop exec vite --host 127.0.0.1 --port " +
      port +
      " --strictPort",
    url,
    reuseExistingServer: live,
  },
});
