# ADR 0006 — Mode démonstration : horloge simulée et chaîne de journal séparée

- **Statut** : accepté
- **Date** : 2026-12-26

## Contexte

Le plan gratuit d'API-Sports ne donne que les saisons 2022 à 2024 : la saison en cours est
inaccessible jusqu'à la bêta (plan Pro). L'application doit pourtant fonctionner de bout en bout
(pronostics J-1, recalcul avant le match, règlement, track record) sur des données passées, sans
jamais mélanger ces pronostics rejoués avec le track record réel.

## Décision

1. **Horloge unique** (`statpulse_core.clock`) : `now()` remplace `datetime.now()` dans le moteur,
   le journal, l'API et le worker. Mode normal : heure réelle. Mode démo : heure simulée,
   `sim_anchor + (temps réel écoulé) × speed`, état partagé en base (`demo_clock`, une ligne).
   L'ingestion, le quota et le cache des fournisseurs gardent l'heure réelle (`real_now()`) : ce
   sont des faits du monde réel (`first_seen_at` d'une absence, quota du jour).
2. **Chaîne séparée** : un schéma PostgreSQL `demo` contient une copie des tables de chaîne
   (`model_versions`, `feature_snapshots`, `predictions`, `prediction_ledger`,
   `ledger_daily_hashes`, `prediction_settlements`) avec leurs contraintes et leurs triggers
   d'ajout seul. Une session démo a `search_path = demo, public` : elle lit le référentiel
   (matchs, équipes, absences) dans `public` et écrit la chaîne dans `demo`. Le code du moteur
   est le même dans les deux modes.
3. **Garde-fous en base** : chaque session porte `statpulse.mode` (`normal` / `demo`) ; un trigger
   `ledger_mode_guard` refuse toute insertion d'une session dans les tables de l'autre chaîne.
   La colonne `mode` (`normal` / `demo`, contrainte par schéma) marque chaque pronostic, ligne de
   journal et règlement. La chaîne démo part d'un autre genesis
   (`sha256("statpulse:demo:genesis")`) et a son propre verrou : elle ne peut pas passer pour la
   chaîne de production.
4. **Exécution des tâches** : `statpulse_engine.schedule.run_window(début, fin)` exécute chaque
   échéance à son heure simulée : scellement à 00:05, règlement à coup d'envoi + 3 h, recalcul à
   H-45, pronostics J-1 à 18 h. `statpulse demo advance --days N` avance l'horloge et rejoue la
   fenêtre ; le worker (`statpulse.demo_tick`) fait de même quand `speed > 0`. Un match sans
   pronostic J-1 (par exemple le jour du départ) est publié au recalcul H-45 (« tardif »).
5. **Absences en démo** : les absences backfillées (`availability = 'estimated'`, coup d'envoi
   - 2 h, ADR 0005) sont admises dans la chaîne démo, interdites en production. En démo, un
   match aujourd'hui terminé (`FT`, `AET`, `PEN`) était « programmé » à l'heure simulée.
6. **Remise à zéro** : `statpulse demo reset --yes` vide les tables du schéma démo (triggers
   suspendus le temps du `TRUNCATE`) et l'horloge. La commande vérifie qu'elle tourne sur une
   session démo et sur un schéma démo ; elle ne touche jamais `public`. `reset` et `demo start`
   prennent le même verrou que les avances (jamais au milieu d'un `tick`). `demo start` refuse
   de repartir avant ce qui a déjà tourné (dernière ligne, `processed_until`, lendemain du
   dernier jour scellé) : sinon des lignes seraient datées après des coups d'envoi.
7. **Règlement et track record** (`statpulse_engine.settlement`) : règlement une fois par ligne
   vivante (score à 90 min, log loss, Brier, favori gagnant), en ajout seul. Le track record
   exclut les rejeux (`--replay`, ou ligne écrite après le coup d'envoi) et signale moins de 200
   pronostics réglés. Une annulation écrite après le règlement n'efface pas le match du track
   record : ce qui a été publié avant le coup d'envoi reste compté (honnêteté du track record).
8. **Ingestion** : les commandes d'ingestion (`ingest`, `seed`, `unmatched`, `provider status`,
   `data-report`) et les tâches d'ingestion du worker travaillent toujours en mode normal et à
   l'heure réelle, quel que soit `STATPULSE_MODE`. Les tâches qui publient (`predict`,
   `predict_upcoming`) chargent l'horloge du mode configuré. `STATPULSE_DEMO_START` sans fuseau
   est lu en UTC.

## Conséquences

- En mode normal, aucune ligne démo n'est lisible : les tables démo ne sont pas dans le
  `search_path` et la base refuse les écritures croisées (tests `test_demo.py`).
- Toute nouvelle table de chaîne doit être créée dans les deux schémas (migration).
- Les séquences d'identifiants du schéma démo sont propres à ce schéma.
- Le mode est exposé dans chaque réponse de l'API (`meta.mode`) pour afficher un bandeau « Démo ».
