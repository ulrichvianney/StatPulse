# Simulateur API-Sports (plan Pro)

Faux API-Football v3 pour la répétition générale sur le poste (phase 6 bis, issues #112 et
#113). Le backfill, le worker et le moteur tournent contre lui en plan Pro, de bout en bout, sans
acheter le plan Pro et sans consommer le vrai quota. **Jamais utilisé en production.**

L'application ne change pas : seules `API_SPORTS_BASE_URL` et `API_SPORTS_MEDIA_URL` pointent sur
le simulateur. Laissées vides, ce sont les vrais hôtes. En mode production, elles sont refusées
au démarrage, sauf si `STATPULSE_REHEARSAL=true` déclare la répétition locale. Cette variable
n'existe jamais sur le serveur.

**Base dédiée.** La clé du cache `raw_payloads` ne contient pas l'hôte. Une base qui a servi à
la répétition contient donc des réponses du simulateur (synthétiques et décalées) qui seraient
relues comme vraies. On utilise une base propre à la répétition, jetée ensuite. On n'exporte
jamais une telle base avec `export-db`.

## Ce qu'il fait

| Point d'accès | Réponse |
|---|---|
| `/status` | plan `Pro` actif, requêtes du jour (ne consomme rien) |
| `/leagues?id=` | les 7 compétitions, saisons 2015 à la saison en cours, couverture selon les données |
| `/teams?league=&season=` | équipes de la source, sinon déduites des matchs |
| `/fixtures?league=&season=` · `?date=` · `?ids=` (20 au plus) | matchs à venir, en cours ou terminés selon l'horloge ; `ids` ajoute le détail |
| `/fixtures/lineups?fixture=` | compositions, publiées 60 min avant le coup d'envoi |
| `/injuries?league=&season=` | absences de la source, visibles 3 jours avant le match |
| `/players?team=&season=&page=` | statistiques de saison, 20 par page ; saison en cours : au prorata des matchs joués |
| `/odds?fixture=&bet=1` | cotes 1N2 de deux bookmakers simulés, de J-14 à J+7 (CLV interne seulement) |
| `/football/teams/{id}.png` | image unie générée (jamais un vrai logo), sans clé |

Le plan Pro est imité de bout en bout : en-têtes `x-ratelimit-requests-limit` et
`x-ratelimit-requests-remaining` pour le jour, `X-RateLimit-Limit` et `X-RateLimit-Remaining`
pour la minute. Les erreurs métier reviennent en HTTP 200 avec `errors` : clé absente, quota du
jour atteint, limite par minute, plus de 20 `ids`. Avec le plan `Free` (`/__mock/plan`), les
refus du plan gratuit sont imités aussi.

### Données

- **Source** (`MOCK_API_SPORTS_SOURCE`, chemins séparés par `;`, **hors du dépôt**) : dossiers
  `api_cache`, archives `.zip` de ces fichiers, ou export de `raw_payloads`. Les réponses en
  erreur sont ignorées, notamment les refus du plan gratuit, qui ne sont jamais rejoués.
  Sans source, ce sont les fixtures synthétiques des tests d'ingestion.
- **Décalage** (`MOCK_API_SPORTS_SHIFT_YEARS=auto`) : la dernière saison de la source devient la
  saison en cours. Les dates avancent de 364 jours par an, le jour de la semaine est donc gardé.
- **Synthétique et déterministe**, pour ce que le plan gratuit ne donne pas. Deux lancements
  donnent les mêmes réponses :
  - tirs cadrés au moins égaux aux buts, statistiques d'équipe cohérentes ;
  - compositions en 4-3-3 tirées des joueurs les plus utilisés, sans les absents du match ;
  - statistiques par joueur et événements dont la somme fait le score ;
  - cotes dérivées de la force des équipes sur la saison, avec une marge de 5 et 6,5 % ;
  - effectif inventé (identifiants à partir de 80 000 000) pour une équipe sans statistiques.

Un match encore « à venir » dans la source (lu avant d'être joué) passe « reporté » (`PST`)
3 heures après son coup d'envoi. Une décision (`AWD`, `WO`), un report ou une annulation est
rendu tel que la source le donne, sans composition ni statistiques.

Limites connues :
- La force qui sert aux cotes est calculée sur toute la saison source, matchs à venir compris.
  C'est sans effet sur le moteur, qui n'utilise pas les cotes.
- Les minutes des buts ne suivent pas le score à la mi-temps. C'est sans effet aussi :
  l'ingestion ne lit pas les événements.
- Horloges : l'application choisit la saison en cours d'après l'heure réelle. Le décalage
  `auto` suit celle du simulateur. Avec `MOCK_API_SPORTS_NOW` loin de l'heure réelle, on fixe
  donc `MOCK_API_SPORTS_SHIFT_YEARS` à la main.

Rien de ce qui est lu ou produit n'est écrit dans le dépôt (règle 11). `export-db` refuse un
dossier de sortie situé dans le dépôt.

## Commandes

```bash
# volumes lus, sans aucune valeur (sûr à copier dans une documentation)
MOCK_API_SPORTS_SOURCE="C:/chemin/hors/depot/api_cache" MOCK_API_SPORTS_SHIFT_YEARS=auto \
  uv run python -m mock_api_sports summary          # depuis tools/mock-api-sports

# simulateur sur http://localhost:8080
uv run python -m mock_api_sports serve

# export de la base de développement (URL lue dans DATABASE_URL, jamais affichée)
uv run python -m mock_api_sports export-db --out "C:/chemin/hors/depot/raw_payloads"

# image de la répétition (depuis la racine du dépôt)
docker build -f tools/mock-api-sports/Dockerfile -t statpulse-mock-api-sports .
```

Variables d'environnement :

| Variable | Défaut | Rôle |
|---|---|---|
| `MOCK_API_SPORTS_SOURCE` | fixtures des tests | chemins de la source, séparés par `;` |
| `MOCK_API_SPORTS_SHIFT_YEARS` | `0` | décalage des saisons, ou `auto` |
| `MOCK_API_SPORTS_NOW` | heure réelle | heure de départ de l'horloge simulée (ISO) |
| `MOCK_API_SPORTS_SPEED` | `1` | vitesse de l'horloge simulée |
| `MOCK_API_SPORTS_PLAN` | `Pro` | plan annoncé par `/status` (`Free` imite ses refus) |
| `MOCK_API_SPORTS_DAILY_LIMIT` | `7500` | quota du jour (jour UTC de l'horloge du simulateur, simulé quand elle est pilotée) |
| `MOCK_API_SPORTS_PER_MINUTE` | `300` | limite par minute (`0` : aucune) |
| `MOCK_API_SPORTS_LINEUP_LEAD_MINUTES` | `60` | délai de publication des compositions |
| `MOCK_API_SPORTS_INJURY_LEAD_DAYS` | `3` | délai de publication des absences |
| `MOCK_API_SPORTS_HOST`, `MOCK_API_SPORTS_PORT` | `0.0.0.0`, `8080` | écoute |

## Pilotage pendant la répétition

Les routes d'administration n'ont pas d'authentification. Elles restent sur le réseau interne
de la répétition, ou sur un port lié à `127.0.0.1`, et ne sont jamais exposées ailleurs :

```bash
curl -s localhost:8080/__mock/state                      # horloge, quota, pannes en attente
curl -s -XPOST localhost:8080/__mock/clock -d '{"now":"2026-12-30T18:00:00Z","speed":60}'
curl -s -XPOST localhost:8080/__mock/quota -d '{"used":6100}'   # quota à plus de 80 %
curl -s -XPOST localhost:8080/__mock/faults -d '{"mode":"drop","path":"/fixtures","times":3}'
curl -s -XDELETE localhost:8080/__mock/faults
curl -s -XPOST localhost:8080/__mock/reset               # heure réelle, quota à zéro, sans panne
```

Pannes possibles :

| Mode | Effet |
|---|---|
| `errors` | HTTP 200 avec `errors` |
| `http429`, `http500` | code HTTP correspondant |
| `ratelimit` | limite par minute atteinte |
| `quota` | quota du jour atteint |
| `drop` | coupure réseau : connexion fermée sans réponse |
| `slow` | réponse retardée de `seconds` |

`times` vaut `-1` pour une panne qui dure jusqu'au `DELETE`.

La clé reçue n'est que vérifiée non vide : elle n'est jamais journalisée.

## Tests

`uv run pytest tools` couvre les formats, l'horloge, le détail synthétique, les pannes et le
déterminisme. Avec `TEST_DATABASE_URL`, il fait aussi un backfill Pro de bout en bout : vrai
connecteur, vraie ingestion, cotes, coupure réseau et logo.
