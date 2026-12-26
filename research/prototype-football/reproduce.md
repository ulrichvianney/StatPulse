# Relancer le backtest de référence

Le backtest réel tourne **sur le poste de développement, jamais en CI** : il télécharge des
données publiques (football-data via un miroir, openfootball) qui ne doivent pas entrer dans
le repo (règle 11 de `CLAUDE.md` ; `raw/` et `*.pkl` sont ignorés par git).

Ce que la CI vérifie, elle, c'est la **non-régression** du moteur
(`packages/py/engine/tests/test_non_regression.py`) : sur un jeu synthétique figé, le moteur
doit donner les mêmes probabilités que le code de ce dossier à 1e-6 près.

## Résultat attendu

Log loss 1N2 sur les 5 256 matchs de championnat de 2023-24 à 2025-26 :

| Modèle | Log loss |
| --- | --- |
| C (B + Elo recalibré) | 0,9815 |
| Elo | 0,9862 |
| Fréquences | 1,0756 |
| Marché à la clôture | 0,9637 |

Calibration : environ 0,5 point d'écart. Les chiffres exacts à 4 décimales sont dans
`results.json`, produit par `evaluate.py`.

## Étapes (PowerShell, depuis la racine du repo)

```powershell
cd research\prototype-football
python -m venv .venv-proto ; .\.venv-proto\Scripts\Activate.ps1
pip install -r requirements.txt

# 1. Données (environ 60 fichiers, quelques Mo ; bash fourni par Git for Windows)
bash fetch_data.sh
python build_dataset.py                           # -> matches.pkl

# 2. Réglages sur la seule saison 2022-23 (facultatif, les valeurs sont déjà figées)
python tune.py

# 3. Saison de recalibrage, puis combinaison B + Elo
python backtest.py 2022-07-01 2023-07-01 val.pkl  # -> val.pkl
python backtest.py                                # test 2023-24 à 2025-26 -> predictions.pkl
python ensemble.py                                # -> ensemble_params.json, colonnes C_*

# 4. Métriques
python evaluate.py                                # -> results.json
```

Durée totale : moins d'une minute à quelques minutes selon le poste.

## Contrôles à faire

- `ensemble_params.json` doit redonner, aux erreurs d'optimisation près, les valeurs figées
  dans le moteur (`packages/py/engine/src/statpulse_engine/config.py`, configuration C) :
  poids B `0.5759997192027313`, température `0.920375800524894`, biais sur le nul
  `-0.003058666632864716`.
- La log loss de C sur 2023-24 à 2025-26 vaut 0,9815.

Si l'un de ces chiffres bouge, ne pas « corriger » le test de non-régression : c'est le signe
que les données ou le code du prototype ont changé. Il faut alors comprendre pourquoi, puis
documenter un nouveau backtest avant tout changement du moteur (règle 6).

## Couche absences (optionnelle, données API-Sports)

Ces scripts lisent des réponses API-Sports placées localement dans
`raw/apisports/api_cache/` et `raw/apisports2/api_cache/` (ignorées par git) :

```powershell
python exp_absences.py tune                       # réglage sur 2023-24
python exp_absences.py test                       # test 2024-25
python exp_weighted.py 2024-07-01 2025-07-01 test # absences pondérées
```

Résultat attendu : 0,9786 → 0,9782, écart non significatif. Les absences servent aux
explications, pas à la précision (voir `CLAUDE.md`).

## Écarts connus entre le moteur et le prototype

- Le prototype calcule l'Elo de tout l'historique d'un bloc ; le moteur l'arrête à `as_of`
  (même valeur pour un match donné, car l'Elo avant un match ne dépend que du passé).
- Le prototype lit `home_promoted` pour les deux équipes lors de l'initialisation de
  l'Elo ; le moteur reproduit ce comportement tel quel (portage sans changement de maths).
- Le moteur ne porte pas l'effet « par joueur » appris de `model_abs.py` (`players=True`) :
  il n'est utilisé dans aucun résultat publié.

## Changement du 26/12/2026 : `alpha` au lieu de `C`

`model.py` utilise `LogisticRegression(alpha=1e-6)` au lieu de `C=1e6` (paramètre `C`
retiré de scikit-learn 1.14 ; alpha = 1/C). Les probabilités sont identiques au bit près, et
le test de non-régression du moteur (1e-6) passe.
