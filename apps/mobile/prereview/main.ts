// pnpm store:prereview [--site https://…] [--out <dossier>]
//
// Pré-revue des stores (#130) : ce que Google et Apple contrôlent, vérifié avant toute
// soumission, sans compte ni build dans le cloud. Rapport Markdown hors du dépôt ; code de sortie
// 1 s'il reste une erreur bloquante. Lancé par Node (types retirés à la volée), depuis la racine.
//
// - Textes de l'app, du site, des fiches et des notifications : aucun vocabulaire de pari.
// - Obligations : suppression du compte (app et site), 18+, pages légales et d'assistance.
// - Paywall : formules, prix du store, restauration, renouvellement, liens légaux.
// - iOS : configuration résolue de la variante production (expo config --type introspect).
// - Questionnaires : tables du serveur et dépendances de l'app comparées aux réponses.
// - Site en ligne (avec --site) : pages ouvertes par les stores. Pour la répétition locale :
//   NODE_EXTRA_CA_CERTS=~/.statpulse-rehearsal/caddy-root.crt pnpm store:prereview --site https://statpulse.localhost
import { execFileSync, spawnSync } from "node:child_process";
import dns from "node:dns";
import { mkdirSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, relative, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";

import { BETTING_WORDS, STORE_WORDS, withoutClubNames } from "../test/forbidden-words.ts";
import { type Finding, renderReport, summary } from "./findings.ts";
import { checkIos, type Introspect } from "./ios.ts";
import { checkObligations, checkPaywall, type Sources } from "./obligations.ts";
import { checkQuestionnaires } from "./questionnaires.ts";
import { checkSite } from "./site.ts";
import { checkTexts, strings, type TextSource } from "./texts.ts";

const MOBILE = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const REPO = resolve(MOBILE, "../..");
const WEB_APP = join(REPO, "apps/web/src/app");

function option(name: string): string | undefined {
  const i = process.argv.indexOf(name);
  return i > 0 ? process.argv[i + 1] : undefined;
}

const read = (path: string) => readFileSync(path, "utf8");
const posix = (path: string) => path.split(sep).join("/");

function files(dir: string, keep: (name: string) => boolean): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) return files(path, keep);
    return keep(entry.name) ? [path] : [];
  });
}

/** Faits du serveur : textes des notifications, tables des utilisateurs (modèles, sans base). */
function serverFacts(): { notifications: Record<string, Record<string, string[]>>; user_tables: Record<string, string[]> } {
  const out = execFileSync("uv", ["run", "--quiet", "python", "services/api/scripts/store_prereview_facts.py"], {
    cwd: REPO,
    encoding: "utf8",
    stdio: ["ignore", "pipe", "pipe"],
  });
  return JSON.parse(out);
}

/** Configuration de la variante production telle que le prebuild la produirait. */
function introspect(): Introspect {
  const env: NodeJS.ProcessEnv = { ...process.env, APP_VARIANT: "production", EXPO_PUBLIC_API_URL: "https://api.statpulse.invalid", CI: "1" };
  delete env.EXPO_PUBLIC_PURCHASES_STANDIN_URL;
  const run = spawnSync("npx expo config --type introspect --json", {
    cwd: MOBILE,
    env,
    encoding: "utf8",
    shell: true,
    maxBuffer: 64 * 1024 * 1024,
  });
  if (run.status !== 0) throw new Error(`expo config a échoué : ${run.stderr.trim().split("\n").slice(-3).join(" ")}`);
  return JSON.parse(run.stdout);
}

/** Node ne résout pas *.localhost sous Windows (répétition locale) : boucle locale. */
function localhostLoopback() {
  const lookup = dns.lookup;
  const patched = (host: string, options: unknown, cb?: unknown) => {
    const callback = (typeof options === "function" ? options : cb) as (...args: unknown[]) => void;
    const opts = (typeof options === "function" ? {} : options) as { all?: boolean };
    if (!/\.localhost$/.test(host)) return (lookup as (...a: unknown[]) => void)(host, options, cb);
    return opts?.all ? callback(null, [{ address: "127.0.0.1", family: 4 }]) : callback(null, "127.0.0.1", 4);
  };
  (dns as { lookup: unknown }).lookup = patched;
}

async function main() {
  const site = option("--site");
  const out = resolve(option("--out") ?? join(tmpdir(), "statpulse-store-prereview"));
  if (site && new URL(site).hostname.endsWith(".localhost")) localhostLoopback();

  const { messages: app } = await import("../src/lib/messages.ts");
  const { messages: web } = await import("../../web/src/lib/messages.ts");
  const storeDir = join(MOBILE, "store");
  const listings = Object.fromEntries(
    files(storeDir, (n) => n.endsWith(".txt")).map((p) => [posix(relative(storeDir, p)).replace(/\.txt$/, ""), read(p)]),
  );
  const facts = serverFacts();
  const pkg = JSON.parse(read(join(MOBILE, "package.json"))) as { dependencies: Record<string, string> };
  const dependencies = Object.keys(pkg.dependencies);
  const locales = {
    fr: (JSON.parse(read(join(MOBILE, "locales/fr.json"))) as { ios: Record<string, string> }).ios,
    en: (JSON.parse(read(join(MOBILE, "locales/en.json"))) as { ios: Record<string, string> }).ios,
  };

  const sources: Sources = {
    app,
    web,
    appFiles: Object.fromEntries(
      ["src/app/(tabs)/account.tsx", "src/lib/session.ts", "src/app/vip.tsx"].map((p) => [p, read(join(MOBILE, p))]),
    ),
    webPages: files(WEB_APP, (n) => n === "page.tsx").map((p) => posix(relative(WEB_APP, p))),
    listings,
  };

  const texts: TextSource[] = [
    ...(["fr", "en"] as const).map((l) => ({ name: `app (${l})`, texts: strings(app[l]), words: BETTING_WORDS })),
    ...(["fr", "en"] as const).map((l) => ({ name: `site (${l})`, texts: strings(web[l]), words: BETTING_WORDS })),
    ...Object.entries(facts.notifications).map(([l, kinds]) => ({
      name: `notifications du worker (${l})`,
      texts: strings(kinds),
      words: BETTING_WORDS,
    })),
    {
      name: "fiches des stores",
      texts: Object.entries(listings).filter(([k]) => !k.endsWith("_url")),
      words: [...BETTING_WORDS, ...STORE_WORDS],
      clean: withoutClubNames,
    },
  ];

  const findings: Finding[] = [
    ...checkTexts(texts).list,
    ...checkObligations(sources).list,
    ...checkPaywall(sources).list,
    ...checkIos(introspect(), dependencies, locales).list,
    ...checkQuestionnaires(read(join(REPO, "docs/stores/questionnaires.md")), facts.user_tables, dependencies).list,
    ...(await checkSite(site, (url) => fetch(url, { redirect: "follow" }))).list,
  ];

  const date = new Date().toISOString();
  const report = renderReport(findings, {
    date: date.slice(0, 16).replace("T", " ") + " UTC",
    inputs: [
      "configuration iOS : variante production, résolue par `expo config --type introspect`",
      "serveur : modèles SQLAlchemy et textes des notifications (`services/api/scripts/store_prereview_facts.py`)",
      site ? `site en ligne : ${site}` : "site en ligne : non vérifié (sans --site)",
    ],
  });
  mkdirSync(out, { recursive: true });
  const path = join(out, `rapport-${date.slice(0, 19).replace(/[-:]/g, "").replace("T", "-")}.md`);
  writeFileSync(path, report, "utf8");

  const { errors, warnings, ok } = summary(findings);
  for (const f of findings.filter((x) => x.level !== "ok")) {
    console.log(`${f.level === "error" ? "ERREUR" : "à vérifier"}  ${f.area} : ${f.message}`);
  }
  console.log(`\n${errors} erreur(s), ${warnings} point(s) à vérifier, ${ok} contrôle(s) passé(s)`);
  console.log(`Rapport : ${path}`);
  process.exitCode = errors ? 1 : 0;
}

main().catch((e: unknown) => {
  console.error(`pré-revue interrompue : ${(e as Error).message}`);
  process.exitCode = 2;
});
