# ADR 0016 — Plan Pro d'API-Sports : détail des matchs, couverture et reprise de l'historique

- Statut : accepté
- Date : 2026-12-27
- Issue : #75 (phase 6, étape 2)

## Contexte

Le plan gratuit d'API-Sports donne 100 requêtes par jour, les saisons 2022 à 2024, trois pages
au plus par liste, et pas le paramètre `ids`. Le moteur de production (configuration C :
Dixon-Coles sur buts et tirs cadrés, combiné à Elo) a besoin des tirs cadrés de chaque match.
Sans eux, il se replie match par match sur le modèle A (buts seuls) :
`data_quality.goal_model = "A"`, note `sot_missing_fallback_to_A`, confiance plafonnée.

Les chiffres de référence (prototype, `data/reference/backtest_reference.json`) ont été obtenus
sur un historique complet avec tirs cadrés. Pour les retrouver en production, il faut le plan
Pro : 7 500 requêtes par jour, les saisons depuis 2015, le paramètre `ids` (20 matchs par
requête) et les cotes.

## Décision

### Plan lu sur le compte

`ApiSportsProvider.refresh_status()` lit `/status`, qui ne compte pas dans le quota et n'est
jamais bloqué par la réserve. Le plan est gratuit si son nom contient « free » ou si
l'abonnement est inactif, Pro sinon. La limite du jour et les requêtes déjà faites passent
dans la table de quota. La CLI l'appelle avant chaque backfill et dans `provider status`.
`API_SPORTS_PLAN` n'est que la valeur de départ ; un écart avec le compte est journalisé.

### Couverture par saison

La couverture que `/leagues` annonce pour chaque saison est gardée dans `seasons.coverage`
(JSONB, migration 0016). `covers()` répond « inconnu » quand l'information manque, et « non »
seulement si tous les indicateurs concernés sont explicitement faux : dans le doute, on
interroge le fournisseur. Ce qui n'est pas couvert (absences ou stats joueurs des anciennes
saisons, par exemple) est sauté sans appel, et le rapport l'affiche « n.c. ».

### Détail des matchs

`sync_fixture_details` lit les matchs terminés sans détail, ou dont le détail a été lu avant la
fin, par lots de 20 (`/fixtures?ids=`), une transaction par lot. Chaque lot écrit quatre
tables :

- `team_match_stats` : tirs cadrés et tirs. Une relecture sans statistiques n'efface rien.
- `lineups` : compositions officielles. Le premier `fetched_at` est conservé, il dit quand la
  composition était connue (point-in-time).
- `player_match_stats` : minutes, note, buts, passes décisives et la ligne complète du
  fournisseur.
- `fixture_details`, le marqueur : statut du match au moment de la lecture, et indicateurs
  `has_*` qui ne repassent jamais à faux.

Un match demandé mais absent de la réponse reçoit un marqueur vide : il n'est pas redemandé à
chaque passage, et le rapport le compte comme sans tirs cadrés.

Le quota arrête le travail proprement (`paused`). La reprise ne redemande que les matchs sans
détail, et un lot déjà en cache ne coûte rien. Avec le plan gratuit, l'étape est sautée sans
appel.

### Backfill

- Plan gratuit : saisons 2024, 2023 puis 2022.
- Plan Pro : de la saison en cours jusqu'à 2015.
- La saison la plus récente passe d'abord : c'est la plus utile au moteur.
- Pour chaque compétition-saison : référence, matchs, détail, absences, stats joueurs.
- La saison d'une date (bascule au 1er juillet) est calculée par `api_sports_season`, partagée
  avec le worker.

### Porte de couverture

`data-report --details --strict` exige, pour chaque compétition-saison :

- résultats au-delà de 95 % des matchs ;
- stats joueurs au-delà de 95 %, si le fournisseur les couvre ;
- tirs cadrés des deux équipes au-delà de 95 % des matchs terminés, si le fournisseur les
  couvre ;
- aucun doublon, aucune équipe non rapprochée.

### Point-in-time et moteur

Le moteur ne change pas, et le test de non-régression reste inchangé :

- les tirs cadrés d'un match sont utilisables trois heures après son coup d'envoi, comme son
  résultat (`RESULT_DELAY`) : ce sont des faits connus dès la fin du match ;
- une composition n'est connue qu'à partir de son `fetched_at` ;
- le modèle C est utilisé dès que les deux équipes ont au moins 5 matchs avec tirs cadrés dans
  la fenêtre (1 100 jours), sinon c'est le repli A.

Le test `test_engine_leaves_fallback_a_once_details_bring_shots_on_target` vérifie ce passage
de A à C.

### Cotes

`odds(fixture=…, bet=1)` (vainqueur du match) existe dans le connecteur, **pour un usage interne
seulement** : mesure du CLV, jamais affichées, ni par l'API ni par l'app. Leur collecte arrive
avec la PR du worker.

## Estimations (plan Pro)

- Environ 27 000 matchs sur 12 saisons et 7 compétitions :
  - environ 1 350 requêtes de détail ;
  - environ 5 400 pages de stats joueurs ;
  - quelques centaines de requêtes pour la référence, les matchs et les absences.
- Total : 7 000 à 8 000 requêtes, soit un à deux jours de quota.
- Base : environ 1,5 Go de plus, surtout `player_match_stats.stats` et le cache brut. Une
  sauvegarde compressée pèse 300 à 400 Mo.
- Coût : le plan Pro est affiché à 19 $ par mois pour 7 500 requêtes par jour. Le tarif est à
  confirmer sur le tableau de bord au moment de souscrire.

## Suite de l'étape 2

- Rapprochement groupé des équipes inconnues (coupes d'Europe, anciennes saisons), avec
  aperçu avant écriture.
- Worker :
  - détail des matchs de la veille ;
  - compositions officielles avant le coup d'envoi ;
  - relevés de cotes à l'ouverture et avant le coup d'envoi (CLV interne) ;
  - ensuite, activation de `official_lineups_available` (bandeau « avec les compositions
    officielles »).
- Acceptation :
  - backtest walk-forward 2023-24 → 2025-26 sur les données réelles, avec le moteur de
    production ;
  - comparaison avec la référence du prototype, et signalement de tout écart de log loss
    supérieur à 0,005 ;
  - compte rendu dans `research/`.

## Conséquences

- Tous les appels passent par `packages/py/providers` (cache brut, réserve de quota, erreurs
  jamais mises en cache).
- Les tests n'utilisent que des réponses synthétiques.
- Si l'abonnement s'arrête, le plan gratuit est détecté au passage suivant et le détail n'est
  plus lu. Le moteur se replie sur A dès que les tirs cadrés manquent.
- La procédure serveur est dans `docs/exploitation/production.md`, section 13.
