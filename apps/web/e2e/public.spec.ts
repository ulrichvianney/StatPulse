// Site public en démo : pages principales, accessibilité (axe-core) et rendu serveur.
import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { showPage } from "./support";

const PAGES = [
  ["accueil", "/fr"],
  ["track record", "/fr/track-record"],
  ["vérifier le journal", "/fr/verify"],
  ["compétition", "/fr/competitions/premier-league"],
  ["mentions légales", "/fr/legal/notice"],
  ["méthodologie", "/fr/methodology"],
  ["home (en)", "/en"],
] as const;

for (const [name, path] of PAGES) {
  test(`${name} : affichée en démo, sans violation d'accessibilité grave`, async ({ page }) => {
    const errors: string[] = [];
    page.on("pageerror", (e) => errors.push(e.message));
    const response = await page.goto(path);
    expect(response?.status()).toBe(200);
    await expect(page.getByTestId("demo-banner")).toBeVisible();
    await expect(page.locator("h1")).toHaveCount(1);
    await showPage(page);
    const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
    const serious = results.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
    expect(serious.map((v) => `${v.id} : ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`)).toEqual([]);
    expect(errors).toEqual([]);
  });
}

test.describe("rendu serveur", () => {
  // Pages en rendu serveur : la structure se lit sans JavaScript ; les parties lues à la requête
  // (bandeau démo, données) sont déjà dans le HTML envoyé par le serveur (flux Next.js), pas
  // chargées ensuite par le navigateur.
  test.use({ javaScriptEnabled: false });

  for (const [name, path] of PAGES) {
    test(`${name} : titre lisible sans JavaScript, données dans le HTML du serveur`, async ({ page, request }) => {
      await page.goto(path);
      await expect(page.locator("h1")).toBeVisible();
      const html = await (await request.get(path)).text();
      expect(html).toContain('data-testid="demo-banner"');
    });
  }

  test("track record et jours scellés de la démo présents dans le HTML du serveur", async ({ request }) => {
    expect(await (await request.get("/fr/track-record")).text()).toContain('data-testid="track-live"');
    expect(await (await request.get("/fr/verify")).text()).toContain('data-testid="sealed-day"');
  });
});

test("le back-office n'est jamais indexé", async ({ request }) => {
  const robots = await (await request.get("/robots.txt")).text();
  expect(robots).toContain("Disallow: /admin");
  const admin = await request.get("/admin/login");
  expect(admin.headers()["x-robots-tag"]).toContain("noindex");
});
