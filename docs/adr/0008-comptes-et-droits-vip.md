# ADR 0008 — Comptes et droits VIP (côté serveur uniquement)

Statut : acceptée (phase 3, étape 2, issue #37)

## Contexte

La règle 4 de CLAUDE.md impose deux choses. Les droits VIP sont vérifiés côté serveur. RevenueCat
(webhooks) est la seule source de vérité sur l'abonnement. Les stores exigent aussi la
suppression de compte. Enfin, l'app est réservée aux personnes de 18 ans et plus.

## Décision

1. **Comptes** (`users`, schéma `public`, communs aux modes normal et démo). Trois façons de se
   connecter :
   - e-mail (en minuscules, unique) et mot de passe de 10 caractères minimum, haché avec argon2id
     (`argon2-cffi`) ;
   - Sign in with Apple ;
   - Google Sign-In.

   Pour Apple et Google, le jeton d'identité est vérifié avec les clés publiques du fournisseur
   (JWKS) : signature RS256, émetteur, audience (`APPLE_CLIENT_IDS`, `GOOGLE_CLIENT_IDS`) et
   expiration. L'identité est la paire (fournisseur, `sub`). Un compte Apple ou Google n'est
   jamais relié automatiquement à un compte e-mail : cela éviterait une prise de compte par
   adresse e-mail.
2. **Âge et pays** : la date de naissance est déclarative. Elle sert au contrôle « 18 ans et
   plus » et **n'est pas conservée**. Seul l'instant de la déclaration l'est
   (`adult_confirmed_at`). Le pays (ISO alpha-2) servira aux feature flags. À la première
   connexion Apple ou Google, si la date ou le pays manque, l'API répond 422
   `profile_required`.
   Pays de lancement (`LAUNCH_COUNTRIES`, #97) : quand la liste n'est pas vide, une inscription
   par e-mail ou une première connexion Apple ou Google depuis un autre pays reçoit une 422
   `country_not_available`. Les comptes déjà créés ne changent pas. La liste est publiée dans
   `/v1/config` pour que l'app ne propose que ces pays. Ce point de configuration est mis en
   cache 5 minutes par l'API et 10 minutes par l'app : après un changement, l'ancienne liste
   peut s'afficher quelques minutes, mais le serveur applique déjà la nouvelle. Les drapeaux
   par pays du back-office ne visent que « * » ou ces pays.
3. **Jetons** :
   - jeton d'accès JWT HS256 (`JWT_SECRET`, 32 caractères minimum), valable 15 minutes
     (`JWT_ACCESS_MINUTES`) ;
   - jeton de rafraîchissement opaque, stocké haché (`refresh_tokens`), valable 30 jours
     (`JWT_REFRESH_DAYS`). Il change à chaque usage (rotation). Réutiliser un jeton déjà échangé
     révoque toute sa famille, ce qui signale un vol. La déconnexion révoque aussi la famille.
4. **Droit VIP** (`entitlements`) : écrit **uniquement** par le webhook RevenueCat
   (`POST /v1/webhooks/revenuecat`, absent du client généré). Il est relu en base à chaque
   requête, jamais lu dans le jeton ni dans ce que l'app envoie. Le droit actif est
   `REVENUECAT_VIP_ENTITLEMENT` (par défaut `vip`), sans expiration ou avec une expiration
   future (heure réelle, même en démo).
5. **Webhook RevenueCat** :
   - *Authentification* : RevenueCat n'a pas de signature HMAC. Il envoie l'en-tête
     `Authorization` défini dans son tableau de bord. On le compare en temps constant à
     `REVENUECAT_WEBHOOK_SECRET`. C'est l'écart assumé avec la formule « webhooks signés » de
     CLAUDE.md.
   - *Idempotence* : chaque événement est inscrit une fois (`revenuecat_events`, clé = `id`).
     Une seconde livraison répond `duplicate`, sans effet.
   - *Ordre* : un événement plus ancien que le dernier appliqué à un droit est noté `stale`.
   - *Types* :
     - achat, renouvellement, changement de produit, prolongation : le droit est donné jusqu'à
       `expiration_at_ms` ;
     - résiliation, problème de paiement, expiration : c'est l'expiration portée par
       l'événement qui fait foi (remboursement immédiat, fin de période, période de grâce) ;
     - `TRANSFER` : les droits passent au compte de destination ;
     - les autres types sont journalisés et ignorés.
   - *Compte* : `app_user_id` est l'id StatPulse (l'app appelle `Purchases.logIn`). Les
     identifiants anonymes sont ignorés.
   - *Sandbox* : un achat sandbox ne donne jamais de droit quand `APP_ENV=production`.
6. **Règle d'accès** (`statpulse_api/gating.py`). Elle est appliquée après le cache, pour
   chaque lecteur, avec une **liste blanche** de champs. Pour un lecteur anonyme ou gratuit :
   - la liste des matchs, la forme, les absences et le track record restent visibles ;
   - sur les 2 matchs « découverte » du jour, le pronostic est complet (depuis l'ADR 0012 ;
     auparavant seul le 1N2) ;
   - partout ailleurs, `locked: true` et aucun champ de pronostic. Le numéro de ligne et le hash
     du journal restent publics : ils prouvent qu'un pronostic a été publié, sans en révéler le
     contenu.

   Aucun paramètre ni en-tête envoyé par le client n'entre dans la décision. Les réponses sont
   `Cache-Control: private`.
7. **Suppression de compte** (`DELETE /v1/me`) :
   - elle supprime le compte, ses identités, ses jetons et ses droits (cascade) ;
   - le journal des webhooks garde les identifiants d'événements (pour l'idempotence), mais leur
     contenu et l'`app_user_id` sont vidés ;
   - un jeton d'accès encore valide ne donne plus rien (401).

   L'abonnement se résilie dans l'App Store ou Google Play. La suppression côté RevenueCat
   (API REST) est à brancher avec la clé serveur RevenueCat, quand elle existera.
8. **Limites de débit** :
   - routes de connexion : `AUTH_RATE_LIMIT_PER_MINUTE` par IP, 10 par défaut ;
   - lecture : la limite par IP s'ajoute à une limite par compte (jeton valide), ce qui empêche
     de la contourner en changeant d'IP.

9. **Précisions après revue** :
   - une résiliation, un impayé ou une expiration sans date fixent l'expiration à l'heure de
     l'événement. Seul un achat non renouvelable peut être « à vie » ;
   - `TRANSFER` : les comptes d'origine perdent toujours le droit, même vers un identifiant
     anonyme (jamais deux comptes VIP pour un abonnement). Avec plusieurs sources, le compte
     cible garde l'expiration la plus tardive ;
   - un événement qui ne concerne aucun compte StatPulse (inconnu ou supprimé) est journalisé
     sans contenu (id seul) ;
   - argon2 tourne dans un thread. Le rafraîchissement a sa propre limite, plus large (NAT
     mobile), et la connexion est aussi limitée par e-mail visé, quelle que soit l'IP ;
   - sans `JWT_SECRET`, un en-tête `Bearer` sur une route publique est ignoré (lecture
     anonyme) ;
   - `Vary: Authorization` sur toutes les réponses de lecture.

## Limites connues (suite)

- **Achat fait avant la connexion** (identifiant anonyme RevenueCat), ou restauration après une
  suppression de compte : aucun webhook ne rattache l'achat au compte. L'app (phase 4) doit
  appeler `Purchases.logIn(id)` avant tout achat. Une relecture de l'abonné par l'API REST
  RevenueCat (`GET /subscribers/{id}`) à la connexion est prévue dès que la clé serveur
  RevenueCat existera.
- Deux rafraîchissements simultanés du même jeton déclenchent la détection de vol : l'app doit
  sérialiser ses rafraîchissements.
- Le `nonce` des jetons Apple/Google n'est pas encore vérifié. L'app devra l'envoyer en
  phase 4.

## Révocation Sign in with Apple (31/12/2026)

Apple exige qu'une app qui propose Sign in with Apple révoque l'autorisation de la personne quand
son compte est supprimé. L'app envoie donc, avec le jeton d'identité, le code d'autorisation
d'Apple (`authorization_code`, usage unique, 5 minutes), aussi au second envoi d'une première
connexion (date de naissance et pays). L'API l'échange contre un jeton de rafraîchissement
(`/auth/token`), gardé dans `auth_identities` avec l'identifiant de l'app qui l'a obtenu
(variante `.dev`, `.preview` ou production), et le plus récent remplace le précédent. La
suppression du compte, quelle qu'en soit l'origine (app, site, back-office), le révoque d'abord
(`/auth/revoke`). Code : `services/api/src/statpulse_api/apple.py`.

- Chaque appel s'authentifie par un JWT ES256 de 5 minutes signé avec la clé « Sign in with
  Apple » (`APPLE_TEAM_ID`, `APPLE_KEY_ID`, `APPLE_SIGNIN_PRIVATE_KEY`). Le jeton gardé ne sert à
  rien sans cette clé ; il n'est donc pas chiffré en base.
- Un échec chez Apple (code expiré, Apple injoignable, attente dépassée) ne bloque ni la
  connexion ni la suppression : il est journalisé, sans jeton ni code. Un compte sans jeton (clé
  absente, code échoué, compte antérieur) est supprimé sans révocation, avec un avertissement
  « compte sans jeton » ; la connexion Apple suivante avec un code lui en donne un.
- Une clé incomplète (une des trois variables manque) ou illisible (pas une clé EC P-256), ou un
  `APPLE_AUTH_URL` mal formé, arrête
  l'API au démarrage, avec un message qui ne cite pas la clé : mal saisie, elle ferait sinon
  échouer chaque échange.
- Limites connues : le code expire en 5 minutes, donc une première connexion dont le profil
  (date de naissance, pays) prend plus longtemps n'obtient pas de jeton (`invalid_grant`,
  journalisé) avant la connexion Apple suivante ; un échange réussi suivi d'un échec de la
  transaction perd le jeton (même effet). Les appels à Apple se font pendant la transaction de
  connexion ou de suppression : 5 secondes au plus par étape de l'appel (connexion, envoi,
  réponse). Une fuite de la base seule ne
  permet rien : le jeton n'est utilisable qu'avec la clé, qui vit hors de la base.
- `APPLE_AUTH_URL` remplace l'hôte d'Apple pour les tests et la répétition ; il est refusé sur le
  serveur hors répétition, comme les hôtes du fournisseur de données.
- Tests : `services/api/tests/test_apple.py` (Apple simulé, clé EC générée pour le test),
  `apps/mobile/src/components/social-sign-in.test.tsx`.

## Conséquences

- Sans `JWT_SECRET`, les routes de compte répondent 503. La lecture publique fonctionne.
- Les tests (`test_accounts.py`, `test_v1.py::test_free_account_never_receives_vip_fields`)
  couvrent trois points : un compte gratuit, un droit expiré ou un lecteur anonyme ne reçoivent
  jamais un champ VIP, quels que soient les paramètres ; le cache n'est pas pollué entre
  lecteurs ; les jetons Apple/Google sont vérifiés avec une clé RSA générée pour le test.
