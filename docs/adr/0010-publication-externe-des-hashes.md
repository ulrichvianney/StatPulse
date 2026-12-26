# ADR 0010 — Publication externe des hashes quotidiens

Statut : acceptée (phase 3, étape 4)

## Contexte

Le journal `prediction_ledger` est en ajout seul et chaîné (ADR 0004). Chaque jour écoulé est
scellé dans `ledger_daily_hashes` (dernier `seq` et dernier hash du jour). Mais ce sceau vit dans
notre propre base : un tiers doit nous croire sur parole. Pour que le track record soit
vérifiable, le hash de chaque jour doit être déposé, à sa date, chez un tiers horodaté que nous
ne pouvons pas réécrire discrètement.

## Décision

1. **Support : un dépôt GitHub public dédié**, par exemple `statpulse-ledger`.
   - Chaque jour scellé de la chaîne de **production** devient un fichier
     `days/AAAA/AAAA-MM-JJ.json`, créé par un commit horodaté par GitHub.
   - Le contenu est déterministe (clés triées, aucune heure de publication) : `day`,
     `last_seq`, `last_hash`, `entries_that_day`, `genesis_hash` et une phrase de vérification.
   - Pour vérifier, on recalcule la chaîne (sha256) jusqu'à `last_seq` : on doit retrouver
     `last_hash`. L'historique Git (et ses copies) montre en plus que le fichier existait à
     cette date.
2. **Jamais réécrit** (`statpulse_providers.github_ledger`) :
   - avant d'écrire, le connecteur lit le fichier ;
   - s'il existe avec le même contenu, rien n'est fait (`already_present`) : une relance est
     donc sans effet ;
   - s'il existe avec un autre contenu, c'est un **conflit** : la tâche échoue (`failed`) sans
     rien écrire, et il faut l'examiner, car notre base ou le dépôt a divergé ;
   - un 422 (course entre deux écritures) est relu une fois ;
   - la commande manuelle et la tâche partagent le même verrou, et l'enregistrement en base
     ignore un jour déjà enregistré ;
   - le texte de vérification fait partie du contenu publié : il est figé (`VERIFY_TEXT`), le
     modifier ferait diverger les fichiers déjà publiés.
3. **Trace en base** : table `ledger_publications` (migration 0011), une ligne par jour publié,
   avec le chemin, l'URL, le commit et l'heure de publication. Elle est en ajout seul (trigger,
   comme le journal), sert d'idempotence et alimente `/v1/ledger/days/{day}` (champ `published`,
   en mode normal seulement). Ce champ dit où et quand le hash a été déposé ; il ne relit pas
   GitHub : la vérification se fait en comparant le fichier public à `last_hash`. Un jour scellé
   pas encore publié n'est mis en cache qu'une minute.
4. **Planification** : tâche `statpulse.publish_hashes` à 00:20 UTC, après le scellement de
   00:05. Elle publie au plus 10 jours en attente par exécution, du plus ancien au plus récent,
   ce qui permet de rattraper un retard progressivement. Elle s'exécute sous verrou et laisse
   une ligne `job_runs`.
   - Si le dépôt ou le jeton n'est pas configuré, la tâche répond `disabled` sans erreur ni ligne `job_runs`.
   - Une erreur réseau ou GitHub met la tâche en pause (`paused`) : elle reprend le lendemain.
5. **Commande manuelle** : `uv run statpulse ledger publish [--dry-run]`. Avec `--dry-run`, elle
   liste les jours en attente sans rien écrire.
6. **La démo n'est jamais publiée** : sa chaîne (ADR 0006) n'a pas de valeur de preuve.
7. **Secrets** :
   - le jeton (`LEDGER_PUBLISH_TOKEN`, jeton à grain fin limité au seul dépôt de publication,
     droit *Contents: write*) n'existe que côté serveur ;
   - il n'apparaît dans aucun message d'erreur ni dans aucun log ;
   - ce n'est pas un appel à un fournisseur de données : la règle 5 (quota, cache brut) ne
     s'applique pas, mais le connecteur vit dans `packages/py/providers` comme tout appel
     externe.

## Alternatives écartées

- **Horodatage RFC 3161 ou OpenTimestamps** : la preuve est plus forte, mais plus difficile à
  lire pour un utilisateur. C'est possible plus tard, en complément, sur le même fichier.
- **Publication sur notre propre site** : elle ne prouve rien, puisque nous contrôlons le site.
- **Un seul fichier ajouté chaque jour** : chaque publication réécrirait le fichier, ce qui
  compliquerait la règle « jamais réécrit ».

## Conséquences

- Il faut créer le dépôt public et un jeton dédié avant d'activer la tâche (variables
  ci-dessous). En leur absence, rien n'est publié et rien n'échoue.
- Un conflit est une alerte grave : elle signale une base restaurée, un sceau recalculé ou un
  dépôt modifié à la main.

Variables : `LEDGER_PUBLISH_REPO` (`propriétaire/dépôt`), `LEDGER_PUBLISH_BRANCH` (vide :
`main`), `LEDGER_PUBLISH_TOKEN`.

## Vérification par le public (phase 5)

- `GET /v1/ledger/days/{jour}/entries` sert les lignes d'un jour scellé telles qu'elles sont
  hachées (de la ligne qui suit le jour scellé précédent au `last_seq` du jour), paginées par
  `after_seq`. Un jour non scellé, ou une page hors du jour, donne 404.
- Le script `apps/web/public/downloads/verify_ledger.py` (bibliothèque standard, téléchargeable
  sur la page « Vérifier le journal ») recalcule chaque hash et le chaînage entre jours. Il
  connaît les deux genesis (production et démo) au lieu de les lire dans la réponse. Il compare
  chaque jour publié au fichier du dépôt public, en suivant le lien `published.url`.
- Ce que cela prouve : sans le dépôt public, la cohérence du journal servi ; avec lui, qu'un
  jour publié n'a pas été modifié depuis sa publication. La page le dit en ces termes.
