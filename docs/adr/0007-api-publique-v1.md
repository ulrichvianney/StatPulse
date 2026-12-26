# ADR 0007 — API publique en lecture `/v1`

Statut : acceptée (phase 3, étape 1, issue #36)

## Contexte

L'app mobile et le site web lisent les matchs, les pronostics publiés, le track record et le
journal. L'API doit respecter les mêmes règles que le moteur : point-in-time, journal immuable,
heure de l'application (mode normal ou démo, ADR 0006), aucune promesse de gain.

## Décision

1. **Routes** :
   - `GET /v1/competitions` ;
   - `GET /v1/fixtures?date=&competition=&tz=&offset=&limit=` ;
   - `GET /v1/fixtures/{id}` : forme et absences ;
   - `GET /v1/fixtures/{id}/prediction` ;
   - `GET /v1/track-record` et `GET /v1/track-record/backtest` ;
   - `GET /v1/ledger/days/{date}`.

   Les schémas Pydantic explicites (`statpulse_api/schemas.py`) sont la source du client
   TypeScript (`pnpm gen:api`).
2. **Enveloppe** : `{"meta": {"mode", "now"}, "data": …}`, plus `page` (`offset`, `limit` ≤ 200,
   `total`, `next_offset`) pour les listes. `meta.mode = "demo"` sert à afficher le bandeau
   « Démo ». `/health` donne aussi le mode.
3. **Heure de l'application par requête** : en démo, l'heure est relue dans `demo_clock` à chaque
   requête, sans toucher à l'horloge globale du processus.
4. **Point-in-time à l'affichage**. En démo, la base contient déjà le futur. L'API ne montre donc :
   - le score et le statut final qu'à partir du coup d'envoi + 3 h (avant le coup d'envoi :
     `NS`, puis `LIVE` quel que soit le statut final) ;
   - une absence qu'une fois connue (`first_seen_at`, ou en démo l'heure estimée), avec le type
     valable à cette heure ;
   - une ligne du journal (et ses corrections) qu'une fois écrite ;
   - la forme d'une équipe : ses 5 derniers résultats connus avant le match.

   En mode normal, le statut et le score sont ceux de la base, sans délai. Les lignes du
   journal, les règlements du track record et l'état d'un jour (`ledger/days`) restent bornés à
   `now` dans les deux modes. Limite connue en démo : `kickoff_at` est la date finale (après un
   éventuel report).
5. **Pronostics** : toujours relus dans le journal (dernière ligne vivante du match, toutes
   versions de modèle), jamais calculés à la volée. La réponse porte `ledger_seq`, `ledger_hash`
   et `replay`, pour que chacun puisse vérifier la ligne.
6. **Matchs « découverte »** : pour chaque jour UTC, les 2 premiers coups d'envoi du calendrier
   (hors matchs reportés ou annulés) ont `access = "discovery"`, les autres `vip`. Le choix est
   fait par le serveur, est le même pour tous et ne dépend ni de l'heure de lecture ni de l'ordre
   des publications : un match vu en découverte le matin le reste le soir.
   Le masquage des champs VIP selon le compte arrive à l'étape 2 (ADR 0008).
7. **Cache** :
   - seul le `data` est mis en cache (Redis, ou mémoire locale plafonnée si Redis ne répond pas
     au démarrage), par mode, « époque » d'horloge (ancre simulée, ancre réelle et vitesse : un
     `reset` puis `start` à la même date ne ressert rien) et paramètres validés (un paramètre
     inconnu ne crée pas d'entrée ; la liste du jour par défaut est indexée par le jour résolu) ;
   - `meta` est recalculé à chaque requête ;
   - l'époque démo change à chaque `demo advance`, ce qui invalide le cache immédiatement ;
   - durées : 30 s par défaut (`API_CACHE_TTL_SECONDS`), 5 min pour le track record, 1 h pour
     le référentiel, le backtest et un jour scellé ;
   - en-têtes HTTP : `ETag` faible calculé sur `data`, `If-None-Match` (liste, `*`, comparaison
     faible) qui renvoie 304, et `Cache-Control: private, max-age` (la réponse porte les
     compteurs de débit du client, puis ses droits) ;
   - `API_CACHE_TTL_SECONDS=0` coupe le cache de toutes les routes.

   Une panne de Redis ne casse aucune requête.
8. **Limite de débit** : fenêtre fixe d'une minute par client (`API_RATE_LIMIT_PER_MINUTE`,
   120 par défaut).
   - Au-delà : 429 avec `Retry-After`. Les en-têtes `X-RateLimit-*` sont renvoyés.
   - Le client est identifié par son IP. Derrière Caddy, `API_TRUST_PROXY=true` lit le dernier
     élément de `X-Forwarded-For` (celui ajouté par le proxy). L'étape 2 ajoute l'identifiant du
     compte.
   - Si Redis tombe après le démarrage, la limite est levée plutôt que de refuser les requêtes.
9. **Backtest séparé** : `/v1/track-record/backtest` donne les chiffres du prototype, avec la
   mention que le marché à la clôture reste plus précis. `/v1/track-record` ne compte que les
   pronostics publiés avant match et réglés, et donne le seuil de 200.

## Conséquences

- Liste servie depuis le cache en quelques millisecondes ; premier calcul d'une liste du jour :
  environ 0,2 s sur la base locale.
- Une ligne publiée en phase 2 avec la règle de confiance v1 garde sa confiance d'origine : le
  journal fait foi, il n'est jamais réécrit.
- Les tests HTTP (`services/api/tests/test_v1.py`) rejouent une démo synthétique. La CI fournit
  PostgreSQL et Redis (`TEST_REDIS_URL`).
