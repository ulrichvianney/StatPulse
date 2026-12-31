// Pages légales par pays (#97) : la version générale, puis les dispositions du pays du compte
// (sinon de la région de l'appareil). Un pays sans version propre suit la version générale.
import { fill, type Messages } from "./messages";

export const LEGAL_PAGES = ["methodology", "terms", "privacy", "legal"] as const;
export type LegalPage = (typeof LEGAL_PAGES)[number];
type Provisions = Messages["legalCountries"]["SN"];

/** Nom du pays pour les lecteurs d'écran (« Sénégal » plutôt que « S N ») ; le code à défaut. */
export function countryName(t: Messages, code: string): string {
  return (t.legalCountries as unknown as Partial<Record<string, Provisions>>)[code.toUpperCase()]?.name ?? code;
}

/** Dispositions propres au pays pour une page légale, ou `null` (méthodologie, pays sans version). */
export function countryProvisions(
  t: Messages,
  page: LegalPage,
  country: string | null | undefined,
): { title: string; body: string } | null {
  if (page === "methodology" || !country) return null;
  const code = country.toUpperCase();
  const local = (t.legalCountries as unknown as Partial<Record<string, Provisions>>)[code];
  return local ? { title: fill(t.legalCountries.section, { country: local.name }), body: local[page] } : null;
}

/** Pays pour la version légale : celui du compte, sinon la région de l'appareil. */
export function legalCountryOf(account: string | null | undefined, region: string | null | undefined): string | null {
  for (const code of [account, region]) if (code && /^[A-Za-z]{2}$/.test(code)) return code.toUpperCase();
  return null;
}
