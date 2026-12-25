"""Génère `synthetic_matches.csv` : jeu de matchs 100 % synthétique et déterministe.

    uv run python packages/py/engine/tests/fixtures/make_synthetic.py

Contenu : 2 compétitions fictives (SYN1, SYN2) de 16 équipes sur 3 saisons (2022-23 à
2024-25), avec montées/descentes entre saisons, buts tirés d'un vrai processus de Poisson
(forces d'attaque et de défense par équipe, avantage du terrain), tirs cadrés (absents de SYN2
avant la saison 3, pour exercer le repli sur la configuration A) et absences (SYN1 à partir de
la saison 2, avec un effet réel sur les buts). Aucune donnée d'un fournisseur (règle 11).
Le fichier généré est figé dans le repo : ne le régénérer que volontairement, car tous les
tests de non-régression en dépendent.
"""

from __future__ import annotations

import csv
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

SEED = 20261225
OUT = Path(__file__).with_name("synthetic_matches.csv")
SEASONS = [
    ("2022-23", datetime(2022, 8, 6, 15)),
    ("2023-24", datetime(2023, 8, 5, 15)),
    ("2024-25", datetime(2024, 8, 3, 15)),
]
N_PER_LEAGUE = 16


def round_robin(teams: list[str]) -> list[list[tuple[str, str]]]:
    """Méthode du cercle : 15 journées aller, puis 15 retour (domicile/extérieur inversés)."""
    t = list(teams)
    n = len(t)
    rounds = []
    for r in range(n - 1):
        pairs = [
            (t[i], t[n - 1 - i]) if (r + i) % 2 == 0 else (t[n - 1 - i], t[i])
            for i in range(n // 2)
        ]
        rounds.append(pairs)
        t = [t[0], t[-1], *t[1:-1]]
    return rounds + [[(b, a) for a, b in rd] for rd in rounds]


def main() -> None:
    rng = np.random.default_rng(SEED)
    names = {c: [f"{c}:Team{i:02d}" for i in range(N_PER_LEAGUE + 2)] for c in ("SYN1", "SYN2")}
    attack = {n: rng.normal(0, 0.25) for ns in names.values() for n in ns}
    defense = {n: rng.normal(0, 0.25) for ns in names.values() for n in ns}
    base = {"SYN1": 0.30, "SYN2": 0.20}
    home_adv = 0.25
    rows = []
    match_id = 0
    for s, (season, start) in enumerate(SEASONS):
        for comp in ("SYN1", "SYN2"):
            pool = names[comp]
            # 16 équipes par saison ; 2 sortent et 2 arrivent (promues) à chaque changement
            members = [pool[0:16], pool[2:18], pool[0:2] + pool[4:18]][s]
            rounds = round_robin(members)
            for r, pairs in enumerate(rounds):
                for h, a in pairs:
                    kick = start + timedelta(days=7 * r, hours=int(rng.integers(0, 3)) * 2)
                    abs_h = abs_a = None
                    eff_h = eff_a = 0.0
                    if comp == "SYN1" and s >= 1:
                        abs_h, eff_h = draw_absences(rng)
                        abs_a, eff_a = draw_absences(rng)
                    lam_h = np.exp(base[comp] + home_adv + attack[h] - defense[a] - eff_h)
                    lam_a = np.exp(base[comp] + attack[a] - defense[h] - eff_a)
                    hg, ag = int(rng.poisson(lam_h)), int(rng.poisson(lam_a))
                    has_sot = comp == "SYN1" or s == 2
                    hst = int(rng.poisson(max(lam_h / 0.31, 0.5))) if has_sot else None
                    ast = int(rng.poisson(max(lam_a / 0.31, 0.5))) if has_sot else None
                    rows.append(
                        dict(
                            match_id=match_id,
                            kickoff=kick.isoformat(),
                            competition=comp,
                            season=season,
                            home=h,
                            away=a,
                            home_goals=hg,
                            away_goals=ag,
                            home_sot=hst,
                            away_sot=ast,
                            neutral=int(rng.random() < 0.004),
                            domestic=1,
                            **absence_cols("home", abs_h),
                            **absence_cols("away", abs_a),
                        )
                    )
                    match_id += 1
    rows.sort(key=lambda r: (r["kickoff"], r["match_id"]))
    with OUT.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    print(f"{len(rows)} matchs écrits dans {OUT}")


def draw_absences(rng: np.random.Generator) -> tuple[dict[str, float], float]:
    miss, quest = int(rng.poisson(1.5)), int(rng.poisson(1.0))
    w = {
        k: round(float(rng.uniform(0, 0.9)) * (miss > 0) * rng.random(), 3)
        for k in ("gk", "def", "mid", "att", "ga")
    }
    effect = 0.04 * (w["att"] + w["mid"] + w["ga"] * 2)
    return dict(missing=miss, questionable=quest, **w), effect


def absence_cols(side: str, a: dict[str, float] | None) -> dict[str, float | None]:
    keys = ("missing", "questionable", "gk", "def", "mid", "att", "ga")
    return {f"{side}_{k}": (None if a is None else a[k]) for k in keys}


if __name__ == "__main__":
    main()
