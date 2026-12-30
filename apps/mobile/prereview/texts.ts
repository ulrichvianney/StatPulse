// Textes montrés aux utilisateurs et aux équipes de revue : aucun vocabulaire de pari ni promesse
// de gains (CLAUDE.md, DESIGN.md), avec la liste commune de test/forbidden-words.ts.
import { Findings } from "./findings.ts";

/** Toutes les chaînes d'un objet de traductions, avec leur chemin (« vip.legal »). */
export function strings(value: unknown, path = ""): [string, string][] {
  if (typeof value === "string") return [[path, value]];
  if (Array.isArray(value)) return value.flatMap((v, i) => strings(v, `${path}[${i}]`));
  if (value && typeof value === "object") {
    return Object.entries(value).flatMap(([k, v]) => strings(v, path ? `${path}.${k}` : k));
  }
  return [];
}

export type TextSource = {
  /** ex. « app (fr) », « fiche Apple fr-FR/description » */
  name: string;
  texts: [string, string][];
  words: readonly RegExp[];
  /** retire ce qui est permis avant le contrôle (noms de clubs) */
  clean?: (text: string) => string;
};

export function checkTexts(sources: readonly TextSource[]): Findings {
  const f = new Findings("Textes sans vocabulaire de pari");
  for (const source of sources) {
    const hits: string[] = [];
    for (const [path, raw] of source.texts) {
      const text = source.clean ? source.clean(raw) : raw;
      for (const word of source.words) {
        const match = word.exec(text);
        if (match) hits.push(`${path || "(texte)"} : « ${match[0]} »`);
      }
    }
    if (hits.length) f.error(`${source.name} : ${hits.join(" ; ")}`);
    else f.ok(`${source.name} : ${source.texts.length} texte(s) contrôlé(s)`);
  }
  return f;
}
