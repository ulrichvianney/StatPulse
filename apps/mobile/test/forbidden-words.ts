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
