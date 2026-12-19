// Interface bilingue (règle 9). La langue courante est dans stores/locale.ts.
export const messages = {
  fr: {
    title: "StatPulse",
    switchLanguage: "Switch to English",
    tagline: "Analyse statistique de football",
    apiStatus: "État de l'API",
    version: "Version",
    database: "Base de données",
    unreachable: "API injoignable",
    loading: "Vérification de l'API…",
  },
  en: {
    title: "StatPulse",
    switchLanguage: "Passer en français",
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
