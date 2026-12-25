# ADR 0004 — Journal immuable des pronostics et version du moteur

- **Statut** : accepté
- **Date** : 2026-12-26

## Contexte

Le track record public (règle 3 de `CLAUDE.md`) n'a de valeur que si personne, pas même
nous, ne peut modifier un pronostic après coup. Il faut aussi pouvoir dire, pour chaque
pronostic, avec quel code, quelle configuration et quelles variables il a été produit.

## Décision

1. **Tables en ajout seul** : `predictions`, `prediction_ledger`, `ledger_daily_hashes` et
   `feature_snapshots`. Un trigger PostgreSQL (`refuse_modification`) refuse UPDATE, DELETE
   et TRUNCATE. Un test le vérifie pour chaque table.
2. **Chaîne de hashes** : chaque ligne de `prediction_ledger` a un numéro `seq` contigu, le
   `prev_hash` de la ligne précédente (64 zéros pour la première) et
   `hash = sha256(JSON canonique de la ligne + prev_hash)`. La ligne hachée contient `seq`,
   `entry_type`, `prediction_id`, `references_seq`, `reason`, `payload` et `created_at`
   (UTC, microsecondes). `prev_hash` est unique : la chaîne ne peut pas bifurquer. Les
   écritures sont sérialisées par un verrou consultatif PostgreSQL.
3. **Contenu du journal** : la ligne `publish` porte les empreintes du pronostic
   (`output_hash`), des variables figées (`feature_hash`), de la configuration
   (`config_hash`) et du code du moteur (`code_hash`), plus les probabilités publiées.
4. **Corrections** : jamais de mise à jour. `cancel` (annulation) et `supersede`
   (remplacement par un nouveau pronostic) référencent la ligne corrigée par `references_seq`
   et exigent un motif.
5. **Hashes quotidiens** : `ledger_daily_hashes` garde le hash de la dernière ligne de chaque
   jour UTC écoulé (`statpulse ledger seal`, et à chaque publication). Publier ce hash
   chaque jour hors de notre infrastructure (réseau social, dépôt public) permet à un tiers
   de vérifier que l'historique n'a pas été réécrit.
6. **Vérification** : `statpulse ledger verify` recalcule toute la chaîne, contrôle les
   références, les pronostics référencés (contenu et empreinte) et les hashes quotidiens,
   et signale la première rupture (code de sortie 1).
7. **Registre des modèles** (`model_versions`) : configuration complète, empreinte de la
   configuration, **empreinte du code** (`engine_code_hash`, modules qui déterminent un
   pronostic, fins de ligne normalisées), période d'entraînement et métriques de backtest.
   Un changement de configuration ou de code crée une nouvelle ligne ; l'ancienne reste.

## Limites assumées

- Un administrateur de la base peut désactiver un trigger. La protection réelle est la chaîne
  de hashes plus l'ancrage externe des hashes quotidiens ; les triggers empêchent surtout les
  accidents et les erreurs applicatives.
- Un pronostic est calculé avec ce qui était connu à `as_of`. Les absences portent un
  `fetched_at` qui est réécrit à chaque ré-ingestion : rejouer un `as_of` ancien peut donc
  perdre des absences rafraîchies depuis. Le contenu exact utilisé est conservé dans le
  pronostic et dans `feature_snapshots` au moment de la publication.

## Conséquences

- Publier deux fois le même calcul est sans effet ; publier un résultat différent pour le
  même match, modèle et `as_of` est refusé (utiliser `supersede` avec motif).
- Toute évolution du calcul d'un pronostic change `code_hash` et donc crée une version de
  modèle distincte dans le registre.
