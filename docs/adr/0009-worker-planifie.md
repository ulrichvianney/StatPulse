# ADR 0009 — Worker planifié (Celery Beat)

Statut : acceptée (phase 3, étape 3, issue #38)

## Contexte

Les pronostics, recalculs, règlements et scellements doivent tourner seuls, à heure fixe.
Ils doivent respecter les gardes du journal, le quota du fournisseur et ne jamais produire
deux fois le même effet. Le mode démo a déjà son moteur d'échéances (`schedule.run_window`,
ADR 0006).

## Décision

1. **Planification** (`statpulse_worker.app.PRODUCTION_SCHEDULE`, heures UTC) :

   | Tâche | Quand | Effet |
   |---|---|---|
   | `statpulse.night_sync` | 03:00 | matchs de la veille (résultats), du jour et du lendemain ; absences de la saison en cours (7 compétitions, cache de 20 h : relues chaque nuit) ; puis, plan Pro, détail des matchs terminés (tirs cadrés, compositions, stats joueurs, ADR 0016 ; la première semaine de juillet, aussi pour la saison qui vient de finir) et stats joueurs de la saison précédente (importance des absents), relues une fois après sa fin |
   | `statpulse.day_before` | 18:00 | pronostics `provisional` des matchs du lendemain du créneau (même exécutée en retard après minuit) |
   | `statpulse.near_kickoff` | toutes les 5 min | plan Pro : compositions officielles des matchs de l'heure qui vient (60 s au plus, plan compris) ; puis recalcul des matchs qui commencent dans les 45 min ; `supersede` seulement si une probabilité 1N2 bouge de 0,5 point ou plus |
   | `statpulse.odds_snapshots` | toutes les 15 min | plan Pro : cotes 1N2 au créneau des pronostics J-1 (après 18:00 UTC pour les matchs du lendemain), puis dans le dernier quart d'heure avant le coup d'envoi (CLV interne, jamais affichées, ADR 0016) ; échec si des relevés sont en erreur sans aucune réponse reçue du fournisseur pendant le passage (une réponse reprise du cache ne compte pas) |
   | `statpulse.settle` | toutes les 15 min | règlement 3 h après le coup d'envoi ; resynchronise d'abord le jour si le résultat d'un match pronostiqué manque (au plus une fois par 3 h et par jour, jamais un statut figé : reporté, suspendu, interrompu ; 180 s au plus) |
   | `statpulse.seal` | 00:05 | hash du ou des jours écoulés |
   | `statpulse.weekly_retrain` | lundi 04:00 | préparé, désactivé |
   | `statpulse.purge_feedback` | 02:30 | avis de l'app plus vieux que la durée de conservation (ADR 0017) |

2. **Activation par configuration** : Beat est intégré au conteneur worker (`celery worker -B`),
   mais la planification reste vide tant que `STATPULSE_BEAT_ENABLED` n'est pas vrai. Seule
   exception : sur le serveur de production (`STATPULSE_MODE=production`), la surveillance
   (`statpulse.watchdog`, ADR 0015) et la purge des avis (`statpulse.purge_feedback`) sont
   planifiées même sans les autres tâches. En mode démo, seuls `statpulse.demo_tick` et l'envoi
   des notifications sont planifiés (chaque minute), plus la purge des avis à heure réelle (la
   table est commune aux deux modes) : jamais les tâches de production. La vitesse est lue en base
   (`demo start --speed`) ; le tick ne fait rien, sans erreur, si la démo n'est pas démarrée
   ou si sa vitesse est nulle. Il prend le verrou des avances sans attendre : pendant un
   `demo advance`, il s'efface au lieu de faire la queue.
   - **Une seule réplique** du conteneur worker : Beat est intégré (`-B`), deux répliques
     déclencheraient chaque échéance deux fois (sans double effet grâce aux verrous, mais avec
     des appels inutiles).
   - **Échéances manquées** : règlement et scellement sont rattrapés au démarrage du worker
     (`statpulse.catch_up`, ADR 0011). Un J-1 manqué n'est pas rejoué : les pronostics partent
     au premier recalcul H-45, marqués publiés en retard.
   - **Délais** : chaque tâche a un `soft_time_limit` et un `time_limit` (de 50 s pour le tick
     démo à 30 min pour le réentraînement) ; une exécution sautée à cause du verrou est
     journalisée en avertissement.
3. **Verrou par tâche** : `pg_try_advisory_lock` sur une clé dérivée du nom de la tâche. Le verrou
   est tenu sur une connexion dédiée en autocommit, qui ne retourne au pool qu'après le
   déverrouillage. Une exécution qui trouve le verrou pris s'arrête sans rien écrire.
   - Ce point a révélé un défaut du verrou démo (ADR 0006), corrigé ici. Rendre la connexion
     au pool après le verrouillage permettait à une autre session de le reprendre sur la même
     connexion, car les verrous de session sont réentrants.
4. **Traçabilité** : chaque exécution écrit une ligne `job_runs` (`success`, `paused` ou
   `failed`, avec ses compteurs). Les synchronisations qu'elle lance ont leurs propres lignes.
5. **Quota** :
   - les appels passent par `packages/py/providers` (cache brut, réserve de quota) ;
   - `QuotaExceeded` met la tâche en pause (`paused`) sans échec ;
   - une limite de plan (saison refusée par le plan gratuit) est notée dans `errors`, et la
     tâche continue.

   La synchronisation de nuit coûte 10 appels (3 jours de matchs et 7 compétitions
   d'absences). Avec le plan Pro s'y ajoutent un appel par lot de 20 matchs terminés à
   détailler (en général un par compétition) et, une fois par an après le 1er juillet,
   quelques centaines pour les stats joueurs de la saison écoulée. Le règlement ne coûte un
   appel que si un résultat dû manque, au plus 8 par jour et par date de match. Un quota
   atteint pendant cette resynchronisation n'empêche pas de régler ce qui est déjà en base.

   Plan Pro (ADR 0016) : le plan est lu sur le compte (`/status`, gratuit) avant chaque tâche
   qui appelle le fournisseur ; s'il est illisible, `API_SPORTS_PLAN` reste la valeur. Deux
   exceptions :
   - le recalcul H-45 le lit lui-même, dans le temps borné des compositions ; s'il est
     illisible, ce passage se fait sans compositions ;
   - le règlement et le rattrapage ne le lisent pas : leur resynchronisation par date n'en
     dépend pas.

   Les compositions coûtent un appel par lot de 20 matchs et par passage, dans l'heure qui précède
   le coup d'envoi, jusqu'à ce que les deux équipes aient la leur. Les cotes coûtent environ
   deux appels par match. Au total, quelques centaines d'appels par jour au plus, sur 7 500.

   Le travail en base n'attend jamais le fournisseur. Le recalcul H-45, le règlement et le
   rattrapage prennent un fournisseur « rapide » (requêtes de 10 s, sans nouvel essai), et
   leurs appels préalables ont un temps borné : compositions et lecture du plan 60 s,
   resynchronisation 180 s. Quota atteint, fournisseur en erreur ou muet, réponse de forme
   inattendue : le recalcul et le règlement se font quand même, sur ce qui est en base. Sans
   clé API aussi : le fournisseur n'est alors pas construit.
6. **Idempotence** :
   - J-1 et H-45 passent par les gardes du journal : une ligne vivante par match, et un
     `supersede` seulement si les probabilités bougent ;
   - un règlement est unique par ligne ;
   - un jour n'est scellé qu'une fois.

   Deux exécutions donnent donc un seul effet (tests `services/worker/tests/test_scheduled.py`).
7. **Réentraînement** (règle 6) : `STATPULSE_RETRAIN_ENABLED` est faux par défaut. La règle de
   déploiement est en place (`may_deploy`) : la log loss et l'écart de calibration ne doivent
   pas se dégrader, sur au moins autant de matchs que le backtest de référence. Même activée,
   la tâche ne déploie rien tant que le backtest de validation n'est pas branché.

## Écarts

- **Compositions officielles** : avec le plan gratuit, elles ne sont pas récupérées. Avec le
  plan Pro, elles sont lues dans l'heure qui précède le coup d'envoi (ADR 0016). Dans les deux
  cas, le recalcul H-45 tourne toutes les 5 min jusqu'au coup d'envoi sans les attendre. Les
  compositions n'entrent pas dans les probabilités : un recalcul qui publie les voit dans
  l'indice de confiance (`lineups_known`), mais seules elles ne font pas publier.
- **« Stats de la veille »** :
  - les tirs cadrés et les stats joueurs par match sont lus chaque nuit avec le plan Pro
    (détail des matchs, ADR 0016) ;
  - les statistiques joueurs de saison par équipe (quelques dizaines d'appels par compétition)
    ne sont lues que pour la saison précédente : la couche absences pondère les joueurs par
    cette saison-là. Le worker (plan Pro) la relit une fois après sa fin ; elle ne change plus
    ensuite. Le backfill (`ingest backfill`) alimente les autres.
- **Saisons** : la saison en cours est calculée depuis la date (bascule au 1er juillet). Avec le
  plan gratuit (saisons 2022 à 2024), les absences d'une saison récente sont refusées avant tout
  appel et notées.
