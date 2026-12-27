// Fiches des stores (apps/mobile/store, format fastlane) : limites de chaque champ et règles de
// contenu (DESIGN.md, CLAUDE.md). Aucun vocabulaire de pari, aucune promesse de résultat ;
// la mention 18+ et « sans garantie » sont toujours présentes.
// L'app n'a pas les types de Node (et ne doit pas les avoir : ses globales diffèrent) : fs est
// chargé par require sous un type minimal, __dirname est fourni par Jest.
import { BETTING_WORDS, word } from "../test/forbidden-words";

// eslint-disable-next-line @typescript-eslint/no-require-imports
const { readFileSync, readdirSync } = require("fs") as {
  readFileSync: (path: string, encoding: "utf8") => string;
  readdirSync: (path: string) => string[];
};
declare const __dirname: string;

const ROOT = `${__dirname}/../store`;
const LOCALES = ["fr-FR", "en-US"] as const;

// limites des consoles (caractères ; mots-clés Apple : octets UTF-8)
const APPLE = { name: 30, subtitle: 30, promotional_text: 170, description: 4000, release_notes: 4000 } as const;
const GOOGLE = { title: 30, short_description: 80, full_description: 4000, "changelogs/default": 500 } as const;
const APPLE_URLS = ["support_url", "privacy_url"] as const;
const KEYWORDS_BYTES = 100;

// interdits propres aux fiches, en plus du vocabulaire de pari commun à l'app
const STORE_ONLY = [
  word("paris?"), // « Paris Saint-Germain » est retiré avant le contrôle
  word("gagnant(?:e|s|es)?"),
  word("jeux d'argent"),
  word("tips?"),
  word("picks?"),
  word("gambl(?:e|ing)"),
  word("wager(?:s|ing)?"),
  word("value bets?"),
  word("pronos?"),
  /(?<!sans )garanti/iu, // seule « sans garantie de résultat » est admise
  /(?<!no )guarantee/iu, // seule « no guaranteed outcome » est admise
];
const FORBIDDEN = [...BETTING_WORDS, ...STORE_ONLY];
const withoutClubNames = (text: string) => text.replace(/Paris Saint-Germain/g, "");

function read(store: "apple" | "google", locale: string, field: string): string {
  return readFileSync(`${ROOT}/${store}/${locale}/${field}.txt`, "utf8").trim();
}

const length = (text: string) => [...text].length;

describe.each(LOCALES)("fiches des stores (%s)", (locale) => {
  const lang = locale.slice(0, 2);
  const apple = Object.fromEntries(Object.keys(APPLE).map((f) => [f, read("apple", locale, f)]));
  const google = Object.fromEntries(Object.keys(GOOGLE).map((f) => [f, read("google", locale, f)]));
  const keywords = read("apple", locale, "keywords");
  const appleTexts = [...Object.values(apple), keywords];
  const googleTexts = Object.values(google);
  const all = [...appleTexts, ...googleTexts];

  it("n'ont que les fichiers attendus, tous contrôlés ici", () => {
    const appleFiles = [...Object.keys(APPLE), "keywords", ...APPLE_URLS].map((f) => `${f}.txt`);
    expect(readdirSync(`${ROOT}/apple/${locale}`).sort()).toEqual(appleFiles.sort());
    expect(readdirSync(`${ROOT}/google/${locale}`).sort()).toEqual(
      ["changelogs", "full_description.txt", "short_description.txt", "title.txt"].sort(),
    );
    expect(readdirSync(`${ROOT}/google/${locale}/changelogs`)).toEqual(["default.txt"]);
  });

  it("respectent les limites de chaque champ", () => {
    for (const [field, max] of Object.entries(APPLE)) {
      expect(length(apple[field])).toBeGreaterThan(0);
      expect([field, length(apple[field]) <= max]).toEqual([field, true]);
    }
    for (const [field, max] of Object.entries(GOOGLE)) {
      expect(length(google[field])).toBeGreaterThan(0);
      expect([field, length(google[field]) <= max]).toEqual([field, true]);
    }
  });

  it("ont des mots-clés Apple valides (100 octets, séparés par des virgules, sans doublon)", () => {
    expect(new TextEncoder().encode(keywords).length).toBeLessThanOrEqual(KEYWORDS_BYTES);
    const items = keywords.split(",");
    for (const item of items) expect(item).toMatch(/^\S(.*\S)?$/);
    expect(new Set(items.map((k) => k.toLowerCase())).size).toBe(items.length);
  });

  it("n'emploient aucun mot interdit", () => {
    for (const text of all) {
      for (const pattern of FORBIDDEN) expect(withoutClubNames(text)).not.toMatch(pattern);
    }
  });

  it("gardent « pronostic » hors des titres et des mots-clés", () => {
    for (const text of [apple.name, apple.subtitle, google.title, google.short_description, keywords]) {
      expect(text).not.toMatch(/pronosti|prediction/i);
    }
  });

  it("ne citent pas l'autre store", () => {
    for (const text of appleTexts) expect(text).not.toMatch(word("google|android"));
    for (const text of googleTexts) expect(text).not.toMatch(word("app store|apple|iphone|ios"));
  });

  it("rappellent l'âge minimum et l'absence de garantie", () => {
    const adults = locale === "fr-FR" ? /18 ans et plus/ : /\(18\+\)/;
    const noGuarantee = locale === "fr-FR" ? /sans garantie de résultat/ : /no guaranteed outcome/;
    for (const text of [apple.description, google.full_description]) {
      expect(text).toMatch(adults);
      expect(text).toMatch(noGuarantee);
    }
  });

  it("donnent les liens des conditions et de la confidentialité (Apple, guideline 3.1.2)", () => {
    expect(apple.description).toContain(`/${lang}/legal/terms`);
    expect(apple.description).toContain(`/${lang}/legal/privacy`);
    expect(read("apple", locale, "privacy_url")).toMatch(new RegExp(`^https://\\S+/${lang}/legal/privacy$`));
    expect(read("apple", locale, "support_url")).toMatch(new RegExp(`^https://\\S+/${lang}/support$`));
  });

  it("gardent des titres sans emoji ni majuscules d'accroche", () => {
    for (const title of [apple.name, apple.subtitle, google.title]) {
      expect(title).not.toMatch(/\p{Extended_Pictographic}/u);
      expect(title).not.toMatch(/(?<!\p{L})\p{Lu}{4,}(?!\p{L})/u);
    }
  });
});

describe("liste des mots interdits", () => {
  const matches = (text: string) => FORBIDDEN.some((p) => p.test(withoutClubNames(text)));

  it("reconnaît les mots accentués et les marques, sans faux positif", () => {
    expect(matches("Misez sur ce match")).toBe(true);
    expect(matches("Les meilleures cotes")).toBe(true);
    expect(matches("Code promo Winamax")).toBe(true);
    expect(matches("Nos pronos du jour")).toBe(true);
    expect(matches("Gains garantis")).toBe(true);
    expect(matches("Guaranteed profit")).toBe(true);
    expect(matches("Paris Saint-Germain reçoit Lyon")).toBe(false);
    expect(matches("Analyses à titre informatif, sans garantie de résultat")).toBe(false);
    expect(matches("Information only, with no guaranteed outcome")).toBe(false);
    expect(matches("Côte d'Ivoire, mises à jour, gagné")).toBe(false);
    expect(matches("Doublez votre mise")).toBe(true);
    expect(matches("Offre SportyBet")).toBe(true);
  });
});
