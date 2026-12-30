import { COMPETITIONS } from "./competitions";
import { LEGAL_COUNTRIES, LEGAL_DOCS } from "./legal";

// Adresse publique du site (métadonnées, sitemap) : `SITE_URL`, domaine à définir.
export const SITE_URL = process.env.SITE_URL ?? "http://localhost:3000";

/** Adresse publique de l'API (`PUBLIC_API_URL`, sinon celle du serveur), avec `/v1`. À lire
 * dans une partie dynamique de la page (après `connection()`), jamais dans la partie pré-rendue. */
export function publicApiBase(): string {
  return `${(process.env.PUBLIC_API_URL || process.env.API_URL || "http://localhost:8000").replace(/\/+$/, "")}/v1`;
}

/** Adresse de contact de la page d'assistance (`SUPPORT_EMAIL`), ou null si elle est absente ou
 * mal formée. Comme `publicApiBase`, à lire après `connection()`. */
export function supportEmail(): string | null {
  const value = (process.env.SUPPORT_EMAIL ?? "").trim();
  // caractères d'une adresse ordinaire seulement : ni « ? », ni « & », ni « # » dans le lien mailto:
  return /^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$/.test(value) ? value : null;
}

/** Alternates hreflang d'une page (chemin sans la langue, ex. « /track-record »). */
export function alternates(lang: string, path: string) {
  const suffix = path === "/" ? "" : path;
  return {
    canonical: `/${lang}${suffix}`,
    languages: { fr: `/fr${suffix}`, en: `/en${suffix}`, "x-default": `/fr${suffix}` },
  };
}

/** Pages publiques (sans la langue), pour le sitemap et les tests. */
export const PUBLIC_PATHS = [
  "",
  "/track-record",
  "/methodology",
  "/competitions",
  "/verify",
  ...COMPETITIONS.map((c) => `/competitions/${c.slug}`),
  ...LEGAL_DOCS.flatMap((doc) => [`/legal/${doc}`, ...LEGAL_COUNTRIES.map((c) => `/legal/${doc}/${c.toLowerCase()}`)]),
  "/responsible-gaming",
  "/account-deletion",
  "/support",
];
