# statpulse-ingest

Transforme les réponses des fournisseurs (cache brut `raw_payloads`) en lignes du schéma,
de façon **idempotente** (upsert sur l'identifiant fournisseur), avec dates en UTC.

| Module | Rôle |
| --- | --- |
| `normalize.py` | compétitions, saisons (et leur couverture), équipes, matchs, résultats, absences, stats joueurs, détail des matchs, cotes 1N2 (`ingest_odds`) |
| `resolver.py` | `TeamResolver` : id fournisseur, sinon nom ; **jamais de création silencieuse** |
| `unmatched.py` | rapprochement explicite : `adopt`, `map`, et `adopt-all` (aperçu, puis `--yes`) |
| `seed.py` | clubs et alias openfootball initiaux (repris de `teams.py` du prototype) |
| `sync.py` | `sync_reference`, `sync_fixtures`, `sync_fixture_details`, `fetch_details`, `sync_fixtures_by_date`, `sync_injuries`, `sync_player_stats`, `snapshot_odds`, `backfill` |
| `report.py` | `data-report` : couverture par compétition-saison |
| `jobs.py` | trace de chaque tâche dans `job_runs` (début, fin, statut, compteurs, erreur) |

## Règles

- Une équipe inconnue ou ambiguë va dans `unmatched_entities` (et dans les logs) ; le match
  concerné est ignoré tant qu'elle n'est pas rapprochée. Le cache brut évite de redépenser
  du quota après rapprochement. Le contexte de l'entité s'enrichit à chaque lecture : le pays
  lu dans `/teams` reste après la lecture des matchs.
- **Rapprochement groupé** (`statpulse unmatched adopt-all`) :
  - n'écrit rien sans `--yes` ; avec `--yes`, recalcule le plan et crée ce qu'il propose,
    dans une seule transaction (une erreur annule tout), puis liste les équipes créées ;
  - ne crée un club que si son pays est connu et qu'il ne ressemble à aucune équipe du même
    pays (nom, clé, alias), ni à un autre club de la liste, et qu'aucun club d'un autre pays
    (équipe connue ou club déjà prévu dans la liste) ne porte le même nom ;
  - jamais pour un identifiant déjà rattaché à une équipe : `map` le confirme, `adopt` et `map`
    vers une autre équipe le refusent ;
  - le pays est celui du championnat où le club a été vu (clé `league` du contexte, gardée
    quand une coupe d'Europe est lue ensuite), sinon celui que donne `/teams` pour les coupes
    d'Europe (55 fédérations de l'UEFA, `reference_data.ALL_COUNTRY_NAMES`) ;
  - le reste est listé par `unmatched list` avec sa raison et les équipes en cause, pour `map`
    ou `adopt`.
- Un nom sans lettre latine ni chiffre se normalise en chaîne vide : il ne sert jamais au
  rapprochement par nom, et `adopt-all` le laisse au choix manuel.
- Un identifiant en attente dans `unmatched_entities` n'est jamais rattaché ensuite par son nom
  (raison `à confirmer`) : une équipe de même nom apparue entre-temps peut être un homonyme
  d'un autre pays, et aucun de ses matchs n'est écrit avant `map` ou `adopt`.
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
  compositions) est relu une fois le match terminé. Un match terminé demandé mais absent de la
  réponse, terminé en base mais pas chez le fournisseur (statut corrigé après coup), ou lu sans
  tirs cadrés alors que la saison les couvre (statistiques publiées en retard), est redemandé
  une fois au passage suivant, puis plus jamais (`missing_reads`). Avant la fin du match, une
  absence ne compte pas. Ces relectures sont toujours demandées au fournisseur, jamais servies
  par le cache : un lot de mêmes ids a la même clé que la lecture incomplète.
- Point-in-time : une composition est gardée telle qu'à sa première lecture, contenu et heure
  (`lineups.fetched_at`) ; une relecture n'ajoute que les joueurs absents de la première, à
  leur propre heure. Le moteur ne voit une composition qu'à partir de sa lecture. Les tirs
  cadrés sont des faits connus à la fin du match (le moteur les lit 3 h après le coup d'envoi).
- Relecture : un nombre absent de la réponse (tirs cadrés, minutes, note, buts, passes) ne
  remplace pas la valeur connue ; le détail JSON d'un joueur est remplacé par la dernière
  lecture non vide ; les indicateurs `has_*` ne repassent jamais à faux.
- Plan gratuit : l'étape est sautée (le paramètre `ids` y est refusé).

## Cotes (plan Pro, CLV interne)

- `snapshot_odds` lit `/odds?fixture=…&bet=1`, une requête par match, et `ingest_odds` écrit une
  ligne par bookmaker et par issue (`odds_snapshots`). Les cotes ne sont **jamais affichées**
  (ni API, ni app, ni site) et n'entrent pas dans le moteur.
- Chaque relevé porte l'heure à laquelle la réponse a été reçue du fournisseur, pas celle de la
  lecture : relire une réponse en cache n'écrit donc pas de second relevé. Une réponse vide
  (cotes pas encore ouvertes) n'écrit rien. Une cote absente, non finie (NaN, infini) ou hors
  de ]1 ; 100 000[ est ignorée.
- Une erreur sur un match est comptée sans arrêter les suivants, sauf fournisseur injoignable ;
  le quota arrête la lecture. Les compteurs séparent les réponses reçues du fournisseur
  pendant le passage (`received`) de celles reprises du cache (`cached`) : le worker ne compte
  que les premières pour décider qu'une panne doit alerter.

## Réponses rejouées depuis le cache

- Un match final, terminé (`FT`, `AET`, `PEN`) ou décidé (`AWD`, `WO`, `CANC`), ne repasse
  pas à venir, en cours, reporté ou arrêté : une réponse plus ancienne (backfill relancé, autre
  route) ne change ni son statut ni son coup d'envoi. Une décision remplace en revanche un
  match terminé (attribué sur tapis vert après coup) ; le tapis vert et le forfait ne cèdent
  qu'à une autre décision de ce type, jamais à un « terminé » plus ancien. Exception : un match
  annulé puis reprogrammé (statut à venir, coup d'envoi plus tardif) redevient à venir.
- Saisons passées : le cache est relu sans limite d'âge (aucune requête). Saison en cours : une
  réponse en cache est redemandée passé un âge maximal (`CURRENT_SEASON_MAX_AGE` dans
  `sync.py` : matchs 1 h, référence et absences 6 h, stats joueurs 3 jours). Saison
  précédente : redemandée une fois si elle date d'avant sa fin (1er juillet).
- `/leagues` sans couverture pour une saison ne supprime pas celle déjà connue ; un joueur sans
  identifiant (absences, stats de saison, compositions) est ignoré et compté.

## Rapport

`statpulse data-report` : par compétition-saison, résultats, absences, stats joueurs de saison,
puis, rapportés aux matchs terminés, détail lu, tirs cadrés des deux équipes, compositions et
joueurs par match. `--details --strict` : après le backfill du plan Pro, la porte exige aussi
des tirs cadrés pour plus de 95 % des matchs terminés (« n.c. » : saison que le fournisseur ne
couvre pas, non comptée).
