// Achats contre la pile de production de la répétition (#124) : webhooks RevenueCat authentifiés,
// envoyés comme RevenueCat le ferait (HTTPS par Caddy, en-tête Authorization), sur un compte de
// test créé par l'API ; /v1/me relu après chacun. Aucune donnée réelle, aucun navigateur.
//
//   node infra/rehearsal/scenarios/achats-webhooks.cjs
//
// Le secret du webhook est lu dans le .env du VPS (REVENUECAT_WEBHOOK_SECRET) par rehearsal.sh,
// gardé en mémoire et jamais affiché. Prérequis : pile déployée (rehearsal.sh up, bootstrap,
// deploy), `pnpm install` (Playwright de apps/web), bash de Git Bash ou de Linux dans le PATH.
const path = require("node:path");
const crypto = require("node:crypto");
const { execFileSync } = require("node:child_process");
const REPO = path.resolve(__dirname, "../../..");
const { request } = require(path.join(REPO, "apps/web/node_modules/@playwright/test"));
// Node ne résout pas *.localhost sous Windows : boucle locale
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

const API = "https://api.statpulse.localhost";
const DAY = 86_400_000;
const expect = (ok, what) => {
  if (!ok) throw new Error(`ÉCHEC : ${what}`);
  console.log(`ok  ${what}`);
};
const secret = execFileSync(
  "bash",
  ["infra/rehearsal/rehearsal.sh", "vps", "sed", "-n", "s/^REVENUECAT_WEBHOOK_SECRET=//p", ".env"],
  { cwd: REPO, encoding: "utf8", stdio: ["ignore", "pipe", "pipe"] },
).trim();
if (!secret) throw new Error("REVENUECAT_WEBHOOK_SECRET vide dans le .env du VPS");
// En cas d'échec, Playwright recopie les en-têtes de la requête dans le message d'erreur
// (« Call log ») : secret et jetons des comptes de test sont masqués avant tout affichage.
const hidden = [secret];
const mask = (text) => hidden.reduce((out, value) => out.split(value).join("***"), String(text));

(async () => {
  const api = await request.newContext({ ignoreHTTPSErrors: true });
  const stamp = Date.now();
  const register = async (label) => {
    const email = `achats.${label}.${stamp}@statpulse.localhost`;
    const r = await api.post(`${API}/v1/auth/register`, {
      data: { email, password: "repetition-achats-mdp", birth_date: "1990-01-01", country: "CI", locale: "fr" },
    });
    expect(r.status() === 201, `compte de test créé (${label})`);
    const token = (await r.json()).access_token;
    hidden.push(token);
    const me = await (await api.get(`${API}/v1/me`, { headers: { Authorization: `Bearer ${token}` } })).json();
    return { token, id: me.id };
  };
  const vip = async (who) =>
    (await (await api.get(`${API}/v1/me`, { headers: { Authorization: `Bearer ${who.token}` } })).json()).vip;
  let t = Date.now() - 10 * 60_000; // événements déjà survenus, dans l'ordre
  const hook = async (type, who, expires, extra = {}, auth = `Bearer ${secret}`) => {
    t += 1000;
    const event = {
      id: crypto.randomUUID(),
      type,
      app_user_id: who.id,
      original_app_user_id: who.id,
      aliases: [who.id],
      entitlement_ids: ["vip"],
      product_id: "statpulse_vip_monthly",
      store: "PLAY_STORE",
      environment: "PRODUCTION",
      event_timestamp_ms: t,
      expiration_at_ms: expires,
      ...extra,
    };
    const r = await api.post(`${API}/v1/webhooks/revenuecat`, {
      data: { api_version: "1.0", event },
      headers: { Authorization: auth },
    });
    return { status: r.status(), body: r.status() === 200 ? await r.json() : null, event };
  };

  const a = await register("a");
  const b = await register("b");
  const month = Date.now() + 30 * DAY;
  expect((await hook("INITIAL_PURCHASE", a, month, {}, "Bearer mauvais-secret")).status === 401, "webhook au mauvais secret refusé (401)");
  expect((await vip(a)) === false, "aucun droit sans webhook authentifié");
  const bought = await hook("INITIAL_PURCHASE", a, month);
  expect(bought.body?.status === "applied" && (await vip(a)), "achat : VIP accordé par le serveur");
  const again = await api.post(`${API}/v1/webhooks/revenuecat`, {
    data: { api_version: "1.0", event: bought.event },
    headers: { Authorization: `Bearer ${secret}` },
  });
  expect((await again.json()).status === "duplicate", "même événement livré deux fois : sans effet (duplicate)");
  // chaque webhook doit être appliqué par l'API, pas seulement laisser le VIP inchangé
  const applied = (r) => r.status === 200 && r.body?.status === "applied";
  expect(applied(await hook("CANCELLATION", a, month, { cancel_reason: "UNSUBSCRIBE" })) && (await vip(a)), "résiliation appliquée : VIP gardé jusqu'à l'échéance");
  expect(applied(await hook("RENEWAL", a, month + 30 * DAY)) && (await vip(a)), "renouvellement appliqué : VIP prolongé");
  expect(applied(await hook("BILLING_ISSUE", a, Date.now() + 3 * DAY)) && (await vip(a)), "impayé appliqué : VIP gardé pendant la période de grâce");
  expect(applied(await hook("EXPIRATION", a, month, { expiration_reason: "BILLING_ERROR" })) && (await vip(a)) === false, "expiration appliquée : plus de VIP");
  expect(applied(await hook("INITIAL_PURCHASE", a, month)) && (await vip(a)), "nouvel achat appliqué : VIP");
  const moved = await hook("TRANSFER", a, null, { transferred_from: [a.id], transferred_to: [b.id], entitlement_ids: null });
  expect(applied(moved) && (await vip(a)) === false && (await vip(b)), "restauration sur un autre compte : droit transféré (TRANSFER)");
  const refund = Date.now() - 1000;
  t = Math.max(t, refund);
  expect(applied(await hook("CANCELLATION", b, t + 1000, { cancel_reason: "CUSTOMER_SUPPORT" })) && (await vip(b)) === false, "remboursement appliqué : VIP retiré immédiatement");
  for (const who of [a, b]) {
    const r = await api.delete(`${API}/v1/me`, { headers: { Authorization: `Bearer ${who.token}` } });
    expect(r.status() === 204, "compte de test supprimé");
  }
})().catch((e) => {
  console.error(mask(e && e.message));
  process.exit(1);
});
