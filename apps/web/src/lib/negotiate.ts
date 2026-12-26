// Choix de la langue d'après l'en-tête Accept-Language (français par défaut).
export const LOCALES = ["fr", "en"];

export function preferredLocale(acceptLanguage: string | null): "fr" | "en" {
  const ranked = (acceptLanguage ?? "")
    .split(",")
    .map((part) => {
      const [tagPart, q] = part.trim().split(";q=");
      return { lang: tagPart.toLowerCase().slice(0, 2), q: q ? Number(q) : 1 };
    })
    .filter((x) => x.lang && !Number.isNaN(x.q) && x.q > 0) // q=0 : langue refusée
    .sort((a, b) => b.q - a.q);
  const hit = ranked.find((x) => LOCALES.includes(x.lang));
  return hit?.lang === "en" ? "en" : "fr";
}
