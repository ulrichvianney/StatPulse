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
   | `statpulse.night_sync` | 03:00 | matchs de la veille (résultats), du jour et du lendemain ; absences de la saison en cours (7 compétitions, cache de 20 h : relues chaque nuit) |
   | `statpulse.day_before` | 18:00 | pronostics `provisional` des matchs du lendemain du créneau (même exécutée en retard après minuit) |
   | `statpulse.near_kickoff` | toutes les 5 min | recalcul des matchs qui commencent dans les 45 min ; `supersede` seulement si une probabilité 1N2 bouge de 0,5 point ou plus |
   | `statpulse.settle` | toutes les 15 min | règlement 3 h après le coup d'envoi ; resynchronise d'abord le jour si le résultat d'un match pronostiqué manque (au plus une fois par 3 h et par jour, jamais un statut figé : reporté, suspendu, interrompu) |
   | `statpulse.seal` | 00:05 | hash du ou des jours écoulés |
   | `statpulse.weekly_retrain` | lundi 04:00 | préparé, désactivé |

2. **Activation par configuration** : Beat est intégré au conteneur worker (`celery worker -B`),
   mais la planification reste vide tant que `STATPULSE_BEAT_ENABLED` n'est pas vrai. Seule
   exception : sur le serveur de production (`STATPULSE_MODE=production`), la surveillance
   (`statpulse.watchdog`, ADR 0015) est planifiée même sans les autres tâches. En mode
   démo, seuls `statpulse.demo_tick` et l'envoi des notifications sont planifiés (chaque
   minute) : jamais les tâches de production. La vitesse est lue en base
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

   La synchronisation de nuit coûte au plus 10 appels (3 jours de matchs et 7 compétitions
   d'absences). Le règlement ne coûte un appel que si un résultat dû manque, au plus 8 par jour
   et par date de match. Un quota atteint pendant cette resynchronisation n'empêche pas de
   régler ce qui est déjà en base.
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

- **Compositions officielles** : elles ne sont pas récupérées (plan gratuit). Le recalcul H-45
  tourne donc toutes les 5 min jusqu'au coup d'envoi, sans attendre les compositions.
- **« Stats de la veille »** :
  - les statistiques de match (tirs cadrés) ne sont pas fournies par une route du plan gratuit
    déjà branchée ;
  - les statistiques joueurs par équipe coûtent environ 40 appels par compétition, ce qui est
    incompatible avec 100 appels par jour.

  Elles restent alimentées par le backfill (`ingest backfill`). Leur planification est à faire
  avec le plan Pro.
- **Saisons** : la saison en cours est calculée depuis la date (bascule au 1er juillet). Avec le
  plan gratuit (saisons 2022 à 2024), les absences d'une saison récente sont refusées avant tout
  appel et notées.
