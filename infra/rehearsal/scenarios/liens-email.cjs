// Scénario 6 de la répétition (docs/exploitation/repetition.md) : mot de passe oublié et
// suppression du compte par le site, e-mails lus dans Mailpit, liens valables une fois et une heure.
// Profil temporaire isolé (Playwright), sans fenêtre par défaut ; aucune donnée réelle.
//
//   node infra/rehearsal/scenarios/liens-email.cjs [--headed] [dossier des captures]
//
// --headed : navigateur visible, actions ralenties (E2E_SLOWMO, 900 ms par défaut), comme les
// tests e2e de apps/web. Prérequis : pile de répétition déployée (rehearsal.sh up, bootstrap,
// deploy), `pnpm install` (Playwright de apps/web), et le bash de Git Bash (sous Windows) ou de
// Linux dans le PATH : les requêtes SQL passent par rehearsal.sh. Marche aussi sous l'horloge
// pilotée : l'API garde l'heure réelle des comptes.
const path = require("node:path");
const fs = require("node:fs");
const os = require("node:os");
const { execFileSync } = require("node:child_process");
const REPO = path.resolve(__dirname, "../../..");
const args = process.argv.slice(2);
const headed = args.includes("--headed");
const unknown = args.filter((a) => a.startsWith("--") && a !== "--headed");
if (unknown.length) {
  console.error(`option inconnue : ${unknown.join(" ")} (usage : [--headed] [dossier des captures])`);
  process.exit(2);
}
const outArg = args.find((a) => a !== "--headed");
const outDir = outArg || fs.mkdtempSync(path.join(os.tmpdir(), "statpulse-liens-"));
fs.mkdirSync(outDir, { recursive: true });
const { chromium, request } = require(path.join(REPO, "apps/web/node_modules/@playwright/test"));
// Node ne résout pas *.localhost sous Windows (Chromium, si) : boucle locale, comme le navigateur
const dns = require("node:dns");
const lookup = dns.lookup;
dns.lookup = (host, options, cb) => {
  if (typeof options === "function") [cb, options] = [options, {}];
  if (!/\.localhost$/.test(host)) return lookup(host, options, cb);
  return options && options.all ? cb(null, [{ address: "127.0.0.1", family: 4 }]) : cb(null, "127.0.0.1", 4);
};
const plookup = dns.promises.lookup;
dns.promises.lookup = (host, options = {}) => {
  if (!/\.localhost$/.test(host)) return plookup(host, options);
  const one = { address: "127.0.0.1", family: 4 };
  return Promise.resolve(options && options.all ? [one] : one);
};

const SITE = "https://statpulse.localhost";
const API = "https://api.statpulse.localhost";
const MAILPIT = "http://127.0.0.1:8025";
const stamp = Date.now();
const email = `client.${stamp}@statpulse.localhost`;
const lines = [];
const log = (s) => { console.log(s); lines.push(s); };
const expect = (ok, what) => { if (!ok) throw new Error(`ÉCHEC : ${what}`); log(`ok  ${what}`); };

async function mail(api, subjectPart, after) {
  for (let i = 0; i < 30; i++) {
    const res = await api.get(`${MAILPIT}/api/v1/search?query=${encodeURIComponent(`to:"${email}"`)}`);
    const found = ((await res.json()).messages || []).filter(
      (m) => m.Subject.includes(subjectPart) && new Date(m.Created) > after,
    );
    if (found.length) {
      const full = await (await api.get(`${MAILPIT}/api/v1/message/${found[0].ID}`)).json();
      return { subject: full.Subject, from: full.From.Address, text: full.Text };
    }
    await new Promise((r) => setTimeout(r, 1000));
  }
  throw new Error(`aucun e-mail « ${subjectPart} » pour ${email}`);
}
const linkOf = (text) => text.match(/https:\/\/\S+token=\S+/)[0];
const RESET = "choisir un nouveau mot de passe";
const DELETE = "confirmer la suppression de votre compte";
// dernier jeton de CE compte (jamais celui d'un autre compte de la base de répétition)
const lastToken = (purpose) =>
  `(SELECT t.id FROM email_tokens t JOIN users u ON u.id = t.user_id WHERE u.email = '${email}' ` +
  `AND t.purpose = '${purpose}' ORDER BY t.id DESC LIMIT 1)`;
// base de la répétition, par le VPS (durée de vie du jeton ; jeton vieilli d'une heure)
function sql(query) {
  return execFileSync("bash", [
    "infra/rehearsal/rehearsal.sh", "vps", "server/compose.sh", "exec", "-T", "postgres", "sh", "-c",
    `psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -q -At -c "${query}"`,
  ], { cwd: REPO, encoding: "utf8", stdio: ["ignore", "pipe", "pipe"] }).trim();
}

(async () => {
  const api = await request.newContext({ ignoreHTTPSErrors: true });
  const login = async (password) =>
    (await api.post(`${API}/v1/auth/login`, { data: { email, password } })).status();
  const reg = await api.post(`${API}/v1/auth/register`, {
    data: { email, password: "repetition-mdp-ancien", birth_date: "1990-01-01", country: "CI", locale: "fr" },
  });
  expect(reg.status() === 201, `compte créé par l'API (${email})`);

  const browser = await chromium.launch(
    headed ? { headless: false, slowMo: Number(process.env.E2E_SLOWMO || 900) } : { headless: true },
  );
  const ctx = await browser.newContext({ ignoreHTTPSErrors: true, locale: "fr-FR", viewport: { width: 1100, height: 800 } });
  const page = await ctx.newPage();

  // ---- mot de passe oublié
  let t0 = new Date(Date.now() - 2000);
  await page.goto(`${SITE}/fr/reset-password`);
  const req = page.getByTestId("request-reset");
  await req.getByLabel("Adresse e-mail").fill(email);
  await req.getByRole("button", { name: "Recevoir le lien" }).click();
  await page.getByTestId("email-link-status").waitFor();
  const reset = await mail(api, RESET, t0);
  log(`e-mail reçu dans Mailpit : « ${reset.subject} » de ${reset.from}`);
  expect(/60 minutes/.test(reset.text), "l'e-mail annonce un lien valable 60 minutes");
  const life = sql(`SELECT round(extract(epoch FROM expires_at - created_at) / 60) FROM email_tokens WHERE id = ${lastToken("reset")}`);
  expect(life === "60", `jeton en base : expire ${life} min après sa création`);
  const resetLink = linkOf(reset.text);
  await page.goto(resetLink);
  await page.screenshot({ path: path.join(outDir, "s6-reset-form.png") });
  const form = page.getByTestId("reset-password");
  await form.getByLabel("Nouveau mot de passe").fill("repetition-mdp-nouveau");
  await form.getByLabel("Confirmer le mot de passe").fill("repetition-mdp-nouveau");
  await form.getByRole("button", { name: "Enregistrer le mot de passe" }).click();
  await page.getByTestId("email-link-status").filter({ hasText: "Mot de passe modifié" }).waitFor();
  await page.screenshot({ path: path.join(outDir, "s6-reset-done.png") });
  expect((await login("repetition-mdp-ancien")) === 401, "ancien mot de passe refusé");
  expect((await login("repetition-mdp-nouveau")) === 200, "nouveau mot de passe accepté");
  await page.goto(resetLink);
  await page.getByLabel("Nouveau mot de passe").fill("repetition-mdp-encore");
  await page.getByLabel("Confirmer le mot de passe").fill("repetition-mdp-encore");
  await page.getByRole("button", { name: "Enregistrer le mot de passe" }).click();
  await page.getByTestId("email-link-status").filter({ hasText: "invalide, expiré ou déjà utilisé" }).waitFor();
  expect(true, "le même lien, rouvert, est refusé (une seule utilisation)");

  // ---- lien expiré : un second lien, vieilli d'une heure en base de répétition
  await new Promise((r) => setTimeout(r, 61_000)); // une demande par minute au plus
  t0 = new Date(Date.now() - 2000);
  await page.goto(`${SITE}/fr/reset-password`);
  await page.getByTestId("request-reset").getByLabel("Adresse e-mail").fill(email);
  await page.getByTestId("request-reset").getByRole("button", { name: "Recevoir le lien" }).click();
  const second = await mail(api, RESET, t0);
  const aged = sql(`UPDATE email_tokens SET created_at = created_at - interval '61 minutes', expires_at = expires_at - interval '61 minutes' WHERE id = ${lastToken("reset")} RETURNING id`);
  expect(/^\d+$/.test(aged), "un seul jeton vieilli d'une heure, celui de ce compte");
  await page.goto(linkOf(second.text));
  await page.getByLabel("Nouveau mot de passe").fill("repetition-mdp-expire");
  await page.getByLabel("Confirmer le mot de passe").fill("repetition-mdp-expire");
  await page.getByRole("button", { name: "Enregistrer le mot de passe" }).click();
  await page.getByTestId("email-link-status").filter({ hasText: "invalide, expiré ou déjà utilisé" }).waitFor();
  expect((await login("repetition-mdp-nouveau")) === 200, "lien de plus d'une heure refusé, mot de passe inchangé");

  // ---- suppression du compte
  t0 = new Date(Date.now() - 2000);
  await page.goto(`${SITE}/fr/account-deletion`);
  const del = page.getByTestId("request-delete");
  await del.getByLabel("Adresse e-mail").fill(email);
  await del.getByRole("button", { name: "Recevoir le lien" }).click();
  await page.getByTestId("email-link-status").waitFor();
  const deletion = await mail(api, DELETE, t0);
  log(`e-mail reçu dans Mailpit : « ${deletion.subject} » de ${deletion.from}`);
  const delLink = linkOf(deletion.text);
  await page.goto(delLink);
  expect((await login("repetition-mdp-nouveau")) === 200, "ouvrir le lien ne supprime rien");
  await page.getByRole("button", { name: "Supprimer définitivement mon compte" }).click();
  await page.getByTestId("email-link-status").filter({ hasText: "Votre compte a été supprimé" }).waitFor();
  await page.screenshot({ path: path.join(outDir, "s6-deleted.png") });
  expect((await login("repetition-mdp-nouveau")) === 401, "compte supprimé : connexion refusée");
  await page.goto(delLink);
  await page.getByRole("button", { name: "Supprimer définitivement mon compte" }).click();
  await page.getByTestId("email-link-status").filter({ hasText: "invalide, expiré ou déjà utilisé" }).waitFor();
  expect(true, "le lien de suppression, rouvert, est refusé");

  await browser.close();
  fs.writeFileSync(path.join(outDir, "liens-email.log"), lines.join("\n") + "\n", "utf8");
  log(`captures et journal : ${outDir}`);
})().catch((e) => { console.error(e.message); process.exit(1); });
