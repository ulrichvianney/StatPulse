# statpulse-providers

Connecteurs de données. **Tout appel externe passe par ce paquet** (règle 5 de
`CLAUDE.md`) : lecture du cache brut avant tout appel, refus d'appeler sous la réserve de
quota, une réponse en erreur n'est jamais mise en cache.

## Contenu

| Module | Rôle |
| --- | --- |
| `base.py` | Interface `Provider` (`name`, `fetch`) : un futur fournisseur l'implémente |
| `api_sports.py` | `ApiSportsProvider` : `status`, `refresh_status`, `leagues`, `teams`, `fixtures` (dont `ids`), `injuries`, `players`, `lineups`, `odds` |
| `cache.py` | `RawPayloadStore` : cache dans `raw_payloads`, hash des paramètres, détection de `errors` |
| `quota.py` | `QuotaGuard` : compteur par jour UTC (`provider_quota`) et réserve |
| `config.py` | Identifiants de compétitions (39, 140, 135, 78, 61, 2, 3), limites par plan |
| `factory.py` | `build_api_sports(settings, sessions)` |

## Règles de fonctionnement

- **Cache** : clé = hash de (fournisseur, endpoint, paramètres normalisés). Une entrée plus
  ancienne que `max_age` est remplacée ; sans `max_age`, le cache fait foi.
- **Quota** : reste = minimum entre `limite - appels comptés` et le dernier
  `x-ratelimit-requests-remaining` lu. Réserve par défaut : 5 % de la limite du jour.
  HTTP 429, ou message d'erreur contenant « request » et « limit », lève `QuotaExceeded`.
  Une limite par minute (`rateLimit`) lève `RateLimited` : réessayer plus tard.
- **Plans** : gratuit = saisons 2022 à 2024, page ≤ 3, pas de `ids` (`PlanLimitError`
  avant tout appel réseau). Pro = toutes les saisons, lots de 20 matchs avec `ids`.
  `refresh_status()` lit `/status` (sans consommer de requête), adopte le plan réel (un
  abonnement inactif compte comme gratuit) et relève le quota du jour : la limite lue remplace
  `API_SPORTS_DAILY_LIMIT`, le consommé côté fournisseur corrige notre compteur. Le backfill
  l'appelle avant de commencer ; `API_SPORTS_PLAN` n'est qu'une valeur de départ.
- **Cotes** (`odds`, un marché à la fois avec `bet`) : usage interne (CLV), jamais affichées.
- **Réseau** : en cas de coupure, nouvelles tentatives après 10 s, 30 s puis 60 s, puis
  `NetworkFailure`.
- **Secret** : la clé n'est lue que pour l'en-tête `x-apisports-key`. Elle n'apparaît ni dans
  les journaux, ni dans les erreurs, ni dans `repr`.

## Configuration

Variables d'environnement (voir `.env.example`) : `API_SPORTS_KEY`, `API_SPORTS_PLAN`,
`API_SPORTS_DAILY_LIMIT`, `PROVIDER_QUOTA_RESERVE`.

## Tests

Aucun test n'appelle le réseau (`respx`). Les réponses sont des fixtures **synthétiques**
dans `tests/fixtures/` : aucune donnée réelle du fournisseur n'est commitée. Les tests
utilisent PostgreSQL (`TEST_DATABASE_URL`).
