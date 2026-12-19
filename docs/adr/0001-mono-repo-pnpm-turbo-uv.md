# ADR 0001 — Mono-repo pnpm + Turborepo + uv

- **Statut** : accepté
- **Date** : 2026-12-19

## Contexte

StatPulse réunit une app mobile (Expo), un site web (Next.js), une API (FastAPI), un
worker (Celery) et des paquets partagés dans deux langages : TypeScript et Python. Le
client TypeScript de l'API est généré depuis son schéma OpenAPI, et le moteur de
prédiction comme les connecteurs de données sont consommés par l'API et le worker.
Une modification de l'API doit pouvoir changer le client et l'app dans le même commit,
vérifié par une seule CI.

L'équipe est petite : le coût de coordination entre dépôts serait supérieur au
bénéfice d'une séparation.

## Décision

Un seul dépôt, avec deux workspaces côte à côte :

- **TypeScript** : workspace **pnpm** (`apps/*`, `packages/ts/*`) orchestré par
  **Turborepo** (`lint`, `typecheck`, `test`, `build`, `dev`, avec cache des tâches).
- **Python 3.12** : workspace **uv** (`services/*`, `packages/py/*`), un seul
  `uv.lock`, outils (ruff, mypy, pytest) configurés à la racine.

Le pont entre les deux est `services/api/openapi.json`, exporté par un script, puis
transformé en client typé par `openapi-typescript` (`pnpm gen:api`). La CI échoue si
la régénération produit un écart.

## Alternatives écartées

- **Nx** : puissant mais plus lourd (configuration, plugins, courbe d'apprentissage)
  pour un besoin couvert par Turborepo ; son apport principal (graphe de projets
  multi-langages) ne remplace pas pour autant uv côté Python.
- **Poetry** : pas de véritable workspace multi-paquets avec un lock unique ;
  résolution et installation plus lentes qu'avec uv.
- **Dépôts séparés** (mobile, web, API, paquets) : synchronisation du contrat d'API
  par publication de paquets, versions à coordonner, CI dupliquée, revues éclatées.

## Conséquences

- Un commit peut modifier l'API, le client généré et les écrans qui l'utilisent ;
  la CI les vérifie ensemble.
- Deux gestionnaires de paquets et deux fichiers de lock (`pnpm-lock.yaml`,
  `uv.lock`) à maintenir, installés tous deux en CI.
- Le client TypeScript généré est commité : il ne doit jamais être modifié à la main.
- Les images Docker de l'API et du worker doivent copier tout le workspace uv pour
  résoudre le lock ; le contexte de build est donc la racine du dépôt.
- `research/` reste hors des workspaces et hors des vérifications (ruff, mypy,
  pytest) : il ne doit jamais être importé par la production.
- TypeScript est épinglé en 6.0.x tant que `typescript-eslint` ne supporte pas la
  version 7.
