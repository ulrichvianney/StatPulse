// Formatage des nombres et des dates (règle 8 : stocké en UTC, affiché dans le fuseau de
// l'appareil). `timeZone` n'est passé que par les tests ; l'app laisse le fuseau de l'appareil.
import type { Locale } from "./messages";

const NARROW_NBSP = "\u202f";

const intlLocale = (locale: Locale) => (locale === "fr" ? "fr-FR" : "en-GB");

/** 0,523 -> « 52 % » (fr) / « 52% » (en). Toujours un entier : ce sont des estimations. */
export function percent(probability: number, locale: Locale): string {
  const value = Math.round(probability * 100);
  return locale === "fr" ? `${value}${NARROW_NBSP}%` : `${value}%`;
}

/** Nombre décimal court : 1,72 (fr) / 1.72 (en). */
export function decimal(value: number, locale: Locale, digits = 2): string {
  return new Intl.NumberFormat(intlLocale(locale), {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(value);
}

/** Heure locale « 13:30 ». */
export function time(iso: string, locale: Locale, timeZone?: string): string {
  return new Intl.DateTimeFormat(intlLocale(locale), {
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
    timeZone,
  }).format(new Date(iso));
}

/** « Samedi 20 décembre » / « Saturday 20 December ». */
export function longDay(date: Date, locale: Locale, timeZone?: string): string {
  const text = new Intl.DateTimeFormat(intlLocale(locale), {
    weekday: "long",
    day: "numeric",
    month: "long",
    timeZone,
  }).format(date);
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** « 15 janv. 2025, 18:00 » : date et heure courtes (bandeau démo, horodatages). */
export function shortDateTime(iso: string, locale: Locale, timeZone?: string): string {
  return new Intl.DateTimeFormat(intlLocale(locale), {
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
    timeZone,
  }).format(new Date(iso));
}

/** Jour local AAAA-MM-JJ d'un instant (paramètre `date` de l'API, avec `tz`). */
export function localIsoDay(date: Date, timeZone?: string): string {
  const parts = new Intl.DateTimeFormat("en-CA", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    timeZone,
  }).formatToParts(date);
  const get = (type: string) => parts.find((p) => p.type === type)?.value ?? "";
  return `${get("year")}-${get("month")}-${get("day")}`;
}

/** Fuseau IANA de l'appareil (Europe/Paris). */
export function deviceTimeZone(): string {
  return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
}

/** Empreinte abrégée « 8f3a…c21 ». */
export function shortHash(hash: string): string {
  return hash.length > 10 ? `${hash.slice(0, 4)}…${hash.slice(-3)}` : hash;
}
