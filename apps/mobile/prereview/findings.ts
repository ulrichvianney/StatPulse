// Constats de la pré-revue des stores (#130) et rapport Markdown.
//
// - erreur : ce que Google ou Apple refuseraient, ou une déclaration fausse. Code de sortie 1.
// - avertissement : à décider ou à vérifier à la main (textes légaux, numéro d'aide…).
// - ok : contrôle passé, gardé dans le rapport pour savoir ce qui a été vérifié.

export type Level = "error" | "warning" | "ok";
export type Finding = { level: Level; area: string; message: string };

export class Findings {
  readonly list: Finding[] = [];
  private readonly area: string;

  constructor(area: string) {
    this.area = area;
  }

  error(message: string) {
    this.list.push({ level: "error", area: this.area, message });
  }

  warn(message: string) {
    this.list.push({ level: "warning", area: this.area, message });
  }

  ok(message: string) {
    this.list.push({ level: "ok", area: this.area, message });
  }

  /** ok si la condition tient, sinon erreur (ou avertissement). */
  check(condition: boolean, message: string, otherwise: "error" | "warning" = "error") {
    this.list.push({ level: condition ? "ok" : otherwise, area: this.area, message });
  }
}

const LABEL: Record<Level, string> = { error: "ERREUR", warning: "à vérifier", ok: "ok" };

export function summary(findings: readonly Finding[]) {
  const count = (level: Level) => findings.filter((f) => f.level === level).length;
  return { errors: count("error"), warnings: count("warning"), ok: count("ok") };
}

/** Rapport : synthèse, erreurs et points à vérifier d'abord, puis chaque contrôle par rubrique. */
export function renderReport(findings: readonly Finding[], meta: { date: string; inputs: string[] }): string {
  const { errors, warnings, ok } = summary(findings);
  const lines = [
    "# Pré-revue des stores (StatPulse)",
    "",
    `Rapport du ${meta.date}, produit par \`pnpm store:prereview\`.`,
    "",
    ...meta.inputs.map((i) => `- ${i}`),
    "",
    `**${errors} erreur(s) bloquante(s), ${warnings} point(s) à vérifier, ${ok} contrôle(s) passé(s).**`,
    "",
  ];
  for (const level of ["error", "warning"] as const) {
    const items = findings.filter((f) => f.level === level);
    if (!items.length) continue;
    lines.push(level === "error" ? "## Erreurs bloquantes" : "## À vérifier ou à décider", "");
    for (const f of items) lines.push(`- **${f.area}** : ${f.message}`);
    lines.push("");
  }
  lines.push("## Détail des contrôles", "");
  for (const area of [...new Set(findings.map((f) => f.area))]) {
    lines.push(`### ${area}`, "");
    for (const f of findings.filter((x) => x.area === area)) lines.push(`- ${LABEL[f.level]} : ${f.message}`);
    lines.push("");
  }
  return lines.join("\n");
}
