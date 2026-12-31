// Ce que Google et Apple exigent de toute app avec compte et abonnement : suppression du compte
// dans l'app et sur le web, mentions 18+, pages légales et d'assistance, paywall complet
// (formules, prix du store, restauration, renouvellement automatique, liens légaux).
import { Findings } from "./findings.ts";
import { strings } from "./texts.ts";

type Texts = Record<string, unknown>;

export type Sources = {
  /** textes de l'app (src/lib/messages.ts) */
  app: { fr: Texts; en: Texts };
  /** textes du site (apps/web/src/lib/messages.ts) */
  web: { fr: Texts; en: Texts };
  /** sources de l'app : chemin relatif à apps/mobile → contenu */
  appFiles: Record<string, string>;
  /** pages du site présentes (chemins relatifs à apps/web/src/app) */
  webPages: readonly string[];
  /** fiches des stores : « apple/fr-FR/description » → texte */
  listings: Record<string, string>;
  /** docs/stores/questionnaires.md (absent : non lu) */
  questionnaires?: string;
};

const ACCOUNT = "src/app/(tabs)/account.tsx";
const SESSION = "src/lib/session.ts";
const VIP = "src/app/vip.tsx";
const LANGS = { fr: "fr-FR", en: "en-US" } as const;
const DRAFT = /\[(?:À COMPLÉTER|TO BE COMPLETED)[^\]]*\]/u;
const ADULT = /18 ans et plus|\(18\+\)|18\+/u;

const PLACEHOLDER = "[DOMAINE]";
const HOSTNAME = /^(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}$/;

/** Domaine d'une URL `https://<domaine><path>` du site (`[DOMAINE]` tant qu'il n'est pas acheté), sinon null. */
export function siteHost(url: string | undefined, path: string): string | null {
  if (!url?.startsWith("https://") || !url.endsWith(path)) return null;
  const host = url.slice("https://".length, url.length - path.length);
  return host === PLACEHOLDER || HOSTNAME.test(host) ? host : null;
}

function get(texts: Texts, path: string): string {
  let value: unknown = texts;
  for (const key of path.split(".")) value = (value as Record<string, unknown> | undefined)?.[key];
  return typeof value === "string" ? value : "";
}

export function checkObligations(s: Sources): Findings {
  const f = new Findings("Obligations des stores");
  const file = (path: string) => s.appFiles[path] ?? "";

  f.check(
    file(ACCOUNT).includes("deleteAccount(") &&
      file(ACCOUNT).includes('testID="delete-start"') &&
      file(SESSION).includes('api.DELETE("/v1/me")'),
    "suppression du compte dans l'app (Compte → Supprimer mon compte, DELETE /v1/me)",
  );
  f.check(
    s.webPages.includes("[lang]/account-deletion/page.tsx") &&
      s.webPages.includes("[lang]/account-deletion/confirm/page.tsx"),
    "suppression du compte sur le site, sans l'app (/account-deletion, exigée par Google)",
  );

  const hosts = new Set<string>();
  for (const lang of ["fr", "en"] as const) {
    const t = s.app[lang];
    f.check(ADULT.test(get(t, "account.adultNotice")), `inscription : mention 18+ (${lang})`);
    f.check(ADULT.test(get(t, "vip.legal")), `paywall : mention 18+ (${lang})`);
    for (const store of ["apple", "google"] as const) {
      const key = `${store}/${LANGS[lang]}/${store === "apple" ? "description" : "full_description"}`;
      f.check(ADULT.test(s.listings[key] ?? ""), `fiche ${key} : mention 18+`);
    }
    for (const page of ["terms", "privacy"] as const) {
      f.check(get(t, `legal.${page}.body`).length > 0, `page « ${page} » dans l'app (${lang})`);
    }
    const support = s.listings[`apple/${LANGS[lang]}/support_url`]?.trim();
    const supportHost = siteHost(support, `/${lang}/support`);
    f.check(
      supportHost !== null,
      `URL d'assistance Apple (${lang}) : ${support ?? "absente"} (attendu : https://<domaine en minuscules>/${lang}/support)`,
    );
    const privacy = s.listings[`apple/${LANGS[lang]}/privacy_url`]?.trim();
    const privacyHost = siteHost(privacy, `/${lang}/legal/privacy`);
    f.check(
      privacyHost !== null,
      `URL de confidentialité Apple (${lang}) : ${privacy ?? "absente"} (attendu : https://<domaine en minuscules>/${lang}/legal/privacy)`,
    );
    if (supportHost !== null) hosts.add(supportHost);
    if (privacyHost !== null) hosts.add(privacyHost);
  }
  f.check(hosts.size <= 1, `URL d'assistance et de confidentialité Apple sur un seul domaine : ${[...hosts].join(", ")}`);
  f.check(s.webPages.includes("[lang]/support/page.tsx"), "page d'assistance /support sur le site");
  f.check(s.webPages.includes("[lang]/legal/[doc]/page.tsx"), "pages légales sur le site (/legal/privacy, /legal/terms)");
  if ([...Object.values(s.listings), s.questionnaires ?? ""].some((text) => text.includes(PLACEHOLDER))) {
    f.warn(
      "[DOMAINE] reste à remplacer par le domaine dans les fiches et les questionnaires, une fois le domaine acheté",
    );
  }

  // brouillons juridiques : décision et rédaction à la charge de l'éditeur, pas du code
  for (const [name, texts] of [
    ["app", s.app.fr],
    ["site", s.web.fr],
  ] as const) {
    const drafts = strings(texts).filter(([, text]) => DRAFT.test(text));
    if (drafts.length) {
      f.warn(
        `${name} : ${drafts.length} texte(s) juridique(s) encore « [À COMPLÉTER] » (${drafts
          .slice(0, 4)
          .map(([p]) => p)
          .join(", ")}${drafts.length > 4 ? "…" : ""}), à finaliser avant la soumission`,
      );
    } else f.ok(`${name} : aucun texte juridique à compléter`);
  }
  return f;
}

export function checkPaywall(s: Sources): Findings {
  const f = new Findings("Paywall (écran VIP)");
  const vip = s.appFiles[VIP] ?? "";
  for (const lang of ["fr", "en"] as const) {
    const t = s.app[lang];
    for (const plan of ["WEEKLY", "MONTHLY", "ANNUAL"]) {
      f.check(get(t, `vip.plans.${plan}.name`).length > 0, `formule ${plan} nommée (${lang})`);
    }
    const legal = get(t, "vip.legal");
    f.check(
      (lang === "fr" ? /renouvel/i : /renew/i).test(legal) && /24 h/.test(legal),
      `renouvellement automatique et résiliation 24 h avant, annoncés (${lang})`,
    );
    f.check(get(t, "vip.restore").length > 0, `bouton de restauration libellé (${lang})`);
    if (/09 74 75 13 13/.test(legal)) {
      f.warn(
        `numéro d'aide français (09 74 75 13 13) sur le paywall (${lang}) : à adapter aux pays de lancement avec les textes légaux`,
      );
    }
  }
  f.check(/\{p\.price\}/.test(vip), "prix affiché tel que le donne le store (aucun prix écrit en dur)");
  f.check(vip.includes('testID="vip-restore"') && vip.includes("restore()"), "restauration des achats sur le paywall");
  f.check(
    vip.includes('page: "terms"') && vip.includes('page: "privacy"'),
    "liens des conditions d'utilisation et de la confidentialité sur le paywall (Apple 3.1.2)",
  );
  return f;
}
