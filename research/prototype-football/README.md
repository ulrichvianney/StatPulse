# Prototype football — modèle de probabilités et backtest

Périmètre : Premier League, Liga, Serie A, Bundesliga, Ligue 1, Ligue des champions, Ligue Europa.

## Lancer

```bash
pip install -r requirements.txt
./fetch_data.sh                                   # ~60 fichiers, quelques Mo
python build_dataset.py                           # -> matches.pkl
python tune.py                                    # réglages, saison 2022-23 seule
python backtest.py 2022-07-01 2023-07-01 val.pkl  # saison de recalibrage
python backtest.py                                # test 2023-24 à 2025-26 -> predictions.pkl
python ensemble.py                                # modèle C (B + Elo recalibré)
python evaluate.py                                # métriques -> results.json
```

Durée totale : moins d'une minute sur un portable.

## Fichiers

| Fichier | Rôle |
| --- | --- |
| `data.py` | Chargement des championnats (football-data.co.uk) et des coupes d'Europe (openfootball), dates, cotes de marché unifiées |
| `teams.py` | Référentiel maître : correspondance des noms de clubs entre sources |
| `model.py` | Dixon-Coles pondéré dans le temps (variante tirs cadrés), Elo, fonctions de marché |
| `tune.py` | Choix de la demi-vie, de la régularisation et du poids des tirs cadrés |
| `backtest.py` | Réentraînement chaque lundi, prédiction des matchs de la semaine, sans donnée future |
| `ensemble.py` | Combinaison B + Elo et recalibrage, réglés sur 2022-23 |
| `evaluate.py` | Log loss, Brier, RPS, calibration, Over/Under, test value bets et CLV |

## Résultats (2023-24 à 2025-26)

Log loss 1N2 sur 5 256 matchs de championnat : modèle C 0,9815 · Elo 0,9862 ·
fréquences 1,0756 · marché à la clôture 0,9637. Calibration : 0,5 point d'écart.
CLV des « value bets » : −4,2 %. Détails dans l'onglet « Prototype football — résultats » du document.

## Couche absences (API-Sports)

| Fichier | Rôle |
| --- | --- |
| `api_sports_fetch.py` | À lancer sur son ordinateur : télécharge les stats joueurs (plan gratuit, équipe par équipe) |
| `absences.py` | Relie les matchs et blessures API-Sports à nos matchs, compte les absents par équipe |
| `model_abs.py` | Dixon-Coles + absences inhabituelles + effet appris par joueur absent |
| `exp_absences.py` | `python exp_absences.py tune` (réglage 2023-24) puis `python exp_absences.py test` (test 2024-25) |

Données attendues dans `raw/apisports/api_cache/` (contenu du zip produit par le script).
Résultat 2024-25 : log loss 0,9786 → 0,9780 avec les absences, gain non significatif ;
il faut l'importance des joueurs (minutes, notes) pour aller plus loin.

## Absences pondérées par l'importance des joueurs

| Fichier | Rôle |
| --- | --- |
| `player_weights.py` | Importance des joueurs en saison N-1 (temps de jeu, buts + passes, poste), absences pondérées par match |
| `exp_weighted.py` | `python exp_weighted.py 2024-07-01 2025-07-01 test` |

Données attendues dans `raw/apisports2/api_cache/` (zip des statistiques joueurs).
Résultat 2024-25 : 0,9786 → 0,9782, gain non significatif. Combiné aux cotes
d'ouverture, le modèle reçoit un poids de 0 % : il n'ajoute pas d'information au marché.

## Limites connues

- Pas de compositions ni d'absences : la couche joueurs reste à brancher (API-Sports).
- Ligue Europa 2019-20 et 2025-26 absentes de la source ; coupes d'Europe sans cotes.
- Pinnacle absent de la source à partir de janvier 2026 : moyenne du marché utilisée.
- Les données de championnat viennent d'une copie de football-data.co.uk : vérifier
  les conditions d'usage commercial avant toute mise en production.
