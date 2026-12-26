// Interface bilingue (règle 9). La langue courante est dans stores/locale.ts.
// Règles de contenu (DESIGN.md) : jamais de vocabulaire de pari ni de promesse de résultat ;
// les probabilités sont des estimations. Un test cherche les mots interdits dans ce fichier.

const fr = {
  appName: "StatPulse",
  common: {
    retry: "Réessayer",
    loading: "Chargement…",
    close: "Fermer",
    back: "Retour",
    vs: "vs",
    becomeVip: "Devenir VIP",
    offline: "Hors ligne : dernières données enregistrées.",
    networkError: "Impossible de joindre le serveur.",
    serverError: "Le serveur n'a pas pu répondre.",
    requestError: "La demande n'a pas abouti.",
    legalShort:
      "Analyses statistiques à titre informatif, sans garantie de résultat. Réservé aux 18 ans et plus.",
    demoBanner: "Démo · données rejouées · {date}",
    demoBannerLabel: "Mode démonstration. Date simulée : {date}",
  },
  tabs: {
    matches: "Matchs",
    trackRecord: "Track record",
    account: "Compte",
  },
  matches: {
    title: "Matchs du jour",
    all: "Tous",
    recalcInfo: "Les probabilités sont recalculées 45 min avant chaque match.",
    empty: "Pas de match pour ce jour.",
    emptyCompetition: "Pas de match dans cette compétition ce jour-là.",
    freeAnalysis: "Analyse gratuite",
    vip: "VIP",
    home: "victoire",
    draw: "nul",
    away: "victoire",
    probabilitiesLabel: "{home} {pHome}, nul {pDraw}, {away} {pAway}",
    confidence: { high: "élevée", medium: "moyenne", low: "faible" },
    confidenceLine: "Confiance {level}",
    noPrediction: "Analyse publiée la veille du match",
    lockedProbabilities: "Probabilités réservées aux abonnés VIP",
    previousDay: "Jour précédent",
    nextDay: "Jour suivant",
    today: "Aujourd'hui",
  },
  trackRecord: {
    title: "Track record",
  },
  account: {
    title: "Compte",
    language: "Langue",
    switchLanguage: "Switch to English",
  },
};

type Messages = typeof fr;
type DeepShape<T> = { [K in keyof T]: T[K] extends string ? string : DeepShape<T[K]> };

const en: DeepShape<Messages> = {
  appName: "StatPulse",
  common: {
    retry: "Try again",
    loading: "Loading…",
    close: "Close",
    back: "Back",
    vs: "vs",
    becomeVip: "Go VIP",
    offline: "Offline: showing the last saved data.",
    networkError: "Cannot reach the server.",
    serverError: "The server could not respond.",
    requestError: "The request could not be completed.",
    legalShort:
      "Statistical analysis for information only, with no guaranteed outcome. Adults (18+) only.",
    demoBanner: "Demo · replayed data · {date}",
    demoBannerLabel: "Demo mode. Simulated date: {date}",
  },
  tabs: {
    matches: "Matches",
    trackRecord: "Track record",
    account: "Account",
  },
  matches: {
    title: "Today's matches",
    all: "All",
    recalcInfo: "Probabilities are recalculated 45 min before each match.",
    empty: "No match on this day.",
    emptyCompetition: "No match in this competition on that day.",
    freeAnalysis: "Free analysis",
    vip: "VIP",
    home: "home win",
    draw: "draw",
    away: "away win",
    probabilitiesLabel: "{home} {pHome}, draw {pDraw}, {away} {pAway}",
    confidence: { high: "high", medium: "medium", low: "low" },
    confidenceLine: "Confidence {level}",
    noPrediction: "Analysis published the day before the match",
    lockedProbabilities: "Probabilities for VIP subscribers",
    previousDay: "Previous day",
    nextDay: "Next day",
    today: "Today",
  },
  trackRecord: {
    title: "Track record",
  },
  account: {
    title: "Account",
    language: "Language",
    switchLanguage: "Passer en français",
  },
};

export const messages = { fr, en: en as Messages } as const;
export type Locale = keyof typeof messages;
export type { Messages };
export const defaultLocale: Locale = "fr";

/** Remplace `{nom}` par sa valeur. */
export function fill(template: string, values: Record<string, string | number>): string {
  return template.replace(/\{(\w+)\}/g, (_, key: string) => String(values[key] ?? `{${key}}`));
}
