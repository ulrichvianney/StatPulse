// Formatage des nombres et des dates selon la langue (même rendu que l'app).
import type { Locale } from "./messages";

const TAG: Record<Locale, string> = { fr: "fr-FR", en: "en-GB" };

export const tag = (locale: Locale) => TAG[locale];

/** 0.531 -> « 53 % » (fr) / « 53% » (en). */
export function percent(value: number, locale: Locale): string {
  return new Intl.NumberFormat(TAG[locale], { style: "percent", maximumFractionDigits: 0 }).format(value);
}

/** 0.9772 -> « 0,9772 » (fr). */
export function decimal(value: number, locale: Locale, digits: number): string {
  return new Intl.NumberFormat(TAG[locale], { minimumFractionDigits: digits, maximumFractionDigits: digits }).format(value);
}

export function integer(value: number, locale: Locale): string {
  return new Intl.NumberFormat(TAG[locale]).format(value);
}

/** Date UTC (jour du journal, date de la démo) : jamais décalée par le fuseau du serveur. */
export function utcDate(iso: string, locale: Locale, withTime = false): string {
  return new Intl.DateTimeFormat(TAG[locale], {
    day: "numeric",
    month: "long",
    year: "numeric",
    ...(withTime ? { hour: "2-digit", minute: "2-digit" } : {}),
    timeZone: "UTC",
  }).format(new Date(iso));
}

/** Libellé de tranche du fichier de référence (« 20-30 % ») selon la langue. */
export function binLabel(bin: string, locale: Locale): string {
  return bin.replace(" %", locale === "fr" ? "\u202f%" : "%");
}
