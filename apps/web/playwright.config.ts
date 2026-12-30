// Tests de bout en bout (docs/adr/0013-back-office.md, phase 5) : site public et back-office,
// sur une base jetable préparée par services/api/scripts/e2e_seed.py (données synthétiques).
// Navigateur toujours lancé avec un profil temporaire isolé ; headless en CI, `--headed` en local.
import { defineConfig, devices } from "@playwright/test";

const API_PORT = Number(process.env.E2E_API_PORT ?? 8100);
const WEB_PORT = Number(process.env.E2E_WEB_PORT ?? 3100);
export const API_URL = `http://127.0.0.1:${API_PORT}`;

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL: `http://localhost:${WEB_PORT}`,
    locale: "fr-FR",
    trace: "retain-on-failure",
    // En local, chaque action est ralentie pour qu'on puisse suivre à l'écran (`--headed`) ;
    // E2E_SLOWMO=0 pour aller vite. Jamais en CI.
    launchOptions: { slowMo: process.env.CI ? 0 : Number(process.env.E2E_SLOWMO ?? 900) },
  },
  expect: { timeout: process.env.CI ? 5_000 : 15_000 },
  timeout: process.env.CI ? 30_000 : 180_000,
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: [
    {
      command: `uv run uvicorn statpulse_api.main:app --host 127.0.0.1 --port ${API_PORT}`,
      cwd: "../..",
      url: `${API_URL}/health`,
      reuseExistingServer: !process.env.CI,
      timeout: 120_000,
      // SITE_URL : origine admise par CORS et adresse des liens e-mail (aucun SMTP : rien n'est envoyé)
      env: { STATPULSE_MODE: "demo", ADMIN_COOKIE_SECURE: "false", SITE_URL: `http://localhost:${WEB_PORT}`, AUTH_RATE_LIMIT_PER_MINUTE: "100", EMAIL_HASH_KEY: "e2e-cle-de-test-non-secrete-0123456789", LAUNCH_COUNTRIES: "CI,SN,CM" },
    },
    {
      command: `pnpm exec next start -p ${WEB_PORT}`,
      url: `http://localhost:${WEB_PORT}/fr`,
      reuseExistingServer: !process.env.CI,
      timeout: 120_000,
      // SUPPORT_EMAIL : adresse factice d'un domaine réservé (page d'assistance)
      env: { API_URL, PUBLIC_API_URL: API_URL, SITE_URL: `http://localhost:${WEB_PORT}`, SUPPORT_EMAIL: "support@statpulse.example" },
    },
  ],
});
