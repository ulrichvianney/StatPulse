// Interface bilingue dès le départ (règle 9). Le choix de langue dynamique viendra avec l'i18n complète.
export const messages = {
  fr: {
    title: "StatPulse",
    tagline: "Analyse statistique de football",
    apiStatus: "État de l'API",
    version: "Version",
    database: "Base de données",
    unreachable: "API injoignable",
    loading: "Vérification de l'API…",
  },
  en: {
    title: "StatPulse",
    tagline: "Football statistical analysis",
    apiStatus: "API status",
    version: "Version",
    database: "Database",
    unreachable: "API unreachable",
    loading: "Checking the API…",
  },
} as const;

export type Locale = keyof typeof messages;
export const defaultLocale: Locale = "fr";
