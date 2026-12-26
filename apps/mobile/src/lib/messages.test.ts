// Règles de contenu (DESIGN.md, CLAUDE.md) : aucun vocabulaire de pari ni de promesse de
// résultat dans les textes de l'app, en français comme en anglais.
import { messages } from "./messages";

const FORBIDDEN = [
  /\bgagner\b/i,
  /\bgains?\b/i,
  /paris? s[uû]rs?/i,
  /battre les bookmakers/i,
  /\bparier\b/i,
  /\bcotes?\b/i,
  /\bbet(s|ting)?\b/i,
  /\bwinnings?\b/i,
  /beat the bookmakers?/i,
  /\bodds\b/i,
  /sure (bet|win)/i,
  /guarantee(d)? (win|profit)/i,
];

function strings(value: unknown): string[] {
  if (typeof value === "string") return [value];
  if (value && typeof value === "object") return Object.values(value).flatMap(strings);
  return [];
}

function keys(value: unknown, prefix = ""): string[] {
  if (value && typeof value === "object") {
    return Object.entries(value).flatMap(([k, v]) => keys(v, `${prefix}${k}.`));
  }
  return [prefix];
}

describe("traductions", () => {
  it.each(["fr", "en"] as const)("n'emploient aucun mot interdit (%s)", (locale) => {
    for (const text of strings(messages[locale])) {
      for (const word of FORBIDDEN) expect(text).not.toMatch(word);
    }
  });

  it("ont les mêmes clés en français et en anglais", () => {
    expect(keys(messages.en).sort()).toEqual(keys(messages.fr).sort());
  });
});
