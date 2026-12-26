# ADR 0012 — Compléments d'API pour l'app mobile

Date : 26/12/2026 · Statut : accepté · Issue #54

## Contexte

Les écrans de la phase 4 (maquette `docs/design`, prompt de la phase 4) demandent trois
choses que l'API ne donnait pas :

- une « Analyse gratuite » sur les 2 matchs découverte, avec une fiche complète. Jusqu'ici,
  un lecteur gratuit n'y voyait que le 1N2 (ADR 0008) ;
- la vue « Backtest du prototype » du track record : favori gagnant, réussite quand la
  confiance dépasse 60 %, calibration par tranches, détail par compétition, comparaison au
  marché ;
- la liste des jours scellés, avec le lien vers le fichier publié (ADR 0010).

## Décisions

1. **Match découverte complet.** Sur les 2 matchs découverte du jour (choix du serveur,
   ADR 0007), tout lecteur reçoit le pronostic complet : marchés, score probable, buts
   attendus, facteurs, confiance, qualité des données, `locked: false`. C'est ce qui permet de
   juger le produit sans compte. Les autres matchs ne changent pas : un lecteur gratuit n'y
   reçoit que les métadonnées vérifiables (ligne et hash du journal). La règle reste une liste
   blanche dans `gating.py`, décidée côté serveur, sans paramètre du client. L'ADR 0008 est
   mis à jour.
2. **Chiffres du backtest** (`statpulse_api/backtest.py`). Ce sont des constantes recopiées du
   document de référence et de la maquette, pas un calcul. Ils portent sur les 7 compétitions,
   2023-24 à 2025-26, soit 6 089 matchs, coupes comprises. Les log loss existantes (5 256 matchs
   de championnat) ne changent pas. Le moteur n'est pas modifié (règle 6). La réponse garde
   `kind: "backtest"` et les notes FR/EN, qui disent que le marché à la clôture reste plus
   précis. Une nouvelle version du backtest remplacera ces constantes, avec sa note dans
   `research/`.
3. **`GET /v1/ledger/days?limit=`** (1 à 60, 14 par défaut). Renvoie les derniers jours scellés
   et terminés à l'heure de l'app, du plus récent au plus ancien, au même format que
   `/v1/ledger/days/{day}`. `repository` donne l'URL du dépôt public en mode normal, et `null`
   en démo (la chaîne démo n'est jamais publiée). Cache de 60 s.

## Conséquences

- L'app affiche « Analyse gratuite » sur les matchs découverte et un contenu verrouillé
  ailleurs, sans jamais inventer de valeur.
- Les chiffres du backtest affichés n'ont pas été recalculés dans ce dépôt : `research/` ne
  contient pas les données (règle 11). Ils sont à revérifier à la prochaine exécution du
  backtest.
