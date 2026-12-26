// Les 7 compétitions du périmètre : adresse publique stable (slug) à partir de l'identifiant
// API-Sports, noms affichés, et nom utilisé par le fichier de référence du backtest.
import type { Locale } from "./messages";

export type CompetitionInfo = {
  slug: string;
  apiSportsId: number;
  name: Record<Locale, string>;
  backtestName: string;
};

export const COMPETITIONS: readonly CompetitionInfo[] = [
  { slug: "premier-league", apiSportsId: 39, name: { fr: "Premier League", en: "Premier League" }, backtestName: "Premier League" },
  { slug: "liga", apiSportsId: 140, name: { fr: "Liga", en: "LaLiga" }, backtestName: "Liga" },
  { slug: "serie-a", apiSportsId: 135, name: { fr: "Serie A", en: "Serie A" }, backtestName: "Serie A" },
  { slug: "bundesliga", apiSportsId: 78, name: { fr: "Bundesliga", en: "Bundesliga" }, backtestName: "Bundesliga" },
  { slug: "ligue-1", apiSportsId: 61, name: { fr: "Ligue 1", en: "Ligue 1" }, backtestName: "Ligue 1" },
  { slug: "champions-league", apiSportsId: 2, name: { fr: "Ligue des champions", en: "Champions League" }, backtestName: "Ligue des champions" },
  { slug: "europa-league", apiSportsId: 3, name: { fr: "Ligue Europa", en: "Europa League" }, backtestName: "Ligue Europa" },
];

export const competitionBySlug = (slug: string) => COMPETITIONS.find((c) => c.slug === slug);
export const competitionByApiSportsId = (id: number) => COMPETITIONS.find((c) => c.apiSportsId === id);
export const competitionByBacktestName = (name: string) => COMPETITIONS.find((c) => c.backtestName === name);
