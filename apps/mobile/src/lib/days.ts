// Barre des jours et calendrier de l'écran des matchs (#85). Un jour est une chaîne AAAA-MM-JJ du
// fuseau de l'appareil (heure simulée en démo) ; son nom est calculé à midi UTC du jour
// (`dayDate`), donc juste quel que soit le fuseau. Les semaines commencent le lundi (fr-FR, en-GB).
import { dayDate, dayOffset, shiftDay } from "./matches";
import type { Locale, Messages } from "./messages";

/** Jours de part et d'autre du jour de référence dans la barre. */
export const STRIP_SPAN = 7;

const intlLocale = (locale: Locale) => (locale === "fr" ? "fr-FR" : "en-GB");

const capitalize = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

function fmt(day: string, locale: Locale, options: Intl.DateTimeFormatOptions): string {
  return new Intl.DateTimeFormat(intlLocale(locale), { ...options, timeZone: "UTC" }).format(dayDate(day));
}

/** Jours de la barre : `span` jours avant et après `anchor`. */
export function stripDays(anchor: string, span = STRIP_SPAN): string[] {
  return Array.from({ length: 2 * span + 1 }, (_, i) => shiftDay(anchor, i - span));
}

/** Référence de la barre : aujourd'hui, sauf pour un jour choisi plus loin dans le calendrier. */
export function stripAnchor(day: string, today: string, span = STRIP_SPAN): string {
  return Math.abs(dayOffset(day, today)) <= span ? today : day;
}

/** Référence gardée tant que le jour choisi reste dans la barre : toucher un jour ne la décale pas. */
export function keepAnchor(anchor: string, day: string, today: string, span = STRIP_SPAN): string {
  return Math.abs(dayOffset(day, anchor)) <= span ? anchor : stripAnchor(day, today, span);
}

/** Hier, Aujourd'hui, Demain, sinon le jour abrégé ; puis la date courte, et la phrase lue. */
export function dayChip(day: string, today: string, locale: Locale, t: Messages["matches"]) {
  const rel = dayOffset(day, today);
  const relative = rel === 0 ? t.today : rel === -1 ? t.yesterday : rel === 1 ? t.tomorrow : null;
  const long = fmt(day, locale, { weekday: "long", day: "numeric", month: "long" });
  return {
    top: relative ?? capitalize(fmt(day, locale, { weekday: "short" })),
    bottom: fmt(day, locale, { day: "numeric", month: "short" }),
    spoken: relative ? `${relative}, ${long}` : capitalize(long),
  };
}

/** Mois AAAA-MM d'un jour. */
export const monthOf = (day: string) => day.slice(0, 7);

/** Mois décalé de `n` (négatif : vers le passé). */
export function shiftMonth(month: string, n: number): string {
  const [y, m] = month.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1 + n, 1)).toISOString().slice(0, 7);
}

/** Premier et dernier jour d'un mois. */
export function monthBounds(month: string): { from: string; to: string } {
  const [y, m] = month.split("-").map(Number);
  const last = new Date(Date.UTC(y, m, 0)).getUTCDate();
  return { from: `${month}-01`, to: `${month}-${String(last).padStart(2, "0")}` };
}

/** Cases du mois, par semaines du lundi au dimanche : `null` hors du mois. */
export function monthCells(month: string): (string | null)[] {
  const { from, to } = monthBounds(month);
  const lead = (dayDate(from).getUTCDay() + 6) % 7; // lundi = 0
  const cells: (string | null)[] = Array.from({ length: lead }, () => null);
  for (let day = from; day <= to; day = shiftDay(day, 1)) cells.push(day);
  while (cells.length % 7) cells.push(null);
  return cells;
}

/** « Décembre 2025 » / « December 2025 ». */
export function monthTitle(month: string, locale: Locale): string {
  return capitalize(fmt(`${month}-15`, locale, { month: "long", year: "numeric" }));
}

/** Initiales des jours, du lundi au dimanche (« L M M J V S D »). */
export function weekdayInitials(locale: Locale): string[] {
  // le 1er janvier 2024 est un lundi
  return Array.from({ length: 7 }, (_, i) => fmt(shiftDay("2024-01-01", i), locale, { weekday: "narrow" }));
}

/** Phrase lue d'une case du calendrier : « Samedi 27 décembre, 12 matchs » (« Aujourd'hui, … »). */
export function calendarDayLabel(
  day: string,
  count: number | undefined,
  today: string,
  locale: Locale,
  t: Messages["calendar"],
): string {
  const long = fmt(day, locale, { weekday: "long", day: "numeric", month: "long" });
  // comme la barre des jours : « Aujourd'hui, samedi 27 décembre »
  const name = day === today ? `${t.today}, ${long}` : capitalize(long);
  if (count === undefined) return name;
  return `${name}, ${count === 0 ? t.noMatch : count === 1 ? t.oneMatch : t.manyMatches.replace("{n}", String(count))}`;
}
