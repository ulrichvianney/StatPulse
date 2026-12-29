// Pages légales (#97) : une version générale par document, complétée pour certains pays par
// des dispositions propres (`legal.countries.byCountry`). Un pays sans version propre suit la
// version générale.
import { fill, type Locale, messages } from "./messages";

export const LEGAL_DOCS = ["notice", "privacy", "terms"] as const;
export type LegalDoc = (typeof LEGAL_DOCS)[number];
export const isLegalDoc = (value: string): value is LegalDoc => (LEGAL_DOCS as readonly string[]).includes(value);

type ByCountry = (typeof messages)["fr"]["legal"]["countries"]["byCountry"];
export type LegalCountry = keyof ByCountry;
type Section = { readonly title: string; readonly body: readonly string[] };

/** Pays qui ont une version propre (mêmes pays en français et en anglais, vérifié par les tests). */
export const LEGAL_COUNTRIES = Object.keys(messages.fr.legal.countries.byCountry) as LegalCountry[];

/** Code ISO d'une adresse (`sn`, `SN`) s'il a une version propre, sinon `null`. */
export function legalCountry(value: string | undefined | null): LegalCountry | null {
  const code = value?.toUpperCase();
  return code && (LEGAL_COUNTRIES as readonly string[]).includes(code) ? (code as LegalCountry) : null;
}

/** Sections d'un document : la version générale, puis les dispositions du pays s'il en a. */
export function legalSections(lang: Locale, doc: LegalDoc, country?: string | null): readonly Section[] {
  const t = messages[lang].legal;
  const code = legalCountry(country);
  if (!code) return t[doc].sections;
  const local = t.countries.byCountry[code];
  return [...t[doc].sections, { title: fill(t.countries.section, { country: local.name }), body: local[doc] }];
}

/** Chemin d'une version (`/fr/legal/privacy` ou `/fr/legal/privacy/sn`). */
export function legalPath(lang: Locale, doc: LegalDoc, country?: LegalCountry | null): string {
  return `/${lang}/legal/${doc}${country ? `/${country.toLowerCase()}` : ""}`;
}
