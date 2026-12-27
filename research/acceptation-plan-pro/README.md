# Acceptation du plan Pro : backtest sur données réelles

Étape 2 de la phase 6. On rejoue sur la base de production le backtest de référence du
prototype (`data/reference/backtest_reference.json`, walk-forward 2023-24 à 2025-26), avec le
moteur de production. On compare ensuite au prototype : les écarts de couverture et de log
loss sont documentés ici, et tout écart de log loss supérieur à 0,005 est signalé.

Les chiffres ne seront pas identiques : les sources diffèrent (voir plus bas). Ce dossier ne
contient que des agrégats (aucun match, aucune réponse du fournisseur), comme le fichier de
référence.

## Lancer le backtest (serveur, après la reprise et le contrôle de couverture)

La commande lit la base et n'écrit rien : ni pronostic, ni journal, ni instantané, ni version
de modèle (ses transactions sont en lecture seule). On peut la relancer autant de fois que
nécessaire. Comptez jusqu'à une ou deux heures (un entraînement par semaine de matchs, sur
trois saisons). Lancez-la dans `tmux`, comme la reprise de l'historique :

```bash
tmux new -s backtest
cd /opt/statpulse
server/compose.sh exec -T api nice -n 10 statpulse backtest > acceptation-plan-pro.md; echo "code : $?"
head -n 1 acceptation-plan-pro.md
# l'avancement s'affiche à l'écran, le compte rendu va dans le fichier
```

Attendu : `code : 0` et un fichier qui commence par `# Backtest d'acceptation`. `nice` laisse
la priorité à l'API, qui partage le processeur du conteneur pendant le calcul. Un déploiement
ou un redémarrage de l'API interrompt la commande : relancez-la de même.

Par défaut, la période est celle de la référence (du 2023-07-01 au 2026-06-30). Pour un
essai court : `--from 2024-08-01 --to 2024-08-31`. `--json` donne les mêmes agrégats en
JSON.

Le fichier `acceptation-plan-pro.md` est ensuite versé dans ce dossier, avec la sortie de
`data-report --details --strict`, et chaque écart signalé y est commenté.

## Méthode

- **Walk-forward, comme la référence** : un entraînement chaque lundi à 00:00 UTC, qui
  pronostique les matchs de la semaine. Aucune donnée postérieure n'entre : l'historique d'un
  entraînement ne contient que des matchs terminés, commencés au moins 3 heures avant le lundi
  00:00 UTC (`RESULT_DELAY`). Un match commencé le dimanche à 20:00 UTC y entre donc.
- **Moteur de production** : `build_features(replay=True)` puis `Predictor(CONFIG_C)`, le
  calcul même de `service.compute`. Le test `test_backtest.py` le vérifie chaque semaine :
  deux matchs, et un match de coupe joué avec prolongation, ont exactement les probabilités
  de `service.compute` calculé seul au même lundi. Le code est
  `packages/py/engine/src/statpulse_engine/backtest.py`, hors de l'empreinte du moteur
  (il ne change aucun pronostic, et un test vérifie qu'aucun module de l'empreinte ne
  l'importe).
- **Périmètre** : les matchs terminés de la base (FT, AET, PEN), issue au score à
  90 minutes. Les tours préliminaires des coupes d'Europe sont écartés, comme dans la
  référence : tour « qualifying » ou « preliminary », ou match de coupe avant le 1er septembre
  de sa saison. Les barrages de février (« Knockout Round Play-offs ») restent.
- **Mesures**, définies comme dans la référence :
  - log loss 1N2 ;
  - taux de favori juste (issue la plus probable) ;
  - calibration : tranches de 10 points sur les trois probabilités de chaque match, tranches
    d'au moins 30 probabilités, écart moyen pondéré en points ;
  - confiance haute : seuil lu dans le fichier de référence (0,6) ;
  - log loss et favori juste aussi par compétition, par saison, et par compétition et saison
    (calibration et confiance haute restent sur l'ensemble) ;
  - la part des matchs passés au repli A.
- **À signaler** : un écart de log loss supérieur à 0,005 (arrondi au dix-millième), sur
  l'ensemble ou pour une compétition, et toute compétition de la référence absente de la base.

## Écarts attendus avant même de lire les chiffres

1. **Sources** : le prototype lisait football-data.co.uk pour les championnats (avec tirs
   cadrés) et openfootball pour les coupes d'Europe (sans tirs cadrés). La base lit tout chez
   API-Sports, tirs cadrés des coupes compris. Le nombre de matchs et la part du modèle B
   changent, surtout en coupe.
2. **Ligue Europa 2025-26** : absente de la source du prototype (ses 330 matchs couvrent
   2023-24 et 2024-25), présente dans la base. Elle s'ajoute à « Ensemble » et à la ligne
   « Ligue Europa » du tableau par compétition, qui peut donc être signalée à cause d'elle
   seule (environ 190 matchs). Le tableau « Par compétition et saison » donne chaque saison à
   part : la Ligue Europa des deux saisons de la référence se recalcule à partir de ses lignes
   2023-24 et 2024-25 (moyenne des log loss pondérée par le nombre de matchs), et c'est ce
   chiffre qui se compare à la référence.
3. **Elo dans la semaine** : le prototype met l'Elo à jour après chaque match, même au milieu
   de la semaine. Le moteur, ici, garde les classements du lundi pour toute la semaine. En
   production, les pronostics de la veille et de H-45 sont calculés près du coup d'envoi :
   leur Elo est plus frais que dans ce backtest. Effet attendu : une log loss un peu plus
   haute ici que celle du moteur en service.
4. **Identité des clubs** : référentiel interne et identifiants API-Sports, au lieu de la
   correspondance par noms du prototype (`teams.py`).
5. **Historique des coupes d'Europe** : les tours préliminaires sont écartés des matchs
   pronostiqués, pas de l'historique d'entraînement. La base les contient, avec leurs clubs
   adoptés, et le moteur les y compte comme en production (aucun filtre sur le tour). Le
   prototype n'avait que la phase principale, et seulement depuis 2019-20
   (`prototype-football/fetch_data.sh`). Les niveaux Elo et les forces d'attaque et de
   défense tiennent donc compte de matchs qu'il ignorait : effet attendu surtout en Ligue des
   champions et en Ligue Europa.
6. **Barrages de championnat** : tout match de championnat est pronostiqué. Si le
   fournisseur range un barrage de relégation sous l'identifiant du championnat (non vérifié),
   il est compté alors que la référence n'en a pas (Bundesliga : 918 = 3 × 306 matchs). Cela
   se lit dans les effectifs du tableau « Par compétition et saison » : un ou deux matchs de
   plus par saison.

## Résultats

À compléter après l'exécution sur le serveur : compte rendu, contrôle de couverture, et
explication de chaque écart signalé.
