// Vocabulaire de pari interdit partout : textes de l'app et fiches des stores (CLAUDE.md,
// DESIGN.md). Les fiches ajoutent leurs propres interdits (store-listings.test.ts), car l'app
// emploie légitimement « Responsible gambling », « What tips the prediction » ou « favori
// gagnant ».
//
// `\b` de JavaScript ne connaît que les lettres ASCII : « gagné » ou « côte » le tromperaient.
// `word` borne donc le motif par l'absence de lettre ou de chiffre Unicode de part et d'autre.

export function word(pattern: string): RegExp {
  return new RegExp(`(?<![\\p{L}\\p{N}])(?:${pattern})(?![\\p{L}\\p{N}])`, "iu");
}

export const BETTING_WORDS: readonly RegExp[] = [
  word("gagner|gagnez"),
  word("gains?"),
  word("parier|pariez"),
  word("paris? s[uû]rs?"),
  word("cotes?"),
  word("miser|misez"),
  word("mises?(?! à jour)"), // l'enjeu, pas les « mises à jour »
  word("bookmakers?|bookies?"),
  word("battre les bookmakers|beat the bookmakers?"),
  word("tipsters?"),
  word("free ?bets?"),
  word("codes? promo|promo codes?"),
  word("bets?|betting"),
  word("odds"),
  word("winnings?"),
  word("sure (?:bets?|wins?)"),
  word("guaranteed? (?:wins?|profits?)"),
  word("bet365|unibet|betclic|winamax|1xbet|parions ?sport|pmu|fdj|betway|premier ?bet|sportybet|melbet"),
];

// Interdits propres aux fiches des stores, en plus du vocabulaire de pari commun à l'app
// (store-listings.test.ts, pnpm store:prereview).
export const STORE_WORDS: readonly RegExp[] = [
  word("paris?"), // « Paris Saint-Germain » est retiré avant le contrôle
  word("gagnant(?:e|s|es)?"),
  word("jeux d'argent"),
  word("tips?"),
  word("picks?"),
  word("gambl(?:e|ing)"),
  word("wager(?:s|ing)?"),
  word("value bets?"),
  word("pronos?"),
  /(?<!sans )garanti/iu, // seule « sans garantie de résultat » est admise
  /(?<!no )guarantee/iu, // seule « no guaranteed outcome » est admise
];

/** Noms de clubs retirés avant le contrôle des fiches (« Paris » y est interdit). */
export const withoutClubNames = (text: string) => text.replace(/Paris Saint-Germain/g, "");
