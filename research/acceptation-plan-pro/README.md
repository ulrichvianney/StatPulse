# Acceptation du plan Pro : backtest sur données réelles

Étape 2 de la phase 6. On rejoue sur la base de production le backtest de référence du
prototype (`data/reference/backtest_reference.json`, walk-forward 2023-24 à 2025-26), avec le
moteur de production. On compare ensuite au prototype : les écarts de couverture et de log
loss sont documentés ici, et tout écart de log loss supérieur à 0,005 est signalé.

Les chiffres ne seront pas identiques : les sources diffèrent (voir plus bas). Ce dossier ne
contient que des agrégats (aucun match, aucune réponse du fournisseur), comme le fichier de
référence.

## Lancer le backtest (serveur, après la reprise et le contrôle de couverture)

La commande lit la base et n'écrit rien : ni pronostic, ni journal, ni instantané. On peut la
relancer autant de fois que nécessaire. Comptez jusqu'à une ou deux heures (un entraînement
par semaine de matchs, sur trois saisons). Lancez-la dans `tmux`, comme la reprise de
l'historique :

```bash
tmux new -s backtest
cd /opt/statpulse
server/compose.sh exec -T api statpulse backtest > acceptation-plan-pro.md
# l'avancement s'affiche à l'écran, le compte rendu va dans le fichier
```

Par défaut, la période est celle de la référence (du 2023-07-01 au 2026-06-30). Pour un
essai court : `--from 2024-08-01 --to 2024-08-31`. `--json` donne les mêmes agrégats en
JSON.

Le fichier `acceptation-plan-pro.md` est ensuite versé dans ce dossier, avec la sortie de
`data-report --details --strict`, et chaque écart signalé y est commenté.

## Méthode

- **Walk-forward, comme la référence** : un entraînement chaque lundi à 00:00 UTC, qui
  pronostique les matchs de la semaine. Aucune donnée postérieure n'entre : seuls les matchs
  terminés depuis plus de 3 heures (`RESULT_DELAY`) sont dans l'historique.
- **Moteur de production** : `build_features(replay=True)` puis `Predictor(CONFIG_C)`, le
  calcul même de `service.compute`. Le test `test_backtest.py` vérifie que chaque probabilité
  est identique à celle d'un pronostic calculé seul, match par match. Le code est
  `packages/py/engine/src/statpulse_engine/backtest.py`, hors de l'empreinte du moteur
  (il ne change aucun pronostic).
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
  - le tout par compétition et par saison, avec la part des matchs passés au repli A.
- **À signaler** : un écart de log loss supérieur à 0,005 (arrondi au dix-millième), sur
  l'ensemble ou pour une compétition, et toute compétition de la référence absente de la base.

## Écarts attendus avant même de lire les chiffres

1. **Sources** : le prototype lisait football-data.co.uk pour les championnats (avec tirs
   cadrés) et openfootball pour les coupes d'Europe (sans tirs cadrés). La base lit tout chez
   API-Sports, tirs cadrés des coupes compris. Le nombre de matchs et la part du modèle B
   changent, surtout en coupe.
2. **Ligue Europa 2025-26** : absente de la source du prototype (ses 330 matchs couvrent
   2023-24 et 2024-25), présente dans la base. Elle s'ajoute à « Ensemble ». Le tableau par
   compétition et par saison isole son effet.
3. **Elo dans la semaine** : le prototype met l'Elo à jour après chaque match, même au milieu
   de la semaine. Le moteur, ici, garde les classements du lundi pour toute la semaine. En
   production, les pronostics de la veille et de H-45 sont calculés près du coup d'envoi :
   leur Elo est plus frais que dans ce backtest. Effet attendu : une log loss un peu plus
   haute ici que celle du moteur en service.
4. **Identité des clubs** : référentiel interne et identifiants API-Sports, au lieu de la
   correspondance par noms du prototype (`teams.py`).

## Résultats

À compléter après l'exécution sur le serveur : compte rendu, contrôle de couverture, et
explication de chaque écart signalé.
