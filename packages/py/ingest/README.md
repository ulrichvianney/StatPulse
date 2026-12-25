# statpulse-ingest

Transforme les réponses des fournisseurs (cache brut `raw_payloads`) en lignes du schéma,
de façon **idempotente** (upsert sur l'identifiant fournisseur), avec dates en UTC.

| Module | Rôle |
| --- | --- |
| `normalize.py` | compétitions, saisons, équipes, matchs, résultats, absences, stats joueurs |
| `resolver.py` | `TeamResolver` : id fournisseur, sinon nom ; **jamais de création silencieuse** |
| `seed.py` | clubs et alias openfootball initiaux (repris de `teams.py` du prototype) |
| `sync.py` | `sync_reference`, `sync_fixtures`, `sync_fixtures_by_date`, `sync_injuries`, `sync_player_stats`, `backfill` |
| `jobs.py` | trace de chaque tâche dans `job_runs` (début, fin, statut, compteurs, erreur) |

## Règles

- Une équipe inconnue ou ambiguë va dans `unmatched_entities` (et dans les logs) ; le match
  concerné est ignoré tant qu'elle n'est pas rapprochée. Le cache brut évite de redépenser
  du quota après rapprochement.
- `score.fulltime` est le score à 90 minutes ; prolongation et tirs au but sont stockés à part.
- `backfill` s'arrête proprement (`paused`) quand le quota est atteint et indique l'étape
  où reprendre ; le relancer ne coûte aucune requête pour ce qui est en cache.
