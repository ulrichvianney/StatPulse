// Liens par e-mail (docs/adr/0014-e-mails-transactionnels.md) : suppression du compte depuis le
// site et mot de passe oublié. Aucun SMTP en test : les jetons des liens viennent du seed.
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { API_URL } from "../playwright.config";
import { accounts, showPage } from "./support";

test.describe.configure({ mode: "serial", retries: 0 }); // chaque lien ne sert qu'une fois

async function noSeriousViolation(page: Page) {
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  const serious = results.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
  expect(serious.map((v) => `${v.id} : ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`)).toEqual([]);
}

test("suppression : la demande répond pareil que le compte existe ou non", async ({ page }) => {
  await page.goto("/fr/account-deletion");
  await expect(page.locator("h1")).toHaveText("Supprimer votre compte");
  await expect(page.getByText("[ADRESSE À COMPLÉTER]")).toHaveCount(0);
  await showPage(page);
  await noSeriousViolation(page);
  const form = page.getByTestId("request-delete");
  await form.getByLabel("Adresse e-mail").fill("personne@example.org");
  await form.getByRole("button", { name: "Recevoir le lien" }).click();
  await expect(page.getByTestId("email-link-status")).toContainText("Si un compte correspond à cette adresse");
});

test("suppression : un lien invalide ne supprime rien", async ({ page }) => {
  await page.goto("/fr/account-deletion/confirm");
  await expect(page.getByText("Ce lien est incomplet")).toBeVisible();
  await page.goto(`/fr/account-deletion/confirm?token=${"x".repeat(43)}`);
  await page.getByRole("button", { name: "Supprimer définitivement mon compte" }).click();
  await expect(page.getByTestId("email-link-status")).toContainText("invalide, expiré ou déjà utilisé");
});

test("suppression : le lien reçu supprime le compte après confirmation", async ({ page, request }) => {
  const { app_delete: account } = accounts();
  const login = { email: account.email, password: account.password };
  expect((await request.post(`${API_URL}/v1/auth/login`, { data: login })).status()).toBe(200);
  await page.goto(`/fr/account-deletion/confirm?token=${account.token}`);
  await expect(page.locator('meta[name="robots"]')).toHaveAttribute("content", /noindex/);
  await expect(page.locator('meta[name="referrer"]')).toHaveAttribute("content", "no-referrer");
  await showPage(page);
  await noSeriousViolation(page);
  // ouvrir le lien ne supprime rien : le compte existe encore
  expect((await request.post(`${API_URL}/v1/auth/login`, { data: login })).status()).toBe(200);
  await page.getByRole("button", { name: "Supprimer définitivement mon compte" }).click();
  await expect(page.getByTestId("email-link-status")).toContainText("Votre compte a été supprimé");
  expect((await request.post(`${API_URL}/v1/auth/login`, { data: login })).status()).toBe(401);
});

test("mot de passe oublié : nouveau mot de passe depuis le lien, puis nouvelle demande", async ({ page, request }) => {
  const { app_reset: account } = accounts();
  const before = await request.post(`${API_URL}/v1/auth/login`, { data: { email: account.email, password: account.password } });
  const refresh = (await before.json()).refresh_token as string;
  await page.goto(`/fr/reset-password?token=${account.token}`);
  await expect(page.locator('meta[name="robots"]')).toHaveAttribute("content", /noindex/);
  await showPage(page);
  await noSeriousViolation(page);
  const reset = page.getByTestId("reset-password");
  await reset.getByLabel("Nouveau mot de passe").fill("nouveau-mot-de-passe-e2e");
  await reset.getByLabel("Confirmer le mot de passe").fill("autre-chose-encore");
  await reset.getByRole("button", { name: "Enregistrer le mot de passe" }).click();
  await expect(page.getByTestId("email-link-status")).toContainText("ne correspondent pas");
  await reset.getByLabel("Confirmer le mot de passe").fill("nouveau-mot-de-passe-e2e");
  await reset.getByRole("button", { name: "Enregistrer le mot de passe" }).click();
  await expect(page.getByTestId("email-link-status")).toContainText("Mot de passe modifié");
  // ancien mot de passe refusé, appareils déconnectés, nouveau mot de passe accepté
  expect((await request.post(`${API_URL}/v1/auth/login`, { data: { email: account.email, password: account.password } })).status()).toBe(401);
  expect((await request.post(`${API_URL}/v1/auth/refresh`, { data: { refresh_token: refresh } })).status()).toBe(401);
  expect((await request.post(`${API_URL}/v1/auth/login`, { data: { email: account.email, password: "nouveau-mot-de-passe-e2e" } })).status()).toBe(200);
  // le lien ne sert qu'une fois
  await page.goto(`/fr/reset-password?token=${account.token}`);
  await page.getByLabel("Nouveau mot de passe").fill("encore-un-autre-mdp");
  await page.getByLabel("Confirmer le mot de passe").fill("encore-un-autre-mdp");
  await page.getByRole("button", { name: "Enregistrer le mot de passe" }).click();
  await expect(page.getByTestId("email-link-status")).toContainText("invalide, expiré ou déjà utilisé");
  // sans jeton : formulaire de demande (anglais)
  await page.goto("/en/reset-password");
  await expect(page.locator("h1")).toHaveText("New password");
  const form = page.getByTestId("request-reset");
  await form.getByLabel("Email address").fill(account.email);
  await form.getByRole("button", { name: "Get the link" }).click();
  await expect(page.getByTestId("email-link-status")).toContainText("If an account matches this address");
});
