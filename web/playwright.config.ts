// What: end-to-end test configuration (Playwright, Chromium only).
// Two ways to run, chosen by environment variables:
//
//   1. Against a stack that is already running (CI job, Docker Compose, a manual start):
//        E2E_BASE_URL=http://127.0.0.1:3010 npm run e2e
//      Nothing is started or stopped. The tests register the first account when the server
//      still accepts registrations, otherwise they sign in with E2E_EMAIL / E2E_PASSWORD.
//
//   2. Let Playwright boot the stack (default; needs `npm run build` first and `uv`):
//        npm run e2e
//      Starts the FastAPI backend from the repository root with a fresh temporary
//      RUNTIME_DIR in offline mode (no real data, no paid calls), then the Next production
//      server pointed at it, and stops both afterwards.
//        E2E_API_PORT   port for the API          (default 8010 — never the 8000 default)
//        E2E_WEB_PORT   port for the web server   (default 3010)
//        E2E_API_COMMAND / E2E_WEB_COMMAND  replace the start commands
//        E2E_SKIP_API=1 start only the web server (the API runs elsewhere; set API_ORIGIN)
//        E2E_LOGO_KEY   the web server's Logo.dev key (default: a placeholder; no logo is
//                       ever loaded from Logo.dev: the stack is offline and logos.spec.ts
//                       answers img.logo.dev itself)
//
// Tests share one backend and one account, so they run one after another.

import { defineConfig, devices } from "@playwright/test";

const env = process.env;
const externalBaseUrl = env.E2E_BASE_URL?.replace(/\/+$/, "");
const apiPort = Number(env.E2E_API_PORT ?? 8010);
const webPort = Number(env.E2E_WEB_PORT ?? 3010);
const apiOrigin = env.API_ORIGIN ?? `http://127.0.0.1:${apiPort}`;
const baseURL = externalBaseUrl ?? `http://127.0.0.1:${webPort}`;

function excludedTags(): RegExp | undefined {
  const tags = [
    ...(env.DESIGN_BASELINE ? [] : ["@design-baseline"]),
    ...(env.VISUAL ? [] : ["@visual"]),
  ];
  return tags.length ? new RegExp(tags.join("|")) : undefined;
}

type WebServer = NonNullable<Parameters<typeof defineConfig>[0]["webServer"]>;

function bootedStack(): WebServer {
  const servers = [];
  if (!env.E2E_SKIP_API) {
    servers.push({
      // A fresh data directory per run: the owner's real database is never touched.
      command:
        env.E2E_API_COMMAND ??
        `RUNTIME_DIR="$(mktemp -d)" uv run uvicorn app.api.main:app --host 127.0.0.1 --port ${apiPort} --log-level warning`,
      cwd: "..",
      url: `http://127.0.0.1:${apiPort}/api/ready`,
      env: {
        JOBCOPILOT_OFFLINE: "true",
        COOKIE_SECURE: "false",
        LANGSMITH_TRACING: "false",
        // Each journey registers its own account on this throwaway data directory.
        ALLOW_REGISTRATION: "true",
        STARTUP_KEY_CHECK: "false",
      },
      reuseExistingServer: false,
      timeout: 120_000,
      stdout: "ignore" as const,
      stderr: "pipe" as const,
    });
  }
  servers.push({
    command: env.E2E_WEB_COMMAND ?? `npm run start -- -p ${webPort} -H 127.0.0.1`,
    url: `${baseURL}/login`,
    // A placeholder Logo.dev key: the stack is offline, so no logo is ever asked for, and
    // e2e/logos.spec.ts answers img.logo.dev itself when it pretends to be online.
    env: {
      API_ORIGIN: apiOrigin,
      NEXT_TELEMETRY_DISABLED: "1",
      NEXT_PUBLIC_LOGO_DEV_KEY: env.E2E_LOGO_KEY ?? "pk_e2e_placeholder_key", // E2E_LOGO_KEY
    },
    reuseExistingServer: false,
    timeout: 120_000,
    stdout: "ignore" as const,
    stderr: "pipe" as const,
  });
  return servers;
}

export default defineConfig({
  testDir: "./e2e",
  // The redesign's screenshot run (e2e/design-baseline.spec.ts) is not a test of the app: it
  // runs only through scripts/design_baseline.sh, which sets DESIGN_BASELINE=1. The visual
  // regression tests (e2e/visual.spec.ts) run only in Docker, through
  // scripts/visual_baselines.sh, which sets VISUAL=1.
  grepInvert: excludedTags(),
  // Visual baselines: one file per page, size and scheme, made in the Linux Docker image.
  snapshotPathTemplate: "{testDir}/visual-baselines/{arg}-{platform}{ext}",
  outputDir: "./test-results",
  fullyParallel: false,
  workers: 1,
  forbidOnly: Boolean(env.CI),
  retries: 0,
  timeout: 30_000,
  expect: {
    timeout: 10_000,
    // Same image, same fonts, same data: no pixel may differ (beyond Playwright's default
    // per-pixel colour threshold).
    toHaveScreenshot: { animations: "disabled", caret: "hide" },
  },
  reporter: env.CI ? [["list"], ["html", { open: "never" }]] : [["list"]],
  use: {
    baseURL,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    // The app must work without internet: any request to another origin fails the test
    // (see e2e/helpers.ts), so no offline emulation is needed here.
    locale: "en-GB",
    timezoneId: "Europe/Berlin",
    // Against the Docker Compose demo (https://localhost with Caddy's local certificate):
    // E2E_IGNORE_HTTPS_ERRORS=1. Never needed for the stack Playwright starts itself.
    ignoreHTTPSErrors: env.E2E_IGNORE_HTTPS_ERRORS === "1",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: externalBaseUrl ? undefined : bootedStack(),
});
