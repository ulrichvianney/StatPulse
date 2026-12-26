import { COMPETITIONS } from "./competitions";

// Adresse publique du site (métadonnées, sitemap) : `SITE_URL`, domaine à définir.
export const SITE_URL = process.env.SITE_URL ?? "http://localhost:3000";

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
  ...COMPETITIONS.map((c) => `/competitions/${c.slug}`),
  "/legal/notice",
  "/legal/privacy",
  "/legal/terms",
  "/responsible-gaming",
  "/account-deletion",
];
