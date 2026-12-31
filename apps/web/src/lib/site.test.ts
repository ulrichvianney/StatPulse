import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { COMPETITIONS, competitionByBacktestName } from "./competitions";
import { binLabel, decimal, percent } from "./format";
import { LEGAL_COUNTRIES, legalCountry, legalPath, legalSections } from "./legal";
import { fill, messages } from "./messages";
import { preferredLocale } from "./negotiate";
import { PUBLIC_PATHS, supportEmail } from "./site";

// Libellés de l'app cités par la page d'assistance. Chemin non littéral : l'image Docker du site
// ne contient pas apps/mobile, et `next build` ne doit pas suivre cet import (vitest seul le fait).
type AppLabels = {
  vip: { restore: string };
  account: { forgot: string; modes: { login: string }; deletion: { button: string }; feedback: { entry: string } };
};
const MOBILE_MESSAGES = new URL("../../../mobile/src/lib/messages.ts", import.meta.url).href;
const appLabels = async () => ((await import(MOBILE_MESSAGES)) as { messages: Record<"fr" | "en", AppLabels> }).messages;

// Règles de contenu (DESIGN.md, CLAUDE.md) : aucun vocabulaire de pari ni de promesse de résultat.
const FORBIDDEN = [
  /\bgagner\b/i,
  /\bgains?\b/i,
  /paris? s[uû]rs?/i,
  /battre les bookmakers/i,
  /\bparier\b/i,
  /\bcotes?\b/i,
  /\bbookmakers?\b/i,
  /\bbet(s|ting)?\b/i,
  /\bodds\b/i,
  /\bwinnings?\b/i,
  /beat the bookmakers/i,
  /\bsure (bets?|wins?)\b/i,
  /value bets?/i,
];

function strings(value: unknown, path = ""): [string, string][] {
  if (typeof value === "string") return [[path, value]];
  if (Array.isArray(value)) return value.flatMap((v, i) => strings(v, `${path}[${i}]`));
  if (value && typeof value === "object") return Object.entries(value).flatMap(([k, v]) => strings(v, path ? `${path}.${k}` : k));
  return [];
}

describe("textes du site", () => {
  it("pages légales par pays : version générale, puis dispositions du pays ; sinon la version générale (#97)", () => {
    expect(LEGAL_COUNTRIES).toEqual(["CI", "SN", "CM"]);
    expect(Object.keys(messages.en.legal.countries.byCountry)).toEqual(LEGAL_COUNTRIES);
    expect(legalCountry("sn")).toBe("SN");
    expect(legalCountry("FR")).toBeNull();
    expect(legalCountry(undefined)).toBeNull();
    for (const doc of ["notice", "privacy", "terms"] as const) {
      const general = messages.fr.legal[doc].sections;
      expect(legalSections("fr", doc, "FR")).toEqual(general);
      expect(legalSections("fr", doc)).toEqual(general);
      const sn = legalSections("fr", doc, "SN");
      expect(sn.slice(0, general.length)).toEqual(general);
      expect(sn.at(-1)?.title).toBe("Dispositions propres au pays : Sénégal");
      expect(legalSections("en", doc, "CM").at(-1)?.title).toBe("Country-specific provisions: Cameroon");
    }
    expect(legalPath("fr", "privacy", "CI")).toBe("/fr/legal/privacy/ci");
    expect(PUBLIC_PATHS).toContain("/legal/terms/sn");
  });

  it("politique de confidentialité : la durée de conservation des avis est celle du serveur (#100)", () => {
    const settings = readFileSync(new URL("../../../../packages/py/core/src/statpulse_core/settings.py", import.meta.url), "utf8");
    const months = Number(/feedback_retention_months: int = Field\(default=(\d+)/.exec(settings)?.[1]);
    expect(months).toBe(12); // double verrou voulu : changer la durée, c'est aussi revoir la politique
    const privacy = (locale: "fr" | "en") => strings(messages[locale].legal.privacy).map(([, text]) => text).join(" ");
    expect(privacy("fr")).toContain(`${months} mois après leur réception`);
    expect(privacy("en")).toContain(`${months} months after it is received`);
  });

  it("ont la même forme en français et en anglais", () => {
    const keys = (m: unknown) => strings(m).map(([p]) => p);
    expect(keys(messages.en)).toEqual(keys(messages.fr));
  });

  it.each(["fr", "en"] as const)("n'emploient aucun mot interdit (%s)", (locale) => {
    for (const [path, text] of strings(messages[locale])) {
      for (const word of FORBIDDEN) expect(`${path}: ${text}`).not.toMatch(word);
    }
  });

  it("annoncent 18+ et « informatif, sans garantie »", () => {
    expect(messages.fr.footer.adults).toMatch(/18 ans/);
    expect(messages.fr.footer.informative).toMatch(/informatif, sans garantie/);
    expect(messages.en.footer.informative).toMatch(/no guarantee/);
  });

  it("remplacent les variables", () => {
    expect(fill("{n} matchs, {x}", { n: 3 })).toBe("3 matchs, {x}");
  });
});

describe("fichier de référence du backtest", () => {
  const reference = JSON.parse(
    readFileSync(new URL("../../../../data/reference/backtest_reference.json", import.meta.url), "utf8"),
  ) as { by_competition: { competition: string }[]; notes: string[]; all_matches: { high_confidence: { threshold: number } } };
  const sources = ["../app/[lang]/track-record/page.tsx", "../app/[lang]/competitions/[slug]/page.tsx"].map((f) =>
    readFileSync(new URL(f, import.meta.url), "utf8"),
  );

  it("n'affiche pas ses textes de travail (notes, méthode) tels quels", () => {
    for (const source of sources) expect(source).not.toMatch(/\b(b|bt|data)\.(notes|method)\b/);
  });

  it("chaque note du fichier a sa reformulation, en français et en anglais", () => {
    expect(messages.fr.track.notes).toHaveLength(reference.notes.length);
    expect(messages.en.track.notes).toHaveLength(reference.notes.length);
  });

  it("seuil de confiance lu dans le fichier, jamais écrit en dur", () => {
    expect(reference.all_matches.high_confidence.threshold).toBeGreaterThan(0);
    for (const source of sources) expect(source).not.toMatch(/percent\(0\.\d+/);
  });

  it("n'affiche aucun nom de compétition brut : chacun a son nom traduit", () => {
    for (const c of reference.by_competition) expect(competitionByBacktestName(c.competition)).toBeDefined();
  });
});

describe("langue préférée", () => {
  it("choisit l'anglais seulement s'il passe avant le français", () => {
    expect(preferredLocale("en-GB,en;q=0.9,fr;q=0.8")).toBe("en");
    expect(preferredLocale("fr-FR,fr;q=0.9,en;q=0.8")).toBe("fr");
    expect(preferredLocale("de-DE,en;q=0.5")).toBe("en");
    expect(preferredLocale("de-DE")).toBe("fr");
    expect(preferredLocale("de, en;q=0")).toBe("fr"); // q=0 : refusé
    expect(preferredLocale(null)).toBe("fr");
  });
});

describe("formatage", () => {
  it("suit la langue", () => {
    expect(percent(0.531, "fr")).toMatch(/^53\s?%$/u);
    expect(percent(0.531, "en")).toBe("53%");
    expect(decimal(0.9772, "fr", 4)).toBe("0,9772");
    expect(binLabel("20-30 %", "fr")).toBe("20-30\u202f%");
    expect(binLabel("20-30 %", "en")).toBe("20-30%");
  });
});

describe("assistance", () => {
  it("adresse de contact lue dans SUPPORT_EMAIL, ignorée si elle est mal formée", () => {
    const before = process.env.SUPPORT_EMAIL;
    try {
      process.env.SUPPORT_EMAIL = " support@statpulse.example ";
      expect(supportEmail()).toBe("support@statpulse.example");
      for (const bad of ["", "support", "a b@c.d", "<x@y.z>", "x@y", "a@b.co?body=x", "a@b.co#x", "a&b@c.co"]) {
        process.env.SUPPORT_EMAIL = bad;
        expect(supportEmail()).toBeNull();
      }
    } finally {
      if (before === undefined) delete process.env.SUPPORT_EMAIL;
      else process.env.SUPPORT_EMAIL = before;
    }
  });

  it("l'URL d'assistance des fiches Apple mène à une page du site", () => {
    expect(PUBLIC_PATHS).toContain("/support");
    for (const [store, lang] of [["fr-FR", "fr"], ["en-US", "en"]]) {
      const url = readFileSync(new URL(`../../../mobile/store/apple/${store}/support_url.txt`, import.meta.url), "utf8").trim();
      expect(url).toMatch(new RegExp(`^https://(\\[DOMAINE\\]|([a-z0-9-]+\\.)+[a-z]{2,})/${lang}/support$`));
    }
  });

  it.each(["fr", "en"] as const)("cite les libellés de l'app tels qu'ils sont (%s)", async (locale) => {
    const t = messages[locale].support;
    expect(t.contact.split("{email}")).toHaveLength(2); // une seule fois : la page coupe le texte autour
    const text = strings(t).map(([, v]) => v).join(" ");
    const app = (await appLabels())[locale];
    for (const label of [app.vip.restore, app.account.deletion.button, app.account.feedback.entry, app.account.forgot, app.account.modes.login]) {
      expect(text).toContain(label);
    }
    expect(text).toContain(locale === "fr" ? "Abonnements" : "Subscriptions");
  });
});

describe("sitemap", () => {
  it("contient chaque compétition et les pages légales, jamais le back-office", () => {
    for (const c of COMPETITIONS) expect(PUBLIC_PATHS).toContain(`/competitions/${c.slug}`);
    expect(PUBLIC_PATHS).toContain("/account-deletion");
    expect(PUBLIC_PATHS.some((p) => p.startsWith("/admin"))).toBe(false);
  });
});
