# Build de l'app mobile

L'app (`apps/mobile`) se construit avec EAS Build, dans le cloud. Aucun Mac n'est nécessaire,
même pour iOS. En local, on ne construit que le client de développement Android, pour
l'émulateur ou un téléphone branché en USB.

## Configuration

- `app.json` : configuration statique (icône, splash, plugins).
- `app.config.ts` : ce qui dépend de l'environnement. Les identifiants iOS et Android viennent
  de `APP_BUNDLE_ID` et prennent un suffixe `.dev` ou `.preview` selon `APP_VARIANT` ; le nom et
  le schéma reçoivent le même suffixe. Le projectId EAS (jetons Expo Push) vient de
  `EAS_PROJECT_ID`, sinon de `extra.eas.projectId` dans `app.json`. Hors développement,
  `EXPO_PUBLIC_API_URL` doit être une URL `https://` : la configuration refuse sinon de se
  charger (une app de store pointant sur `localhost` serait inutilisable).
- L'identifiant de base `app.statpulseafro.mobile` est définitif (validé le 30/12/2026, domaine
  `statpulseafro.app`) : il ne change plus une fois l'app Firebase et la fiche App Store Connect
  créées. Les variantes de test sont `app.statpulseafro.mobile.dev` et
  `app.statpulseafro.mobile.preview`.
- `GOOGLE_SERVICES_JSON` : chemin du `google-services.json` de Firebase (notifications Android,
  FCM), toujours hors du dépôt. Sur EAS, c'est une variable de type fichier ; sans elle, la
  build se fait sans FCM (pas de jeton de notification sur Android).
- `eas.json` : quatre profils, chacun lié à un environnement EAS (`environment`) :
  `development` pour les deux clients de développement, sinon l'environnement du même nom.
  - `development` : client de développement, APK interne, simulateur iOS.
  - `development-device` : le même client, pour un iPhone enregistré (voir « Client de
    développement sur iPhone »).
  - `preview` : build interne, APK.
  - `production` : stores, numéro de build incrémenté à distance.

  Les serveurs EAS installent la version de pnpm fixée par profil (`pnpm`), à garder égale au
  `packageManager` du `package.json` racine : leur image en fournit une plus ancienne. Node, lui,
  est celui de l'image : vérifier dans le journal du premier build qu'il respecte `engines`
  (Node 22 ou plus).
- `apps/mobile/.env.example` : liste des variables. Les `EXPO_PUBLIC_*` sont intégrées au bundle :
  ce ne sont que des valeurs publiques (URL de l'API, clés SDK RevenueCat, identifiants clients
  OAuth). Aucun secret.

## Premiers pas EAS

```powershell
npm i -g eas-cli
eas login
cd apps/mobile
eas init                      # crée le projet et affiche son projectId
```

`eas init` écrit dans `app.json` le projectId (public, sous `expo.extra.eas.projectId`), mais
aussi `owner`, et des valeurs calculées par `app.config.ts` ou les plugins (`extra.variant`,
`extra.router`). Seul le projectId entre dans le dépôt, par une branche et une PR (fait le
30/12/2026, #126) : le dépôt est public, et sans `owner` EAS prend le compte connecté
(`eas whoami`), ou `EAS_OWNER`. Une fois la PR fusionnée, annuler la modification locale de
`app.json` (`git checkout -- apps/mobile/app.json`) avant de mettre à jour la branche.

Puis, pour chaque environnement EAS (`development`, `preview`, `production`), déclarer les
variables publiques :

```powershell
eas env:create --name APP_BUNDLE_ID --value <identifiant> --environment production --visibility plaintext
eas env:create --name EXPO_PUBLIC_API_URL --value https://<api> --environment production --visibility plaintext
# idem pour preview (API en HTTPS obligatoire) et, au besoin, development
eas build --profile development --platform android
eas build --profile production --platform all
eas submit --profile production --platform ios
```

Le profil `development` iOS produit un build pour le simulateur, qui ne s'installe pas sur un
iPhone : pour un iPhone, utiliser `development-device` (voir « Client de développement sur
iPhone »).

EAS envoie l'arbre de travail tel quel, fichiers non suivis compris : seuls les chemins exclus
par les `.gitignore` du dépôt restent sur le poste. Ni `.git/info/exclude` ni l'exclusion
globale de git (`core.excludesFile`) ne sont lus, alors que `git status` masque ces fichiers.
Le plus sûr est de construire dans une copie propre, par exemple un worktree (commandes à
lancer à la racine du dépôt) :

```powershell
git fetch origin
git worktree add --detach ..\statpulse-build origin/develop
cd ..\statpulse-build; pnpm install; cd apps/mobile
# plus tard, pour le mettre à jour : git fetch origin; git checkout --detach origin/develop; pnpm install
```

Avant le premier build, `eas build:inspect` prépare en local l'archive exacte qu'EAS
recevrait, sans rien envoyer : la parcourir, puis supprimer le dossier.

```powershell
eas build:inspect --platform ios --stage archive --profile development-device --output ..\..\..\eas-archive
```

Depuis votre copie de travail habituelle, partent aussi chez EAS : les lignes `??` de
`git status --short`, et les lignes `!!` de `git status --short --ignored` pour lesquelles
`git check-ignore -v <chemin>` cite `.git/info/exclude` ou le fichier global. Ce qui doit
rester local va hors du dépôt, ou son chemin s'ajoute à un `.gitignore`.

Avant la production, il faut :

- **Apple** : un compte développeur, l'identifiant d'app et la capacité « Sign in with Apple ».
  EAS gère les certificats.
- **Google Play** : un compte développeur, une première version envoyée à la main, puis une clé
  de compte de service pour `eas submit`, à confier à EAS (`eas credentials`) ou à garder hors
  du dépôt.
- **RevenueCat** : les produits hebdomadaire, mensuel et annuel dans l'offre courante, les clés
  SDK publiques iOS et Android, et le webhook signé vers l'API (`REVENUECAT_WEBHOOK_SECRET`
  côté serveur).
- **Google Sign-In** : des identifiants clients OAuth iOS, Android et web ; côté Android, un
  client par identifiant de paquet (empreinte SHA-1). Côté serveur, `APPLE_CLIENT_IDS` et
  `GOOGLE_CLIENT_IDS` listent les identifiants acceptés, variantes `.dev` et `.preview` comprises.

## Achats sans store (faux RevenueCat)

Tant qu'il n'y a ni compte Google Play ni compte Apple actif, les achats sont vérifiés avec un faux
RevenueCat (`python -m rehearsal_standins revenuecat`, dans `tools/rehearsal-standins`). Il joue le rôle du SDK pour l'app
et envoie à l'API les webhooks signés que RevenueCat enverrait.

- **App** : avec `EXPO_PUBLIC_PURCHASES_STANDIN_URL`, la variante `development` remplace le SDK
  RevenueCat par `src/lib/purchases-standin.ts`. `app.config.ts` refuse cette variable pour les
  variantes `preview` et `production` : une build de test ou de production ne peut pas l'embarquer.
  Même avec le faux SDK, l'app ne décide pas du VIP : elle relit les droits sur l'API.
- **Émulateur** : le parcours Maestro `.maestro/achats/` (voir `.maestro/README.md`) va de l'achat
  annulé à la restauration sur un second compte.
- **Serveur** : `services/api/tests/test_accounts.py` rejoue le cycle de vie complet.
  `infra/rehearsal/scenarios/achats-webhooks.cjs` envoie les mêmes webhooks à la pile de
  production de la répétition, avec le secret de son `.env`. Il vérifie : mauvais secret refusé,
  achat, doublon, résiliation, renouvellement, impayé, expiration, transfert et remboursement.

Ces essais ne couvrent pas ce qui se passe chez Google, chez Apple et chez RevenueCat. C'est à
vérifier à l'ouverture des comptes (`docs/exploitation/lancement.md`) :

- les champs des vrais webhooks, que le faux imite d'après la documentation de RevenueCat :
  `product_id` (ancien produit) et `new_product_id` d'un `PRODUCT_CHANGE`, échéance d'un
  `BILLING_ISSUE` (fin de la période de grâce), contenu d'un `TRANSFER`. Après un changement de
  formule, le serveur garde le produit de `product_id` (l'ancien) jusqu'au `RENEWAL` suivant :
  le VIP n'en dépend pas, seule la formule enregistrée est en retard ;
- le rachat, par un autre compte, d'une formule déjà active sur le même compte du store : le
  faux transfère l'achat puis répond « déjà acheté » (l'app relit alors le serveur). Vérifier
  que RevenueCat envoie bien ce `TRANSFER` ;
- les produits créés dans Google Play et App Store Connect, rattachés à l'offre courante de
  RevenueCat et affichés avec leur vrai prix dans l'app ;
- un achat de test : compte testeur de licence Google Play, et bac à sable Apple une fois
  l'adhésion renouvelée. Le webhook de RevenueCat doit arriver à l'API de production et donner
  le VIP ;
- en production (`APP_ENV=production`), un événement `SANDBOX` ignoré par l'API ;
- la résiliation et la restauration depuis le téléphone, avec les écrans des stores.

## Notifications Android (Firebase, build `preview`)

Les notifications passent par Expo Push, qui les remet à Firebase Cloud Messaging (FCM). Tout se
fait dans des comptes gratuits ; aucun fichier ni aucune clé ne passe par le dépôt ou par l'agent.

1. Sur <https://console.firebase.google.com> : « Ajouter un projet », nom `StatPulse`, Google
   Analytics désactivé.
2. Dans ce projet, « Ajouter une application » Android, trois fois, avec les noms de package
   `app.statpulseafro.mobile.dev` (client de développement), `app.statpulseafro.mobile.preview`
   (build de test) et `app.statpulseafro.mobile` (production). Une variante absente du fichier
   fait échouer sa build Android (« No matching client found for package name ») dès que
   `GOOGLE_SERVICES_JSON` est défini. Les empreintes SHA-1 ne sont pas nécessaires pour FCM.
3. Télécharger `google-services.json` **après** les trois ajouts (il contient alors les trois
   applications) et le placer hors du dépôt, par exemple
   `C:\Users\<vous>\.statpulse-mobile\google-services.json`.
4. Paramètres du projet → Comptes de service → « Générer une nouvelle clé privée » : un fichier
   JSON, à garder au même endroit, hors du dépôt. C'est la clé d'envoi FCM V1.
5. Donner ces deux fichiers à EAS, depuis `apps/mobile` :

   ```powershell
   eas env:create --name GOOGLE_SERVICES_JSON --type file --value "C:\Users\<vous>\.statpulse-mobile\google-services.json" --environment preview --visibility secret
   # même commande plus tard avec --environment production (et development pour un client EAS)
   eas credentials -p android   # profil preview → Google Service Account → FCM V1 → fichier de l'étape 4
   ```

6. La build `preview` (`eas build --profile preview --platform android`) donne un APK à
   installer sur le téléphone. Elle exige `EXPO_PUBLIC_API_URL` en HTTPS (variable de
   l'environnement EAS `preview`).

En local (`npx expo run:android`), `GOOGLE_SERVICES_JSON` peut pointer directement sur le
fichier ; sans elle, l'app se construit sans FCM et ne reçoit pas de jeton de notification.

## iPhone, après le renouvellement de l'adhésion Apple

L'adhésion Apple Developer n'est pas active : rien n'est créé chez Apple ni dans App Store Connect
avant son renouvellement. Tout ce qui se prépare sans compte est prêt, et les étapes ci-dessous se
reprendront dans `docs/exploitation/lancement.md` (à écrire), juste après le renouvellement. Chaque commande
`eas` se lance depuis `apps/mobile`, dans la copie propre de « Premiers pas EAS », par le
titulaire des comptes. EAS demande lui-même l'identifiant Apple, le mot de passe et le code de
validation, et crée les certificats et les profils. Aucune clé ne passe par le dépôt.

### Prêt sans compte (vérifié le 31/12/2026)

Configuration résolue en local par `npx expo config --type introspect`, pour chaque variante
(`APP_VARIANT`) :

| Variante (profil EAS) | Identifiant | Notifications (APNs) | Réseau |
|---|---|---|---|
| `development` (`development-device`) | `app.statpulseafro.mobile.dev` | `development` | HTTP accepté (Metro) |
| `preview` | `app.statpulseafro.mobile.preview` | `production` | HTTPS seulement |
| `production` | `app.statpulseafro.mobile` | `production` | HTTPS seulement |

- Colonne APNs : l'environnement déclaré ; la valeur signée se lit dans la première build
  (profil ad hoc ou App Store : `production`).
- Les trois variantes déclarent Sign in with Apple (`com.apple.developer.applesignin`) et
  `ITSAppUsesNonExemptEncryption = false` : TestFlight ne pose pas la question du chiffrement.
- Textes d'autorisation : photos (pièce jointe d'un avis), appareil photo et Face ID (exigés par
  `expo-image-picker` et `expo-secure-store`, jamais demandés), réseau local (client de
  développement). `pnpm store:prereview` les contrôle sur la variante production.
- Le manifeste de confidentialité (`PrivacyInfo.xcprivacy`) n'est pas généré sous Windows
  (`expo prebuild` refuse iOS) : React Native l'assemble au `pod install`, sur les Mac d'EAS, à
  partir des manifestes des bibliothèques. Le lire dans l'archive de la première build
  (`NSPrivacyTracking` à `false`, aucun domaine de suivi).
- `eas.json` n'a pas besoin de changer. `preview` est une distribution interne (ad hoc) sur iOS.
  `production` sert à TestFlight et à l'App Store, avec un numéro de build incrémenté à distance.
  L'identifiant App Store Connect (`ascAppId`), public, s'ajoute à `submit.production.ios` par une
  PR une fois la fiche créée (étape 5) : `eas submit` ne le demande plus ensuite.

### API utilisée par l'iPhone

- Étape 1 : l'API locale, sur le Wi-Fi (section « Client de développement sur iPhone »).
- Étapes 2 à 4 : l'API de la répétition, par le tunnel ngrok de
  `docs/exploitation/repetition.md`, section 9, ou le serveur une fois déployé.
- Étapes 5 à 7 : seulement les consoles d'Apple et de RevenueCat.
- Étapes 8 à 10 : le serveur, `https://api.[DOMAINE]`, avec `APP_ENV=beta` : les achats de
  TestFlight sont des événements RevenueCat `SANDBOX`, ignorés seulement en `production`. Les
  produits de l'App Store sont liés à l'identifiant `app.statpulseafro.mobile`, donc à la
  variante production : une build `.preview` ou `.dev` ne les voit pas, et la build `preview`
  n'a pas de clé RevenueCat iOS (« Les abonnements ne sont pas encore disponibles… »).

Côté API, `APPLE_CLIENT_IDS` (`.env`) liste les identifiants dont la connexion Apple est acceptée.
Répétition, puis relance de l'API :

```bash
infra/rehearsal/rehearsal.sh vps sed -i 's/^APPLE_CLIENT_IDS=.*/APPLE_CLIENT_IDS=app.statpulseafro.mobile,app.statpulseafro.mobile.preview,app.statpulseafro.mobile.dev/' .env
infra/rehearsal/rehearsal.sh vps server/compose.sh up -d --no-deps --wait api
```

Sur le serveur, même ligne dans `/opt/statpulse/.env` (variantes de test retirées au lancement
public), puis, depuis `/opt/statpulse`, `server/compose.sh up -d --no-deps --wait api`.

### Étapes

0. **Renouveler l'adhésion** (developer.apple.com > Compte > Adhésion). Coût : 99 USD par an,
   ou le prix local affiché par Apple. Résultat : statut « Actif ». Un compte tout juste
   renouvelé peut mettre 24 à 72 h à accepter un nouvel appareil. Retour arrière : aucun
   (non remboursé).
1. **Client de développement sur l'iPhone** : section « Client de développement sur iPhone »
   ci-dessous (enregistrement par `eas device:create`, puis
   `eas build --profile development-device --platform ios`). Le premier build crée l'identifiant
   `.dev` sur le compte Apple, avec les capacités Sign in with Apple et notifications. Résultat :
   l'app se charge depuis Metro. Retour arrière : supprimer l'app de l'iPhone.
2. **Build `preview` en distribution interne.** Il faut `EXPO_PUBLIC_API_URL` en HTTPS dans
   l'environnement EAS `preview` (déjà créé pour Android, section 9 de `repetition.md`) :

   ```powershell
   eas build --profile preview --platform ios
   ```

   EAS propose les appareils enregistrés : cocher l'iPhone. Résultat : un lien d'installation ;
   l'app « StatPulse (preview) » s'installe à côté du client de développement. Un iPhone ajouté
   plus tard exige un nouveau build. Retour arrière : supprimer l'app.
3. **Sign in with Apple.** Pas de clé ni de « Services ID » pour la connexion depuis l'app : le
   jeton d'Apple porte l'identifiant de l'app, vérifié par l'API (`APPLE_CLIENT_IDS`). Dans
   l'app : Compte > « Continuer avec Apple ». Résultat : la feuille d'Apple, puis « Encore une
   étape » (date de naissance, pays) à la première connexion, puis « Connecté : Apple » (un
   compte Apple ne garde pas l'adresse, seulement son empreinte). Retour arrière : « Supprimer
   mon compte » dans l'app, puis Réglages > [votre nom] > Connexion et sécurité > Se connecter
   avec Apple > StatPulse (preview) > Arrêter d'utiliser.

   La suppression du compte révoque aussi l'autorisation chez Apple (exigence d'Apple, ADR
   0008) une fois la clé Sign in with Apple en place sur le serveur (étape 5). Sans elle, la
   suppression se fait, et le journal de l'API indique « compte sans jeton, autorisation non
   révoquée ».
4. **Notifications (clé APNs).**

   ```powershell
   $env:EXPO_PUBLIC_API_URL="https://<api>"   # eas credentials ne charge pas les variables d'EAS
   eas credentials -p ios
   # profil preview > Push Notifications: Manage your Apple Push Notifications Key > Set up a new key
   ```

   EAS crée la clé avec la connexion Apple et la garde. Une seule clé sert à toutes les apps du
   compte, en développement comme en production. Apple en limite le nombre par compte ; à
   l'étape 8, EAS propose de réutiliser la même clé pour l'identifiant de production. L'essai
   est celui de `repetition.md`, section 9, avec l'iPhone à la place du téléphone Android :
   activer « Analyses du lendemain publiées », accepter l'autorisation, puis placer l'heure
   pilotée avant 18:00 UTC la veille d'un jour de matchs. Résultat : la notification arrive
   quelques minutes après 18:00 ; l'appuyer ouvre l'app. Retour arrière : révoquer la clé
   (developer.apple.com > Certificates, Identifiers & Profiles > Keys), puis la retirer
   d'EAS (`eas credentials -p ios`).
5. **Identifiant de production et fiche App Store Connect.** Les étapes 1 à 4 n'ont créé que
   `.dev` et `.preview`. Créer d'abord l'identifiant de production à la main :
   developer.apple.com > Certificates, Identifiers & Profiles > Identifiers > « + » > App IDs >
   App, identifiant explicite `app.statpulseafro.mobile`, capacités « Sign in with Apple » et
   « Push Notifications ».

   **Clé Sign in with Apple** (révocation à la suppression d'un compte) : Certificates,
   Identifiers & Profiles > Keys > « + », nom « StatPulse Sign in with Apple », cocher « Sign in
   with Apple » > Configure > Primary App ID `app.statpulseafro.mobile`, puis « Register » et
   « Download » : le fichier `.p8` ne se télécharge qu'une fois, à garder hors du dépôt. Dans les
   identifiants `.dev` et `.preview` (Identifiers > l'identifiant > Sign in with Apple > Edit),
   choisir « Group with an existing primary App ID » > `app.statpulseafro.mobile`, pour qu'une
   seule clé serve aux trois variantes : supprimer avant ce regroupement les comptes de test
   créés aux étapes 1 à 4 (identifiant Apple de la personne peut-être différent ensuite), et
   vérifier à la première suppression `.preview` que la révocation réussit. Une variable
   manquante ou une clé illisible arrête l'API au démarrage (message dans
   `server/compose.sh logs api`). Puis, sur le serveur :

   ```bash
   nano /opt/statpulse/.env   # APPLE_TEAM_ID (Membership details), APPLE_KEY_ID (page de la clé),
                              # APPLE_SIGNIN_PRIVATE_KEY : contenu du .p8 sur une seule ligne
   cd /opt/statpulse && server/compose.sh up -d --no-deps --wait api
   ```

   Résultat : après une suppression de compte Apple dans l'app, le journal de l'API
   (`server/compose.sh logs api`) indique « Sign in with Apple : autorisation révoquée », et
   StatPulse disparaît de Réglages > [votre nom] > Connexion et sécurité > Se connecter avec
   Apple. Retour arrière : vider les trois variables et relancer l'API (connexion sans
   révocation), révoquer la clé dans Keys.

   Puis la fiche (appstoreconnect.apple.com > Apps > « + » > Nouvelle
   app) : plateforme iOS, nom retenu (« StatPulse » peut être déjà pris), langue principale
   français, identifiant de lot `app.statpulseafro.mobile`, SKU `statpulse`. L'accord « Apps
   payantes » (Accords, taxes et banque) doit être **actif** : signature, coordonnées bancaires
   et informations fiscales, puis validation par Apple, parfois en plusieurs jours. Sans lui,
   aucun abonnement ne s'affiche, même en bac à sable. Noter l'identifiant Apple de la fiche
   (Informations sur l'app) pour `ascAppId`. Résultat : une fiche vide, rien de publié. Retour
   arrière : la fiche se retire de la vente, mais son nom et son identifiant de lot restent
   pris.
6. **Abonnements dans App Store Connect** (fiche > Abonnements) : un groupe « StatPulse VIP »,
   trois abonnements à renouvellement automatique (une semaine, un mois, un an), par exemple
   `vip_weekly`, `vip_monthly` et `vip_annual`. Les mêmes identifiants servent ensuite dans
   Google Play. Prix par pays de lancement, nom et description en français et en anglais, et une
   capture de l'écran VIP pour la revue, jusqu'à l'état « Prêt à soumettre ». Faute de build qui
   affiche les vraies formules, la capture se prend sur l'émulateur avec le faux RevenueCat
   (`.maestro/achats/`), puis se remplace par une capture de TestFlight avant la première
   soumission. Résultat : trois
   produits visibles par RevenueCat. Retour arrière : un produit jamais soumis se supprime ;
   son identifiant ne se réutilise pas.
7. **RevenueCat, côté Apple** (app.revenuecat.com, projet StatPulse) :
   - Apps > « + » > App Store : identifiant `app.statpulseafro.mobile` ; clé d'achats intégrés
     (App Store Connect > Utilisateurs et accès > Intégrations > Achats intégrés, fichier `.p8`,
     téléchargé une seule fois) : la donner directement à RevenueCat, avec son identifiant et
     celui de l'émetteur ;
   - notifications du serveur App Store : l'URL fournie par RevenueCat, à coller dans la fiche
     (Informations sur l'app > Notifications du serveur App Store, version 2, production et bac à
     sable) ;
   - produits : saisis par leur identifiant (`vip_weekly`…), ou importés si RevenueCat dispose
     d'une clé API App Store Connect (une autre clé que celle des achats intégrés, voir sa
     documentation) ; rattachés à l'accès `vip` (`REVENUECAT_VIP_ENTITLEMENT`, `vip` par défaut),
     et offre courante avec les paquets Weekly, Monthly et Annual ; l'app choisit les formules
     par type de paquet ;
   - vérifier que le webhook reçoit aussi les événements du bac à sable (pas de filtre
     d'environnement) ;
   - webhook (Integrations > Webhooks) : `https://api.[DOMAINE]/v1/webhooks/revenuecat`, en-tête
     d'autorisation égal à `REVENUECAT_WEBHOOK_SECRET` du `.env` du serveur, à recopier soi-même ;
   - clé SDK publique iOS (`appl_…`) dans l'environnement EAS `production` :

     ```powershell
     eas env:create --name EXPO_PUBLIC_REVENUECAT_IOS_KEY --value <clé publique> --environment production --visibility plaintext
     ```

   Résultat : l'offre courante liste les trois formules. Retour arrière : supprimer le webhook
   et l'app App Store dans RevenueCat ; révoquer la clé d'achats intégrés dans App Store Connect.
8. **TestFlight en test interne.** Il faut `EXPO_PUBLIC_API_URL=https://api.[DOMAINE]` dans
   l'environnement EAS `production` :

   ```powershell
   eas build --profile production --platform ios
   eas submit --profile production --platform ios --latest
   ```

   App Store Connect traite la build (de 10 à 30 minutes), puis TestFlight > Test interne : créer
   un groupe, s'y ajouter, et cocher la build. Sur l'iPhone : app TestFlight, puis
   « Installer ». Résultat : « StatPulse » installée depuis TestFlight, qui joint le serveur.
   Retour arrière : TestFlight > la build > Expirer la build.
9. **Achats en bac à sable** sur la build TestFlight : un achat TestFlight passe par le bac à
   sable d'Apple, sans débit. Il se fait avec le compte Apple de l'iPhone ; un compte testeur
   « Sandbox » (App Store Connect > Utilisateurs et accès > Sandbox) ne sert qu'aux builds hors
   TestFlight. Parcours : créer un compte dans l'app > VIP > « Continuer · Mensuel » > confirmer.
   Résultat : l'écran passe à « Votre abonnement VIP est actif. », et Compte affiche « VIP
   jusqu'au … ». Si le webhook tarde plus de 12 secondes environ, l'écran affiche d'abord
   « Achat enregistré. Vérification de l'abonnement par notre serveur… ». Le VIP vient du
   webhook reçu par l'API (table `revenuecat_events` du serveur), jamais de l'app. Puis :
   - **restauration** : « Restaurer mes achats » n'apparaît que sur un compte sans VIP. Se
     déconnecter, créer un **second compte** dans l'app, avec le même compte Apple sur l'iPhone,
     puis VIP > « Restaurer mes achats ». RevenueCat transfère l'achat (`TRANSFER`) : « Achats
     restaurés. », ou « Abonnement retrouvé. Vérification par notre serveur en cours… » si le
     webhook tarde ; le premier compte perd le VIP. C'est le parcours Maestro `.maestro/achats/`
     du faux RevenueCat ;
   - **résiliation** : Réglages > [votre nom] > Abonnements > StatPulse > Annuler l'abonnement
     (pour une build TestFlight, vérifier que l'abonnement y figure ; sinon, depuis l'app
     TestFlight). Le VIP reste jusqu'à l'échéance, puis l'expiration arrive par webhook. Les
     durées sont accélérées en bac à sable et sur TestFlight (voir la documentation d'Apple sur
     le renouvellement en test) ;
   - en `APP_ENV=production` (lancement public), ce même achat est ignoré par l'API : c'est
     voulu.

   Retour arrière : annuler l'abonnement ; aucun montant réel n'est débité.
10. **VoiceOver** sur la build TestFlight : `docs/stores/voiceover.md`, puis corrections et
    nouvelle build si un parcours est bloqué.

Les points de « Achats sans store » qui restent à vérifier chez Apple (champs réels des
webhooks, `TRANSFER`, prix affichés) se contrôlent pendant l'étape 9.

## Client de développement sur iPhone

L'app ne s'ouvre pas dans Expo Go : elle embarque des modules natifs (client de développement,
RevenueCat, connexion Apple). Sur un iPhone, on installe le client de développement, construit
par EAS sur ses Mac et signé pour les appareils enregistrés (distribution interne, profil
`development-device`). Il se construit une fois ; le code JavaScript vient ensuite de Metro, sur
le PC. On ne le reconstruit qu'après un changement natif : dépendance native, plugin,
`app.json` ou `app.config.ts`. Un iPhone ajouté plus tard demande aussi un nouveau build.

Prérequis :

- un abonnement Apple Developer Program et un compte Expo ;
- `eas-cli` et le projectId dans `app.json` (voir « Premiers pas EAS ») ;
- une copie propre et à jour de `develop` (voir le worktree plus haut), dépendances installées
  (`pnpm install`), avec à sa racine une copie de votre `.env` pour l'API :
  `Copy-Item ..\StatPulse\.env .env` depuis le worktree, `StatPulse` étant votre copie
  habituelle (ignoré par git, ce fichier ne part pas chez EAS) ;
- l'iPhone et le PC sur le même Wi-Fi.

Les commandes `eas` se lancent depuis `apps/mobile`, par le titulaire des comptes : EAS demande
lui-même l'identifiant Apple, le mot de passe et le code de validation. L'API et Metro
(étape 5) se lancent dans cette même copie, pour que le code servi corresponde au client
construit ; le premier `uv run` y crée l'environnement Python.

1. **Identifiant de l'app.** Le premier build enregistre `<APP_BUNDLE_ID>.dev` sur le compte
   Apple ou, sans `APP_BUNDLE_ID`, l'identifiant par défaut `app.statpulseafro.mobile.dev`. De
   préférence, déclarer d'abord l'identifiant de base retenu :

   ```powershell
   eas env:create --name APP_BUNDLE_ID --value <identifiant> --environment development --visibility plaintext
   ```

2. **Enregistrer l'iPhone** chez Expo :

   ```powershell
   eas device:create
   ```

   Choisir « Website ». EAS affiche un lien et un QR code : ouvrir le lien **dans Safari** sur
   l'iPhone (l'appareil photo l'ouvre dans le navigateur par défaut, or un profil de
   configuration ne s'installe que depuis Safari), puis autoriser le téléchargement. Installer
   ensuite le profil : Réglages > Profil téléchargé > Installer.

3. **Construire** :

   ```powershell
   eas build --profile development-device --platform ios
   ```

   Se connecter au compte Apple quand EAS le propose et vérifier que l'iPhone est coché : c'est
   ce build qui inscrit l'iPhone sur le compte Apple. EAS crée lui-même le certificat de
   distribution et le profil de provisionnement. La clé des notifications push peut attendre la
   bêta. Sur un compte développeur récent ou tout juste renouvelé, Apple peut mettre 24 à 72 h à
   accepter un nouvel appareil : si le build échoue ou si l'app ne s'installe pas, relancer ce
   build plus tard.

4. **Installer.** À la fin du build, ouvrir sur l'iPhone le lien affiché par EAS (ou scanner son
   QR code avec l'appareil photo), puis « Installer ». Au premier lancement, iOS 16 et suivants
   exigent le mode développeur : Réglages > Confidentialité et sécurité > Mode développeur.
   L'activer, redémarrer, puis confirmer « Activer ».

5. **Rendre l'API et Metro joignables depuis le Wi-Fi** (deux terminaux).
   - Adresse du PC : `ipconfig`, ligne « Adresse IPv4 » de la carte Wi-Fi (dans les exemples,
     `192.168.1.20`).
   - Sous Windows, le Wi-Fi doit être un réseau privé : Paramètres > Réseau et Internet >
     Wi-Fi > propriétés du réseau > Type de profil réseau. Au premier lancement de Python et de
     Node, le pare-feu demande l'accès : l'accorder aux réseaux privés seulement. S'il a été
     refusé : Panneau de configuration > Pare-feu Windows Defender > Autoriser une application,
     « Modifier les paramètres » (droits administrateur), puis cocher « Privé » pour Python et
     Node.js.
   - Terminal 1 : l'API, à la racine de la copie. Il lui faut PostgreSQL et Redis démarrés, les
     migrations appliquées, `JWT_SECRET` dans `.env` (32 caractères au moins, sinon
     l'inscription répond 503) et des matchs déjà ingérés (`statpulse ingest backfill`) : le
     mode démo rejoue ceux de la base, comme pour les tests Maestro
     (`apps/mobile/.maestro/README.md`). Si le conteneur `api` de Docker Compose tourne, mieux
     vaut l'arrêter (`docker compose --env-file .env -f infra/docker-compose.yml stop api`) : il
     répond sur `localhost:8000`, et ce ne serait pas la même API que celle de l'iPhone. Par
     défaut, uvicorn n'écoute que `127.0.0.1`, invisible de l'iPhone ; `--host` le fait écouter
     sur la seule carte Wi-Fi :

     ```powershell
     $env:STATPULSE_MODE = "demo"
     uv run statpulse demo reset --yes
     uv run statpulse demo start --date 2025-01-12
     uv run statpulse demo advance --days 3
     uv run uvicorn statpulse_api.main:app --host 192.168.1.20 --port 8000
     ```

   - Terminal 2 : Metro, dans `apps/mobile`. `REACT_NATIVE_PACKAGER_HOSTNAME` fixe l'adresse du
     QR code : sinon Expo peut annoncer l'adresse d'une carte réseau virtuelle (WSL, Hyper-V,
     émulateur). `--clear` vide le cache, où l'adresse de l'API est figée :

     ```powershell
     $env:APP_VARIANT = "development"
     $env:EXPO_PUBLIC_API_URL = "http://192.168.1.20:8000"
     $env:REACT_NATIVE_PACKAGER_HOSTNAME = "192.168.1.20"
     npx expo start --dev-client --clear
     ```

     Pour ne pas les retaper, ces variables peuvent aller dans `apps/mobile/.env.local`, ignoré
     par git. `REACT_NATIVE_PACKAGER_HOSTNAME` n'est accepté que dans un fichier `.local` : écrit
     dans `.env`, il empêche `expo start` de démarrer. Les variables du terminal l'emportent sur
     celles des fichiers.

6. **Ouvrir.** Scanner le QR code de Metro avec l'appareil photo, ou saisir
   `http://192.168.1.20:8081` dans « Enter URL manually ». Accepter l'accès au réseau local. En
   cas de refus, le rétablir dans Réglages > Confidentialité et sécurité > Réseau local.

La connexion avec Apple demande en plus l'identifiant du client de développement dans
`APPLE_CLIENT_IDS` (`.env` de l'API) : `<identifiant>.dev`, ou `app.statpulseafro.mobile.dev` sans
`APP_BUNDLE_ID`. Relancer l'API après avoir modifié `.env`. La connexion par e-mail fonctionne
sans.

Ainsi lancés, l'API et Metro sont joignables depuis tout le réseau local (Metro sert le code de
l'app et des points d'accès de débogage) : les arrêter après la séance (Ctrl+C dans chaque
terminal), et ne jamais les lancer ainsi sur un Wi-Fi public. Les autorisations du pare-feu et
le profil « Privé » restent ensuite : les retirer au besoin depuis les mêmes écrans.

## Client de développement Android sous Windows

Ces contournements ne touchent que ce poste ; ils ne sont pas commités.

- Un JDK 17 complet dans `JAVA_HOME`.
- Un chemin de SDK sans espace. CMake appelle sinon `clang++` par son nom court (`CLANG_~1.EXE`),
  et l'édition de liens perd libc++. Une jonction suffit : `mklink /J D:\asdk
  "%LOCALAPPDATA%\Android\Sdk"`, puis `ANDROID_HOME=D:\asdk`.
- Des chemins courts. Au-delà de 260 caractères, ninja échoue. Le dépôt doit donc être cloné
  près de la racine du disque, avec `virtualStoreDirMaxLength: 24` dans `pnpm-workspace.yaml`.
- Si ninja échoue encore sur un chemin trop long, CMake doit raccourcir les noms de ses fichiers
  objets. Ce cas s'est produit avec le module natif `react-native-worklets`, dans les dossiers
  `.cxx`. Expo fixe la limite à 1024 caractères, ce qui empêche CMake de raccourcir ces noms ;
  250 rétablit le comportement habituel de CMake sous Windows.
  1. Depuis la racine de la copie, supprimer les dossiers `.cxx` déjà créés. Le même dossier
     apparaît plusieurs fois à travers les liens de pnpm : des erreurs « introuvable » sont donc
     sans gravité.

     ```powershell
     Get-Item node_modules\.pnpm\*\node_modules\*\android\.cxx | Remove-Item -Recurse -Force
     ```

  2. Ajouter la ligne `expo.android.cmakeObjectPathMax=250` à
     `%USERPROFILE%\.gradle\gradle.properties` (`%GRADLE_USER_HOME%\gradle.properties` si cette
     variable est définie). Ce fichier ne vaut que pour ce compte Windows, et pour tous ses
     projets Gradle ; il survit aux `expo prebuild --clean`. On peut aussi ajouter la ligne à la
     fin de `apps/mobile/android/gradle.properties` : ce fichier est généré et ignoré par git,
     mais il faut alors la remettre après chaque `prebuild --clean`.
- Le NDK 27.1, imposé par React Native 0.88.
- `npx expo run:android` réécrit des `scripts` de `apps/mobile/package.json`
  (`expo start --android` devient `expo run:android`, de même pour iOS). Ne pas commiter ce
  changement. Vérifier avec `git diff` que seuls les `scripts` ont changé, puis annuler :
  `git checkout -- apps/mobile/package.json`.

## Client de développement sur un téléphone Android

Comme sur l'iPhone, l'app ne s'ouvre pas dans Expo Go : elle embarque des modules natifs. Le
téléphone reçoit le client de développement, puis le code JavaScript vient de Metro, sur le PC.

1. **Installer le client de développement** (un APK, le fichier d'installation d'une app
   Android), de l'une de ces deux façons :
   - **par EAS** : mêmes prérequis que pour l'iPhone, à savoir un compte Expo, le projectId dans
     `app.json`, et une copie propre et à jour de `develop` (le worktree de « Premiers pas EAS »).
     EAS envoie aussi les fichiers non suivis par git : ne pas lancer le build depuis la copie
     habituelle. Depuis `apps/mobile`, le titulaire du compte Expo lance
     `eas build --profile development --platform android`. Au premier build, EAS propose de
     créer la clé de signature Android (keystore) : accepter, EAS la garde. Ouvrir ensuite sur
     le téléphone le lien ou le QR code affiché à la fin du build, puis installer l'APK ;
     Android demande d'autoriser l'installation d'applications depuis le navigateur ;
   - **en local** :
     1. Activer les Options pour les développeurs (Paramètres > À propos du téléphone, toucher
        7 fois « Numéro de build »), puis le débogage USB.
     2. Brancher le téléphone en USB et accepter sur le téléphone l'autorisation de ce PC.
     3. Depuis `apps/mobile`, lancer `npx expo run:android --device --no-bundler`, avec les
        contournements de la section précédente. Sans `--no-bundler`, la commande lance son
        propre Metro, sans `EXPO_PUBLIC_API_URL`. Le Metro de l'étape suivante prendrait alors le
        port 8082, et le client tomberait sur le premier, qui vise `localhost`.
2. **Rendre l'API et Metro joignables depuis le Wi-Fi** : l'étape 5 de l'iPhone s'applique telle
   quelle (adresse du PC, profil « Privé », pare-feu, `--host`, `EXPO_PUBLIC_API_URL`,
   `REACT_NATIVE_PACKAGER_HOSTNAME`, `--clear`).
3. **Ouvrir** : dans le client, « New development server », saisir `http://192.168.1.20:8081`,
   puis « Connect ». On peut aussi utiliser le bouton « Scan QR Code » du client, plus fiable que
   l'appareil photo.

Le client de développement accepte une API en `http://`. Un build `preview` ou `production` exige
HTTPS (`app.config.ts`) : il ne se teste qu'avec l'API du serveur.

Comme pour l'iPhone, l'API et Metro sont alors joignables depuis tout le réseau local : les
arrêter après la séance (Ctrl+C), et ne jamais les lancer ainsi sur un Wi-Fi public.

## « Impossible de joindre le serveur » sur un appareil

L'app a été chargée par Metro, mais elle ne joint pas l'API.

1. **Tester l'API depuis le navigateur du téléphone** : `http://192.168.1.20:8000/health` doit
   afficher un petit JSON.
   - **La page ne charge pas** (« Délai dépassé », « Connexion refusée », « Site inaccessible ») :
     le téléphone ne joint pas l'API. Le pare-feu de Windows ne répond pas aux connexions vers un
     port où rien n'écoute : une API arrêtée donne donc le plus souvent « Délai dépassé », comme
     un pare-feu qui bloque. Les causes, de la plus fréquente à la plus rare :
     - l'API est arrêtée, ou lancée sans `--host 192.168.1.20` : elle n'écoute alors que sur
       `127.0.0.1`, le défaut d'uvicorn ;
     - le pare-feu bloque : Python n'est pas autorisé en « Privé », ou le Wi-Fi a le profil
       « Public » ;
     - un VPN est actif sur le PC ou sur le téléphone ;
     - le réseau isole les appareils entre eux (Wi-Fi invité, option « isolation des
       clients »). Sur votre propre box, on peut désactiver l'option. Sur un réseau que vous ne
       contrôlez pas (bureau, café, Wi-Fi invité ou partagé), ne désactivez rien et ne passez pas
       le réseau en « Privé » : utilisez le partage de connexion du téléphone, ou testez sur
       l'émulateur. Le partage de connexion crée un nouveau réseau, classé « Public » par Windows
       et avec une autre adresse pour le PC : refaire `ipconfig`, passer ce réseau en « Privé »,
       puis mettre à jour les adresses (point 3).
   - **Le JSON s'affiche** : c'est l'adresse figée dans l'app qui est fausse (point suivant).
2. **Vérifier l'adresse de l'API dans l'app** : `EXPO_PUBLIC_API_URL` est figée dans le code au
   moment où Metro le construit. La lire dans le terminal, avant de lancer Metro
   (`$env:EXPO_PUBLIC_API_URL`), et dans `apps/mobile/.env.local` et `apps/mobile/.env` ; la
   variable du terminal l'emporte.
   - Sans cette variable, l'app vise `http://localhost:8000`, c'est-à-dire le téléphone lui-même.
   - `10.0.2.2` est l'adresse du PC vue depuis l'émulateur Android ; elle ne vaut rien sur un
     téléphone. Elle peut rester dans `.env.local` après des tests sur l'émulateur.
   - Après tout changement, relancer Metro avec `--clear`.
   - Un autre Metro lancé sur le PC peut servir une autre configuration. Il n'en faut qu'un sur
     le port 8081.
3. **L'adresse du PC a changé** (box redémarrée, partage de connexion) : relancer `ipconfig` et
   mettre à jour `--host`, `EXPO_PUBLIC_API_URL` et `REACT_NATIVE_PACKAGER_HOSTNAME`.
