# ADR 0005 — Confiance v2 et date de disponibilité des absences

- **Statut** : accepté
- **Date** : 2026-12-26

## Contexte

À l'acceptation de la phase 2 (Arsenal - Tottenham, 15/01/2025, base limitée à la Premier
League 2024-25), le moteur affichait « Confiance : élevée » alors qu'il tournait en repli sur
le modèle A, avec 20 matchs d'historique et une conversion Elo calée sur tout l'historique
disponible. Par ailleurs `absences.fetched_at` était réécrit à chaque ingestion : une absence
backfillée devenait inconnue pour tout pronostic antérieur.

## Décision

### Confiance v2 (`statpulse_engine/confidence.py`)

1. Point de départ : écart entre les deux issues les plus probables du 1N2 final
   (>= 25 points : élevée ; >= 10 points : moyenne ; sinon faible).
2. Faible d'office : équipe inconnue du modèle, ou moins de 10 matchs dans la fenêtre.
3. Plafond « moyenne » si : repli sur A, moins de 2 saisons d'historique pour une équipe,
   conversion Elo calée sur moins de 500 matchs, équipe promue ou absente de la saison
   précédente (championnat), compositions inconnues à moins d'une heure du match.

Les plafonds qui ont abaissé un indice « élevé » sont publiés (`data_quality.confidence_caps`). La règle n'est pas
calibrée ; ce n'est pas une probabilité de réussite.

### Absences

- `first_seen_at` : date de première observation, jamais réécrite ; c'est elle qui sert au
  point-in-time (`first_seen_at <= as_of`). `fetched_at` reste la dernière ingestion.
- Une absence vue pour la première fois après le coup d'envoi (backfill) est
  `availability = 'estimated'` avec `available_at_estimated = coup d'envoi - 2 h`. Le moteur ne
  l'utilise qu'en rejeu (`--replay`, backtests, mode démo), jamais pour un pronostic publié en
  temps réel ; un calcul fait en rejeu ne peut être publié qu'en rejeu.
- Le type d'une absence (absent / incertain) peut changer entre deux ingestions (lignes observées
  comme estimées) : `type` est le
  dernier vu depuis `type_since`, `first_type` le premier ; le moteur lit le type valable à `as_of`.
  Approximation prudente : si le type change plusieurs fois, le moteur retient le premier type
  tant que le dernier n'était pas connu. L'équipe de l'absence est figée à la première observation.
- La provenance (`observed`, `estimated`, inconnue), au niveau du match, est écrite dans les variables figées et
  dans `data_quality`.

### Divers

- scikit-learn : `LogisticRegression(alpha=1e-6)` au lieu de `C=1e6` (alpha = 1/C, probabilités
  identiques au bit près), dans le moteur et dans le prototype ; scikit-learn >= 1.10 sans
  borne haute.
- `code_hash` couvre automatiquement tous les modules du paquet engine, sauf la plomberie
  (`__init__`, `cli_support`, `codehash`, `ledger`) ; `service.py` est inclus car il assemble le
  contenu publié.
- `ledger verify` recontrôle aussi les pronostics (probabilités, statut, `as_of`), les variables
  figées (empreinte) et la version de modèle (empreinte de la configuration), et refuse qu'un
  pronostic soit référencé par deux lignes.

## Conséquences

- Les mathématiques du moteur ne changent pas : le test de non-régression (1e-6) passe.
- Les pronostics déjà publiés gardent leur indice v1 ; les nouveaux portent `confidence_rule: v2`.
- Le `code_hash` change, donc une nouvelle ligne `model_versions` est créée au prochain pronostic.
