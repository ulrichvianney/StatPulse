// Fiches des stores (apps/mobile/store, format fastlane) : limites de chaque champ et règles de
// contenu (DESIGN.md, CLAUDE.md). Aucun vocabulaire de pari, aucune promesse de résultat ;
// la mention 18+ et « sans garantie » sont toujours présentes.
// L'app n'a pas les types de Node (et ne doit pas les avoir : ses globales diffèrent) : fs est
// chargé par require sous un type minimal, __dirname est fourni par Jest.
// eslint-disable-next-line @typescript-eslint/no-require-imports
const { readFileSync } = require("fs") as { readFileSync: (path: string, encoding: "utf8") => string };
declare const __dirname: string;

const ROOT = `${__dirname}/../store`;
const LOCALES = ["fr-FR", "en-US"] as const;

// limites des consoles (caractères ; mots-clés Apple : octets UTF-8)
const APPLE = { name: 30, subtitle: 30, promotional_text: 170, description: 4000, release_notes: 4000 } as const;
const GOOGLE = { title: 30, short_description: 80, full_description: 4000, "changelogs/default": 500 } as const;
const KEYWORDS_BYTES = 100;

const FORBIDDEN = [
  /\bgagner\b/i,
  /\bgains?\b/i,
  /\bgagnants?\b/i,
  /\bparis?\b/i,
  /\bparier\b/i,
  /\bcotes?\b/i,
  /\bbookmakers?\b/i,
  /\bbet(s|ting)?\b/i,
  /\bodds\b/i,
  /\bwinnings?\b/i,
  /\bwager(s|ing)?\b/i,
  /\bgambl(e|ing)\b/i,
  /\btips?\b/i,
  /\bpicks?\b/i,
  /value bets?/i,
  /sure (bets?|wins?)/i,
  /guarantee(d)? (wins?|profits?)/i,
];

function read(store: "apple" | "google", locale: string, field: string): string {
  return readFileSync(`${ROOT}/${store}/${locale}/${field}.txt`, "utf8").trim();
}

const length = (text: string) => [...text].length;

describe.each(LOCALES)("fiches des stores (%s)", (locale) => {
  const apple = Object.fromEntries(Object.keys(APPLE).map((f) => [f, read("apple", locale, f)]));
  const google = Object.fromEntries(Object.keys(GOOGLE).map((f) => [f, read("google", locale, f)]));
  const keywords = read("apple", locale, "keywords");
  const all = [...Object.values(apple), ...Object.values(google), keywords];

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
      for (const word of FORBIDDEN) expect(text).not.toMatch(word);
    }
  });

  it("rappellent l'âge minimum et l'absence de garantie", () => {
    const noGuarantee = locale === "fr-FR" ? /sans garantie de résultat/ : /no guaranteed outcome/;
    for (const text of [apple.description, google.full_description]) {
      expect(text).toMatch(/18/);
      expect(text).toMatch(noGuarantee);
    }
  });

  it("donnent les liens des conditions et de la confidentialité dans la description Apple", () => {
    const lang = locale.slice(0, 2);
    expect(apple.description).toContain(`/${lang}/legal/terms`);
    expect(apple.description).toContain(`/${lang}/legal/privacy`);
  });

  it("gardent des titres sans emoji ni majuscules d'accroche", () => {
    for (const title of [apple.name, apple.subtitle, google.title]) {
      expect(title).not.toMatch(/\p{Extended_Pictographic}/u);
      expect(title).not.toMatch(/\b[A-ZÀ-Ý]{4,}\b/);
    }
  });
});
