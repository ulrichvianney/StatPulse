# research/

Prototypes et backtests. **Ce dossier n'est jamais importé par la production** : tout
code utile est réécrit, testé et typé dans `packages/py/engine` (phase 2).

## prototype-football/

Prototype de référence validé : chargement des données, référentiel des clubs, modèle
Dixon-Coles + Elo, backtest walk-forward, évaluation, et expériences sur les absences
(API-Sports, simples puis pondérées par l'importance des joueurs). Le code est celui de
l'archive `prototype-football.zip` (version du 25/12/2026), **non modifié** (son
`README.md` d'origine est conservé tel quel).

Relancer le prototype (hors du mono-repo, il a ses propres dépendances) :

```bash
cd research/prototype-football
python -m venv .venv && source .venv/bin/activate    # ou .venv\Scripts\activate sous Windows
pip install -r requirements.txt
./fetch_data.sh               # télécharge les données brutes dans ./raw (ignoré par git)
python build_dataset.py       # -> matches.pkl (ignoré par git)
python backtest.py 2022-07-01 2023-07-01 val.pkl
python backtest.py
python ensemble.py
python evaluate.py            # -> results.json
```

Les fichiers `raw/`, `api_cache/` et `*.pkl` sont exclus du dépôt (`.gitignore`).
`api_sports_fetch.py` lit la clé dans la variable d'environnement `API_SPORTS_KEY`
(ou la demande en saisie masquée) : ne jamais l'écrire dans un fichier.

Chiffres de référence à retrouver : log loss 1N2 du modèle C de 0,9815 sur
5 256 matchs de championnat (2023-24 à 2025-26).

## acceptation-plan-pro/

Backtest d'acceptation du plan Pro : le même walk-forward rejoué sur la base de production
avec le moteur de production (`statpulse backtest`), comparé à
`data/reference/backtest_reference.json`. Méthode, commande et écarts attendus dans son
`README.md` ; le compte rendu de l'exécution sur le serveur y sera versé (agrégats
seulement).
