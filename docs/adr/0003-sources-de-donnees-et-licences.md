# ADR 0003 — Sources de données et licences

- **Statut** : accepté
- **Date** : 2026-12-25

## Contexte

StatPulse affiche de l'analyse dérivée de données de football : résultats, absences,
statistiques de joueurs, et cotes collectées pour mesurer le CLV. Le prototype a utilisé
deux sources : football-data.co.uk (championnats) et openfootball (coupes d'Europe), puis
API-Sports pour les absences. Il faut décider ce qui entre en production, sachant que les
conditions d'usage de chaque source encadrent la revente et l'usage commercial.

## Décision

1. **API-Sports (API-Football v3) est la seule source de production.** Ses conditions
   n'accordent pas de licence de revente : l'app n'affiche que de l'analyse dérivée, jamais
   un export ni un flux de données brutes. Aucun endpoint public ne renvoie les données
   brutes. Les cotes sont collectées (`odds_snapshots`) pour mesurer le CLV en interne et
   ne sont affichées nulle part.
2. **football-data.co.uk n'entre pas en production.** Il reste dans
   `research/prototype-football/` pour les backtests, dans l'attente d'une autorisation
   écrite de son auteur. Aucun connecteur football-data dans `packages/py/providers` ;
   l'interface `Provider` permettra d'en ajouter un. openfootball (domaine public) peut
   servir d'appoint pour l'historique des coupes d'Europe.
3. **Développement sur le plan gratuit**, passage au plan Pro plus tard. Le code connaît
   les deux plans (saisons 2022 à 2024, 3 pages, pas de paramètre `ids` en gratuit) et
   détecte le plan réel via `/status`.

## Alternatives écartées

- **Utiliser football-data.co.uk en production** : conditions d'usage commercial non
  vérifiées ; risque juridique sans bénéfice immédiat.
- **Plusieurs fournisseurs dès la phase 1** : multiplie les rapprochements de noms de clubs
  et de joueurs avant d'avoir stabilisé un premier pipeline.

## Conséquences

- Toute donnée fournisseur passe par `packages/py/providers`, qui met en cache la réponse
  brute dans `raw_payloads` et refuse d'appeler sous la réserve de quota (règle 5 de
  `CLAUDE.md`). Une réponse en erreur n'est jamais mise en cache.
- Un backtest qui voudrait utiliser des données sous licence floue reste dans `research/`.
- Le passage au plan Pro lève les limites du plan gratuit sans changer le code : seule la
  stratégie d'appel change (lots de 20 matchs avec `ids`).
- Le cache brut est en ajout seul (trigger qui refuse UPDATE). Une entrée périmée est
  remplacée par suppression puis insertion, jamais modifiée.
