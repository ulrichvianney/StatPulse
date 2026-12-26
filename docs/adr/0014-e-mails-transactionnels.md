# ADR 0014 — E-mails transactionnels : suppression du compte sans l'app, mot de passe oublié

- Statut : accepté
- Date : 2026-12-27
- Issue : #73 (phase 6, étape 0)

## Contexte

Google Play exige qu'un compte puisse être supprimé **sans installer l'app**, depuis une page
web. Jusqu'ici la page `/account-deletion` demandait d'écrire à une adresse à compléter :
traitement manuel, sans preuve que la demande vient du titulaire. Il manquait aussi un
« mot de passe oublié » pour les comptes e-mail.

Les comptes Apple/Google ne stockent pas d'adresse (`users.email` vide) : on ne pouvait pas
les retrouver à partir d'une adresse tapée sur le site.

## Décision

### Envoi

- SMTP générique (bibliothèque standard, STARTTLS) : n'importe quel fournisseur convient.
  Les offres gratuites de **Brevo** ou **Resend** suffisent au volume de la bêta.
- Expéditeur sur le domaine du produit (ex. `no-reply@…`) avec **SPF et DKIM** configurés
  chez le fournisseur et dans la zone DNS ; sans eux, les messages finissent en indésirables.
- Adresses masquées d'Apple (« Hide My Email », `@privaterelay.appleid.com`) : le domaine
  d'envoi doit être déclaré dans le compte Apple Developer (Sign in with Apple, communication
  par e-mail) ; sinon le relais d'Apple bloque les messages.
- Sans `SMTP_HOST` / `EMAIL_FROM`, rien n'est envoyé : avertissement dans les logs, avec le
  seul objet du message. Les logs ne contiennent jamais l'adresse ni le lien.
- L'envoi se fait après la réponse (tâche de fond) : le délai de réponse ne révèle pas
  l'existence d'un compte.

### Liens à usage unique

- Table `email_tokens` : compte, usage (`delete` ou `reset`), **empreinte sha256** du jeton
  (jamais le jeton), expiration (`EMAIL_LINK_MINUTES`, 60 par défaut), date d'utilisation.
  Un nouveau lien remplace le précédent du même usage ; un jeton d'un usage ne sert pas à
  l'autre ; utilisé ou expiré → 410.
- Les demandes (`POST /v1/account/deletion-request`, `POST /v1/auth/password-reset-request`)
  répondent **toujours 202** avec le même message ; limites par IP
  (`AUTH_RATE_LIMIT_PER_MINUTE`) et 3 par minute par adresse. Sans `SITE_URL`, 503 avant toute
  recherche.
- Les liens pointent vers le site (`SITE_URL/{fr|en}/…?token=`). Ces pages ne sont pas
  indexées et n'envoient pas de Referer.
- CORS de l'API : seule l'origine `SITE_URL` est admise, sans cookie.

### Suppression depuis le site

- Deux temps : ouvrir le lien affiche un bouton « Supprimer définitivement mon compte »,
  seul le clic supprime (`POST /v1/account/deletion-confirm`). Un scanner de liens dans une
  messagerie ne peut donc rien supprimer.
- Même effet que dans l'app (`delete_account`) : données personnelles effacées, trace
  anonymisée dans `account_deletions` avec l'origine `web`.
- Comptes e-mail : adresse du compte. Comptes Apple/Google : **empreinte HMAC-SHA256**
  (`EMAIL_HASH_KEY`) de l'adresse que le fournisseur a vérifiée (`email_verified`), mise à jour
  à chaque connexion (`auth_identities.email_hash`). L'adresse en clair n'est jamais stockée.
  Le lien part à l'adresse tapée, qui est celle du compte Apple/Google.
- Un compte Apple/Google créé avant cette version n'a son empreinte qu'après une nouvelle
  connexion. En attendant, la suppression reste possible dans l'app.

### Mot de passe oublié

- Comptes e-mail seulement (un compte Apple/Google n'a pas de mot de passe StatPulse).
- Lien « Mot de passe oublié ? » sur l'écran de connexion de l'app et page du site
  `/reset-password`. Le nouveau mot de passe (10 caractères au moins) est fixé sur le site ;
  **tous les jetons de rafraîchissement sont révoqués** (tous les appareils déconnectés).

## Conséquences

- Variables : `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_STARTTLS`,
  `EMAIL_FROM`, `SITE_URL` (aussi côté API), `EMAIL_HASH_KEY`, `EMAIL_LINK_MINUTES`.
- `EMAIL_HASH_KEY` ne doit plus changer une fois en production : sinon les empreintes
  existantes ne correspondent plus jusqu'à la connexion suivante de chaque compte.
- Déclarations des stores : l'empreinte de l'adresse est une donnée liée au compte
  (Google Play « Sécurité des données », Apple « Étiquettes de confidentialité »), utilisée
  seulement pour la gestion du compte, jamais partagée.
- Migration `0015` : `email_tokens`, `auth_identities.email_hash`, origine `web` admise dans
  `account_deletions`.
