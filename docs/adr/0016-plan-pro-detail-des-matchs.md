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
jamais bloqué par la réserve. Le plan est gratuit si l'abonnement est inactif ou si son nom
contient « free », Pro si le nom est donné ; sans nom (absent ou vide), le plan configuré est
gardé. La limite du jour et les requêtes déjà faites passent dans la table de quota.

La CLI l'appelle avant chaque backfill et dans `provider status` : pour elle,
`API_SPORTS_PLAN` n'est que la valeur de départ, et un écart avec le compte est journalisé. Le
worker suit encore `API_SPORTS_PLAN` ; il lira le compte de la même façon avec la PR du worker.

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

- `team_match_stats` : tirs cadrés et tirs. Un nombre absent d'une relecture ne remplace pas
  la valeur connue.
- `lineups` : compositions officielles. La première lecture est gardée telle quelle, contenu et
  `fetched_at` : elle dit ce qui était connu, et quand (point-in-time). Une relecture n'ajoute
  que les joueurs absents de la première, à leur propre heure.
- `player_match_stats` : minutes, note, buts, passes décisives (un nombre absent ne remplace
  pas la valeur connue) et la ligne complète du fournisseur (remplacée par la dernière lecture
  non vide).
- `fixture_details`, le marqueur : statut du match au moment de la lecture, et indicateurs
  `has_*` qui ne repassent jamais à faux.

Un match demandé mais absent de la réponse est redemandé une fois au passage suivant
(`fixture_details.missing_reads`), puis plus jamais : une absence passagère du fournisseur est
rattrapée, une absence durable ne coûte pas une requête à chaque reprise. Le rapport le compte
comme sans tirs cadrés.

Les relectures (match lu avant sa fin, ou absent d'une réponse) sont toujours demandées au
fournisseur : un lot de mêmes ids a la même clé de cache que la lecture incomplète, et la
réponse en cache est justement celle qui l'a laissé incomplet.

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
- Le cache brut des saisons passées est relu sans limite d'âge : relancer le backfill ne coûte
  rien. Celui de la saison en cours est redemandé passé un âge maximal (matchs 1 h, référence
  et absences 6 h, stats joueurs 3 jours), pour ne pas rejouer un état périmé par-dessus les
  mises à jour du worker.
- Un match terminé ne repasse jamais « à venir » ou « en cours » : une réponse plus ancienne
  ne change ni son statut ni son coup d'envoi.

### Porte de couverture

`data-report --details --strict` exige, pour chaque compétition-saison :

- résultats au-delà de 95 % des matchs déjà joués : terminés, ou dont le coup d'envoi date de
  plus de 3 h, hors matchs reportés, annulés, arrêtés, sans date ou attribués sur tapis vert.
  Les matchs à venir de la saison en cours ne comptent pas ;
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
  - lecture du plan sur le compte, comme la CLI ;
  - détail des matchs de la veille, et alerte si des matchs terminés restent sans tirs cadrés ;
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
- Si l'abonnement s'arrête, ou si le détail des nouveaux matchs n'est plus lu, le moteur ne se
  replie pas tout de suite :
  - le modèle B compte les matchs sans tirs cadrés sur les buts seuls, et le poids des tirs
    cadrés baisse à mesure que l'historique vieillit ;
  - le repli A n'arrive que lorsqu'une équipe a moins de 5 matchs avec tirs cadrés dans la
    fenêtre de 1 100 jours, soit environ trois ans plus tard ;
  - entre les deux, rien ne le signale dans `data_quality`.

  D'où deux règles : les tâches planifiées ne sont activées qu'avec un worker qui lit le
  détail de chaque nuit, et le worker alerte quand des matchs terminés restent sans tirs
  cadrés.
- La procédure serveur est dans `docs/exploitation/production.md`, section 13.
