// Back-office : connexion 2FA, adoption d'une entité, annulation motivée, audit, viewer, bêta.
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { accounts, login, showPage, wrongCode } from "./support";

// Pas de nouvel essai : l'entité adoptée, la ligne annulée et les codes TOTP consommés ne
// peuvent pas être rejoués, un second essai masquerait le vrai échec.
test.describe.configure({ mode: "serial", retries: 0 });

test("sans session, redirection vers la connexion ; un mauvais code est refusé", async ({ page }) => {
  await page.goto("/admin");
  await page.waitForURL(/\/admin\/login/);
  const admin = accounts().admin;
  await page.fill('input[name="email"]', admin.email);
  await page.fill('input[name="password"]', admin.password);
  await page.fill('input[name="code"]', wrongCode(admin.secret));
  await page.getByTestId("login-submit").click();
  await expect(page.getByTestId("login-error")).toBeVisible();
  await expect(page).toHaveURL(/\/admin\/login/);
});

test("admin : connexion 2FA, adoption, annulation motivée, audit", async ({ page }) => {
  await login(page, "admin");
  await expect(page.getByTestId("health")).toBeVisible();

  await page.goto("/admin/data");
  const adopt = page.locator('[data-testid^="adopt-"]').first();
  await expect(adopt).toBeVisible();
  await adopt.click();
  await page.getByTestId("confirm-resolve").click();
  await expect(page.getByTestId("feedback")).toHaveAttribute("role", "status");

  await page.goto("/admin/journal");
  const cancel = page.locator('[data-testid^="cancel-"]').first();
  await expect(cancel).toBeVisible();
  await cancel.click();
  const form = page.getByTestId("reason-form");
  await form.locator("textarea").fill("court");
  await expect(form.locator('button[type="submit"]')).toBeDisabled(); // motif obligatoire
  await form.locator("textarea").fill("Test e2e : annulation motivée d'une ligne de démo.");
  await form.locator('button[type="submit"]').click();
  await expect(page.getByTestId("feedback")).toHaveAttribute("role", "status");

  await page.goto("/admin/audit");
  for (const action of ["login", "unmatched_adopt", "ledger_cancel"]) {
    await expect(page.getByTestId(`audit-${action}`).first()).toBeVisible();
  }

  // LAUNCH_COUNTRIES=CI,SN,CM (playwright.config.ts) : un drapeau ne vise que « * » ou ces pays (#97)
  await page.goto("/admin/flags");
  const country = page.locator('select[name="flag-country"]');
  await expect(country.locator("option")).toHaveText(["*", "CI", "SN", "CM"]);
  await country.selectOption("SN");
  await expect(country).toHaveValue("SN");

  // value_bets_enabled : refusé sans confirmation explicite, même pour un admin
  const status = await page.evaluate(async () => {
    const me = await (await fetch("/admin/api/v1/admin/me")).json();
    const body = { key: "value_bets_enabled", country: "*", platform: "*", enabled: true, reason: "Essai sans confirmation" };
    const r = await fetch("/admin/api/v1/admin/flags", {
      method: "PUT",
      headers: { "content-type": "application/json", "x-csrf-token": me.csrf_token },
      body: JSON.stringify(body),
    });
    return r.status;
  });
  expect(status).toBe(422);
  await page.getByTestId("logout").click();
  await page.waitForURL(/\/admin\/login/);
});

async function noSeriousViolation(page: Page) {
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  const serious = results.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
  expect(serious.map((v) => `${v.id} : ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`)).toEqual([]);
}

// une seule connexion viewer : une seconde attendrait le code TOTP suivant (anti-rejeu), jusqu'à 30 s
test("viewer : lecture seule, écriture refusée par l'API, tableau de bord de la bêta et retours", async ({ page }) => {
  await login(page, "viewer");
  await page.goto("/admin/journal");
  await expect(page.getByTestId("ledger")).toBeVisible();
  await expect(page.locator('[data-testid^="ledger-"]').first()).toBeVisible();
  await expect(page.locator('[data-testid^="cancel-"]')).toHaveCount(0);
  const status = await page.evaluate(async () => {
    const me = await (await fetch("/admin/api/v1/admin/me")).json();
    const r = await fetch("/admin/api/v1/admin/ledger/1/cancel", {
      method: "POST",
      headers: { "content-type": "application/json", "x-csrf-token": me.csrf_token },
      body: JSON.stringify({ reason: "Tentative d'un viewer, doit échouer" }),
    });
    return { status: r.status, detail: (await r.json()).detail as string };
  });
  // refus dû au rôle (jeton CSRF valide), pas à une autre vérification
  expect(status).toEqual({ status: 403, detail: "rôle « operator » requis" });

  // tableau de bord de la bêta
  await page.getByRole("link", { name: "Bêta" }).click();
  await expect(page.getByTestId("beta")).toBeVisible();
  for (const section of ["beta-clock", "beta-testers", "beta-predictions", "beta-calibration", "beta-feedback"]) {
    await expect(page.getByTestId(section)).toBeVisible();
  }
  await expect(page.getByTestId("beta-clock")).toContainText("demo");
  // retours du seed : deux, dont un avec capture
  await expect(page.getByTestId("beta-feedback-total")).toHaveText("2");
  await expect(page.getByTestId("beta-feedback-7d")).toHaveText("2");
  await expect(page.getByTestId("beta-with-screenshot")).toHaveText("1");
  // peu de matchs réglés dans la base de test : volume insuffisant, chiffres provisoires
  await expect(page.getByTestId("beta-not-enough")).toContainText("provisoires");
  await showPage(page);
  await noSeriousViolation(page);

  await page.getByRole("link", { name: "Voir les retours" }).click();
  await expect(page.getByTestId("feedback-list")).toBeVisible();
  await expect(page.getByText("Capture jointe : barres de probabilités (retour synthétique).")).toBeVisible();
  await expect(page.getByText("Le score probable manque sur la fiche (retour synthétique).")).toBeVisible();
  const shot = page.locator('[data-testid^="screenshot-"]');
  await expect(shot).toHaveCount(1); // un seul retour a une capture acceptée
  await expect(shot).toBeVisible();
  // l'image est bien servie par le relais (JPEG lisible, pas une erreur)
  await expect.poll(() => shot.evaluate((img: HTMLImageElement) => (img.complete ? img.naturalWidth : 0))).toBeGreaterThan(0);
  await showPage(page);
  await noSeriousViolation(page);
});
