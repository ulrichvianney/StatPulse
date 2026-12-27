# statpulse-ingest

Transforme les réponses des fournisseurs (cache brut `raw_payloads`) en lignes du schéma,
de façon **idempotente** (upsert sur l'identifiant fournisseur), avec dates en UTC.

| Module | Rôle |
| --- | --- |
| `normalize.py` | compétitions, saisons (et leur couverture), équipes, matchs, résultats, absences, stats joueurs, détail des matchs |
| `resolver.py` | `TeamResolver` : id fournisseur, sinon nom ; **jamais de création silencieuse** |
| `seed.py` | clubs et alias openfootball initiaux (repris de `teams.py` du prototype) |
| `sync.py` | `sync_reference`, `sync_fixtures`, `sync_fixture_details`, `sync_fixtures_by_date`, `sync_injuries`, `sync_player_stats`, `backfill` |
| `report.py` | `data-report` : couverture par compétition-saison |
| `jobs.py` | trace de chaque tâche dans `job_runs` (début, fin, statut, compteurs, erreur) |

## Règles

- Une équipe inconnue ou ambiguë va dans `unmatched_entities` (et dans les logs) ; le match
  concerné est ignoré tant qu'elle n'est pas rapprochée. Le cache brut évite de redépenser
  du quota après rapprochement.
- `score.fulltime` est le score à 90 minutes ; prolongation et tirs au but sont stockés à part.
- `backfill` s'arrête proprement (`paused`) quand le quota est atteint et indique l'étape
  où reprendre ; le relancer ne coûte aucune requête pour ce qui est en cache.
- **Saisons du backfill** (`--all`) : 2024, 2023 puis 2022 avec le plan gratuit ; de la saison
  en cours jusqu'à 2015-16 avec le plan Pro, la plus récente d'abord. Le plan est lu sur le
  compte (`/status`) avant de commencer.
- **Couverture** : `/leagues` dit, saison par saison, ce que le fournisseur couvre
  (`seasons.coverage`). Une étape explicitement non couverte (absences, stats joueurs, détail)
  est sautée sans appel (`job_runs.status = skipped`) ; inconnue, elle est tentée.

## Détail des matchs (plan Pro)

- `/fixtures?ids=` par lots de 20, du plus ancien au plus récent, une transaction par lot :
  tirs cadrés et tirs (`team_match_stats`), compositions (`lineups`), statistiques de chaque
  joueur (`player_match_stats`). Le statut et le score du match sont mis à jour au passage.
- `fixture_details` garde, match par match, ce que le détail contenait et le statut du match à
  la lecture. Un match terminé déjà lu n'est plus demandé ; un détail lu avant la fin (les
  compositions) est relu une fois le match terminé ; un match demandé mais absent de la
  réponse est marqué, pour ne pas être redemandé à chaque reprise.
- Point-in-time : une composition garde l'heure de sa première lecture (`lineups.fetched_at`,
  jamais réécrite) ; le moteur ne la voit qu'à partir de là. Les tirs cadrés sont des faits
  connus à la fin du match (le moteur les lit 3 h après le coup d'envoi).
- Une relecture vide n'efface rien : une valeur absente ne remplace pas une valeur connue.
- Plan gratuit : l'étape est sautée (le paramètre `ids` y est refusé).

## Rapport

`statpulse data-report` : par compétition-saison, résultats, absences, stats joueurs de saison,
puis, rapportés aux matchs terminés, détail lu, tirs cadrés des deux équipes, compositions et
joueurs par match. `--details --strict` : après le backfill du plan Pro, la porte exige aussi
des tirs cadrés pour plus de 95 % des matchs terminés (« n.c. » : saison que le fournisseur ne
couvre pas, non comptée).
