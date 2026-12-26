# Chiffres de référence

`backtest_reference.json` est la **seule source** des chiffres du backtest du prototype
(modèle C, saisons 2023-24 à 2025-26). Il est recalculé depuis les résultats de `research/`
puis remplacé en bloc ; aucun de ses chiffres n'est recopié dans le code.

- `GET /v1/track-record/backtest` le sert tel quel (validé par un schéma strict : un champ
  inconnu fait échouer la réponse et les tests).
- L'app et le site l'affichent depuis l'API ; le moteur en tire `model_versions.backtest_metrics`.
- Deux périmètres à ne pas mélanger : `all_matches` (7 compétitions, coupes d'Europe comprises,
  sans comparaison au marché) et `league_matches_with_odds` (championnats dont le prix de marché
  est connu, comparés au marché).

Ce sont des agrégats calculés par nos soins, pas des réponses de fournisseur (règle 11).
L'API trouve le fichier en remontant depuis le répertoire courant, ou via
`BACKTEST_REFERENCE_PATH` ; les images Docker le copient dans `data/reference/`.
