// Règles de contenu (DESIGN.md, CLAUDE.md) : aucun vocabulaire de pari ni de promesse de
// résultat dans les textes de l'app, en français comme en anglais.
import { BETTING_WORDS } from "../../test/forbidden-words";
import { messages } from "./messages";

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
      for (const word of BETTING_WORDS) expect(text).not.toMatch(word);
    }
  });

  it("ont les mêmes clés en français et en anglais", () => {
    expect(keys(messages.en).sort()).toEqual(keys(messages.fr).sort());
  });
});
