# ADR 0013 — Back-office d'exploitation (`/admin`)

- Statut : accepté
- Date : 2026-12-26
- Issue : #66 (phase 5, étape 3)

## Contexte

L'exploitation (santé des services, qualité des données, journal, drapeaux, comptes) se
faisait jusqu'ici par la CLI `statpulse`. La phase 5 demande un back-office web, séparé des
comptes utilisateurs, avec 2FA obligatoire, sessions courtes, CSRF, limitation des tentatives,
liste d'IP optionnelle et un journal d'audit en ajout seul. Il ne doit jamais être indexé et ne
doit jamais toucher la base directement.

## Décision

### Comptes et rôles

- Table `admin_users`, distincte de `users` : un compte de l'app ne donne aucun droit au
  back-office, et inversement.
- Les comptes se créent **uniquement par la CLI** (`statpulse admin create`), y compris le
  premier. Il n'y a pas d'écran de création de compte : un back-office compromis ne peut pas
  fabriquer de nouvel accès. Désactivation, changement de rôle, déverrouillage, réinitialisation
  du TOTP et du mot de passe passent aussi par la CLI ; chaque commande écrit une ligne d'audit
  (`admin_email = "cli"`) et révoque les sessions concernées.
- Trois rôles cumulatifs :

| Action | viewer | operator | admin |
| --- | --- | --- | --- |
| Lire santé, données, journal, modèles, drapeaux, utilisateurs, audit | oui | oui | oui |
| Adopter ou lier une entité non rapprochée | non | oui | oui |
| Annuler ou remplacer une ligne du journal (motif obligatoire) | non | oui | oui |
| Modifier un drapeau | non | non | oui |
| Supprimer un compte utilisateur (sur demande, motif obligatoire) | non | non | oui |

### Authentification

- Mot de passe (argon2, 12 caractères au moins) **et** code TOTP (RFC 6238, SHA-1, 30 s,
  6 chiffres, ±1 pas) à chaque connexion ; pas de connexion sans 2FA. Un code déjà utilisé est
  refusé (`totp_last_step`), y compris sous concurrence (ligne du compte verrouillée pendant la
  connexion), et le code tapé dans la CLI à l'enrôlement est déjà consommé.
- Le secret TOTP est chiffré en base (AES-GCM, clé dérivée de `ADMIN_SECRET_KEY`). Sans cette
  clé, `/v1/admin/*` répond 503 et la CLI refuse de créer un compte.
- Session : jeton aléatoire dont seul le hash est stocké (`admin_sessions`), cookie `sp_admin`
  HttpOnly, SameSite=Strict, Secure (sauf `ADMIN_COOKIE_SECURE=false` en local) ; expiration
  après 30 minutes d'inactivité et 8 heures au plus.
- CSRF : jeton par session, renvoyé par `/me`, exigé dans l'en-tête `X-CSRF-Token` pour toute
  écriture (comparaison à temps constant).
- Tentatives : limite par minute par IP et par couple (e-mail, IP), réponse 401 générique ; si
  le compteur (Redis) est indisponible, la connexion est refusée (503) plutôt que non limitée.
  Verrouillage du compte pendant 15 minutes après 5 échecs **du second facteur** (mot de passe
  correct, code faux) : un mauvais mot de passe ne compte pas, sinon quiconque connaît l'e-mail
  d'un administrateur pourrait le bloquer indéfiniment. Deviner le mot de passe seul ne sert à
  rien sans le TOTP ; la limite par IP freine ces essais.
- Connexions réussies et échouées sont auditées ; pour un compte inconnu, l'e-mail saisi n'est
  jamais enregistré (empreinte tronquée seulement).
- `ADMIN_IP_ALLOWLIST` (adresses ou réseaux) : hors liste, 403 avant toute autre vérification
  (même la présence de la clé n'est pas révélée).
- Adresse du visiteur : le relais du site prend le dernier élément de `X-Forwarded-For` (celui
  que pose Caddy, qui ignore l'en-tête envoyé par le client) et le transmet signé
  (`X-Admin-Client-IP` + HMAC-SHA256 avec `ADMIN_RELAY_SECRET`, secret partagé par le site et
  l'API). L'en-tête du client n'est jamais recopié ; une adresse non signée ou mal signée est
  ignorée et l'API retombe sur l'adresse de la connexion. Conditions : le site n'est joignable
  que par Caddy (jamais de port Next exposé), et `ADMIN_RELAY_SECRET` est défini des deux côtés,
  sinon l'API voit l'adresse du serveur du site pour tous (liste d'IP et limites par IP
  inopérantes).
- Les durées de sécurité (session, verrou, TOTP) utilisent l'heure réelle, jamais l'horloge
  simulée du mode démo.

### Audit

`audit_log` est en ajout seul (trigger `refuse_modification`, comme `prediction_ledger`) : qui
(id, e-mail, rôle), quand, quoi (action, cible), avant/après en JSON, motif, IP. Il est visible
dans l'écran « Audit ».

### Écrans et API

- Le back-office est une partie de `apps/web` sous `/admin`, avec sa propre mise en page racine
  (pas de site public autour). Il n'appelle que `/v1/admin/*` via un relais
  `/admin/api/[...path]` du serveur Next, qui ne transmet que ce préfixe ; le cookie reste sur
  l'origine du site.
- Jamais indexé : `X-Robots-Tag: noindex` (API et pages), `robots.txt` (`Disallow: /admin`),
  métadonnées `robots: noindex`, `Cache-Control: no-store`, `X-Frame-Options: DENY`.
- Santé : base, cache, quota API-Sports lu par `QuotaGuard` (aucun appel réseau), dernière
  exécution de chaque tâche, échecs sur 24 h. Les « tâches en pause » sont celles dont le
  dernier `job_runs` est en pause (quota, etc.) : il n'existe pas de mécanisme de pause manuel,
  l'écran est en lecture seule.
- Journal : recherche par seq ou match, annulation et remplacement par les gardes existantes
  (`append_cancel`, `service.publish(supersede_seq, reason)`), jours scellés et statut de
  publication.
- Drapeaux : par pays et par plateforme. `value_bets_enabled` reste `false` ; l'activer exige de
  retaper le nom du drapeau en confirmation en plus du motif, et la ligne est auditée.
- Utilisateurs : recherche, statut, VIP en lecture seule (RevenueCat reste la source de vérité),
  suppression d'un compte sur demande (identifiant retapé + motif). Aucun accès aux mots de
  passe, aucune usurpation d'identité.
- Demandes de suppression : il n'existe pas de table de demandes. L'utilisateur supprime son
  compte depuis l'app (`DELETE /v1/me`) ; une demande reçue par un autre canal est exécutée par
  un admin. Les deux cas laissent une trace `account_deletions` (empreinte de l'identifiant,
  source `self` ou `admin`), en ajout seul ; l'audit d'une suppression par un admin porte la même
  empreinte, jamais l'identifiant en clair. L'empreinte n'est reliable qu'avec l'identifiant
  d'origine, qui n'existe plus en base après la suppression.

## Conséquences

- Créer ou retirer un accès exige un accès shell au serveur : c'est voulu.
- Perdre `ADMIN_SECRET_KEY` rend les secrets TOTP illisibles : il faut alors `admin reset-totp`
  pour chaque compte.
- Un outil de pause manuelle des tâches ou une table de demandes RGPD pourront être ajoutés plus
  tard sans changer ce modèle.
