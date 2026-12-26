// Lecture du backtest de référence (servi tel quel par l'API depuis data/reference).
import type { Schemas } from "./api";
import type { Locale } from "./messages";

// libellés du fichier de référence exigés par l'API pour la comparaison au marché
export const MODEL_LOSS = "Combiné B + Elo recalibré";
export const MARKET_LOSS = "Marché (clôture)";

export function backtestPeriod(b: Schemas["Backtest"], locale: Locale): string {
  const s = b.period.seasons;
  return `${s[0]} ${locale === "fr" ? "à" : "to"} ${s[s.length - 1]}`;
}
