// Logique d'affichage des matchs, sans React : noms des compétitions, navigation par jour,
// qualité des données. Tout vient de l'API ; rien n'est estimé ici.
import type { Schemas } from "./api";
import { fill, type Locale, type Messages } from "./messages";

export type FixtureSummary = Schemas["FixtureSummary"];
export type FixtureDetail = Schemas["FixtureDetail"];
export type Prediction = Schemas["Prediction"];
export type Absence = Schemas["AbsenceItem"];

/** Motif d'absence dans la langue de l'app ; le texte d'origine d'API-Sports si son code est inconnu. */
export function absenceReason(absence: Pick<Absence, "reason" | "reason_code">, t: Messages): string | null {
  // un code plus récent que l'app installée n'a pas de traduction : texte d'origine
  const translated = absence.reason_code ? (t.match.absenceReason[absence.reason_code] as string | undefined) : undefined;
  return translated ?? absence.reason ?? null;
}

// Noms affichés (le référentiel garde les noms API-Sports, en anglais)
const COMPETITION_NAMES: Record<string, { fr: string; en: string }> = {
  "UEFA Champions League": { fr: "Ligue des champions", en: "Champions League" },
  "UEFA Europa League": { fr: "Ligue Europa", en: "Europa League" },
  "La Liga": { fr: "Liga", en: "LaLiga" },
  // noms français du fichier de référence du backtest
  "Ligue des champions": { fr: "Ligue des champions", en: "Champions League" },
  "Ligue Europa": { fr: "Ligue Europa", en: "Europa League" },
  Liga: { fr: "Liga", en: "LaLiga" },
};

export function competitionName(name: string, locale: Locale): string {
  return COMPETITION_NAMES[name]?.[locale] ?? name;
}

/** Compétitions présentes dans la liste, dans l'ordre du premier coup d'envoi. */
export function competitionsOf(fixtures: FixtureSummary[]): { id: number; name: string }[] {
  const seen = new Map<number, string>();
  for (const f of fixtures) if (!seen.has(f.competition.id)) seen.set(f.competition.id, f.competition.name);
  return [...seen].map(([id, name]) => ({ id, name }));
}

/** Jour AAAA-MM-JJ décalé de `days` (calendrier, sans fuseau). */
export function shiftDay(day: string, days: number): string {
  const [y, m, d] = day.split("-").map(Number);
  const date = new Date(Date.UTC(y, m - 1, d + days));
  return date.toISOString().slice(0, 10);
}

/** Écart en jours entre deux jours AAAA-MM-JJ. */
export function dayOffset(day: string, today: string): number {
  return Math.round((Date.parse(`${day}T00:00:00Z`) - Date.parse(`${today}T00:00:00Z`)) / 86_400_000);
}

/** Midi UTC du jour : un instant sûr pour afficher son nom quel que soit le fuseau. */
export const dayDate = (day: string) => new Date(`${day}T12:00:00Z`);

export const FINISHED = new Set(["FT", "AET", "PEN"]);

/** Trois lettres pour le blason textuel (« ARS »). */
export function teamCode(name: string): string {
  const letters = name.normalize("NFD").replace(/[^A-Za-z]/g, "");
  return letters.slice(0, 3).toUpperCase();
}

type Quality = Record<string, unknown> | null | undefined;

/** Phrases lisibles de la qualité des données (prompt : « Modèle sans tirs cadrés »…). */
export function qualityNotes(dq: Quality, t: Messages["match"]["quality"]): string[] {
  if (!dq) return [];
  const notes: string[] = [];
  const caps = Array.isArray(dq.confidence_caps) ? (dq.confidence_caps as string[]) : [];
  if (dq.goal_model === "A" || caps.includes("fallback_model_A")) notes.push(t.goalModelA);
  const availability = [dq.absences_availability_home, dq.absences_availability_away];
  if (availability.includes("estimated")) notes.push(t.absencesEstimated);
  else if (dq.absences_known_home === false || dq.absences_known_away === false)
    notes.push(t.absencesUnknown);
  if (dq.lineups_known === false || caps.includes("lineups_unknown_near_kickoff"))
    notes.push(t.lineupsUnknown);
  if (Array.isArray(dq.unknown_teams) && dq.unknown_teams.length > 0) notes.push(t.unknownTeam);
  if (caps.includes("short_history")) notes.push(t.shortHistory);
  if (caps.includes("not_in_previous_season")) notes.push(t.notInPreviousSeason);
  if (caps.includes("elo_map_small")) notes.push(t.eloMapSmall);
  return [...new Set(notes)];
}

/** « +6 » / « −4 » : points arrondis, signe typographique. */
export function signedPoints(points: number, locale: Locale): string {
  const v = Math.round(points * 10) / 10;
  const abs = Math.abs(v).toLocaleString(locale === "fr" ? "fr-FR" : "en-GB");
  if (v === 0) return "0";
  return `${v > 0 ? "+" : "\u2212"}${abs}`;
}

/** Points lus par les lecteurs d'écran : « +6 points », « −0,4 point » (singulier sous 2 en
 * français, pour 1 seulement en anglais). */
export function spokenPoints(points: number, locale: Locale, t: Messages["match"]): string {
  const v = Math.abs(Math.round(points * 10) / 10);
  const singular = locale === "fr" ? v < 2 : v === 1;
  return fill(singular ? t.pointSpoken : t.pointsSpoken, { v: signedPoints(points, locale) });
}

/** Points d'impact par joueur, lus dans les facteurs du pronostic (absents si verrouillé). */
export function playerImpacts(prediction: Prediction | undefined): Map<number, number> {
  const out = new Map<number, number>();
  for (const f of prediction?.factors ?? []) for (const p of f.players ?? []) out.set(p.player_id, p.points);
  return out;
}
