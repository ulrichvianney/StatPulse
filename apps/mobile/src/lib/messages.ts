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
    yesterday: "Hier",
    tomorrow: "Demain",
    competitionsLabel: "Filtrer par compétition",
    openMatch: "Ouvrir la fiche du match",
    finalScore: "Score final {home} {sh} – {sa} {away}",
  },
  onboarding: {
    skip: "Passer",
    next: "Suivant",
    start: "Commencer",
    step: "Étape {n} sur {total}",
    pages: {
      what: {
        title: "Comprendre chaque match",
        body: "StatPulse estime les probabilités de chaque issue (victoire, nul, plus de 2,5 buts, les deux équipes marquent) et explique ce qui les fait bouger : forme, absences, calendrier.",
      },
      limits: {
        title: "Des estimations, pas des certitudes",
        body: "Une probabilité de 60 % se trompe 4 fois sur 10. Le marché reste plus précis que notre modèle : nous le publions dans le track record, avec chaque pronostic enregistré avant le coup d'envoi.",
      },
      responsible: {
        title: "Une app d'analyse, réservée aux 18 ans et plus",
        body: "StatPulse ne propose aucun pari et ne promet aucun résultat. Si le jeu devient un problème, des aides gratuites existent : Joueurs Info Service, 09 74 75 13 13.",
      },
    },
  },
  match: {
    title: "Fiche match",
    tabs: { probabilities: "Probabilités", why: "Pourquoi", absences: "Absences" },
    mostLikelyScore: "Score le plus probable",
    scoreChance: "{p} de chances",
    statusLine: { provisional: "Analyse provisoire", final: "Analyse finale" },
    result: "Résultat du match",
    drawLong: "Match nul",
    over25: "Plus de 2,5 buts",
    btts: "Les deux équipes marquent",
    expectedGoals: "Buts attendus",
    doubleChance: "Victoire de {home} ou nul",
    whyTitle: "Ce qui fait pencher le pronostic",
    whyFootnote: "Impact en points sur la probabilité de victoire de {home}.",
    noFactors: "Aucun facteur marquant pour ce match.",
    absencesFootnote:
      "Impact en points sur la probabilité de victoire de {home}. Il compare chaque absent à son remplaçant probable, d'après le temps de jeu et les performances de la saison précédente.",
    noAbsence: "Aucun absent connu",
    absentCount: "{n} absent(s)",
    absenceType: { missing: "Absent", questionable: "Incertain" },
    estimated: "estimée",
    points: "{v} pt",
    form: "Forme : {list}",
    formLetter: { W: "V", D: "N", L: "D" },
    formWord: { W: "victoire", D: "nul", L: "défaite" },
    noPrediction: "L'analyse de ce match sera publiée la veille du coup d'envoi.",
    lockedTitle: "Analyse réservée aux abonnés VIP",
    lockedBody:
      "Ce match n'est pas dans les analyses gratuites du jour. Le pronostic existe et son empreinte est publique ci-dessous.",
    unlock: "Voir les formules VIP",
    qualityTitle: "Qualité des données",
    qualityOk: "Données complètes pour ce match.",
    quality: {
      goalModelA: "Modèle sans tirs cadrés",
      absencesEstimated: "Absences estimées",
      absencesUnknown: "Absences non connues",
      lineupsUnknown: "Compositions non connues",
      unknownTeam: "Équipe sans historique récent",
      shortHistory: "Moins de 2 saisons d'historique",
      notInPreviousSeason: "Équipe promue ou absente de la saison précédente",
      eloMapSmall: "Conversion Elo calée sur peu de matchs",
    },
    ledgerFooter:
      "Pronostic enregistré le {date}, avant le coup d'envoi · empreinte {hash}. Il ne peut plus être modifié.",
    replay: "Rejeu d'un match passé : non compté dans le track record.",
    notFound: "Ce match est introuvable.",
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
    yesterday: "Yesterday",
    tomorrow: "Tomorrow",
    competitionsLabel: "Filter by competition",
    openMatch: "Open match details",
    finalScore: "Final score {home} {sh} – {sa} {away}",
  },
  onboarding: {
    skip: "Skip",
    next: "Next",
    start: "Get started",
    step: "Step {n} of {total}",
    pages: {
      what: {
        title: "Understand every match",
        body: "StatPulse estimates the probability of each outcome (win, draw, over 2.5 goals, both teams to score) and explains what moves them: form, absences, schedule.",
      },
      limits: {
        title: "Estimates, not certainties",
        body: "A 60% probability is wrong 4 times out of 10. The market remains more accurate than our model: we show it in the track record, with every prediction recorded before kick-off.",
      },
      responsible: {
        title: "An analysis app, for adults (18+) only",
        body: "StatPulse offers no wagering and promises no outcome. If gambling becomes a problem, free help exists: in France, Joueurs Info Service, 09 74 75 13 13.",
      },
    },
  },
  match: {
    title: "Match details",
    tabs: { probabilities: "Probabilities", why: "Why", absences: "Absences" },
    mostLikelyScore: "Most likely score",
    scoreChance: "{p} chance",
    statusLine: { provisional: "Provisional analysis", final: "Final analysis" },
    result: "Match result",
    drawLong: "Draw",
    over25: "Over 2.5 goals",
    btts: "Both teams to score",
    expectedGoals: "Expected goals",
    doubleChance: "{home} win or draw",
    whyTitle: "What tips the prediction",
    whyFootnote: "Impact in points on the probability of a {home} win.",
    noFactors: "No notable factor for this match.",
    absencesFootnote:
      "Impact in points on the probability of a {home} win. It compares each absent player with their likely replacement, based on playing time and last season's performances.",
    noAbsence: "No known absence",
    absentCount: "{n} absent",
    absenceType: { missing: "Out", questionable: "Doubtful" },
    estimated: "estimated",
    points: "{v} pt",
    form: "Form: {list}",
    formLetter: { W: "W", D: "D", L: "L" },
    formWord: { W: "win", D: "draw", L: "loss" },
    noPrediction: "The analysis of this match will be published the day before kick-off.",
    lockedTitle: "Analysis for VIP subscribers",
    lockedBody:
      "This match is not among today's free analyses. The prediction exists and its fingerprint is public below.",
    unlock: "See VIP plans",
    qualityTitle: "Data quality",
    qualityOk: "Complete data for this match.",
    quality: {
      goalModelA: "Model without shots on target",
      absencesEstimated: "Estimated absences",
      absencesUnknown: "Absences unknown",
      lineupsUnknown: "Lineups unknown",
      unknownTeam: "Team without recent history",
      shortHistory: "Less than 2 seasons of history",
      notInPreviousSeason: "Promoted team or absent last season",
      eloMapSmall: "Elo conversion fitted on few matches",
    },
    ledgerFooter:
      "Prediction recorded on {date}, before kick-off · fingerprint {hash}. It can no longer be changed.",
    replay: "Replay of a past match: not counted in the track record.",
    notFound: "This match cannot be found.",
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
