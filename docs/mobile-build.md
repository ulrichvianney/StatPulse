# Build de l'app mobile

L'app (`apps/mobile`) se construit avec EAS Build, dans le cloud. Aucun Mac n'est nécessaire,
même pour iOS. En local, on ne construit que le client de développement Android, pour
l'émulateur.

## Configuration

- `app.json` : configuration statique (icône, splash, plugins).
- `app.config.ts` : ce qui dépend de l'environnement. Les identifiants iOS et Android viennent
  de `APP_BUNDLE_ID` et prennent un suffixe `.dev` ou `.preview` selon `APP_VARIANT` ; le nom et
  le schéma reçoivent le même suffixe. Le projectId EAS (jetons Expo Push) vient de
  `EAS_PROJECT_ID`, sinon de `extra.eas.projectId` dans `app.json`. Hors développement,
  `EXPO_PUBLIC_API_URL` doit être une URL `https://` : la configuration refuse sinon de se
  charger (une app de store pointant sur `localhost` serait inutilisable).
- L'identifiant par défaut `app.statpulse.mobile` est provisoire. Il devient définitif à la
  première publication sur un store : choisir avant un domaine inversé que vous détenez.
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
aussi `owner`, à garder (`app.config.ts` le lit), et `extra.variant`, à retirer (cette valeur
est calculée par `app.config.ts`). `app.json` entre ensuite dans le dépôt par une branche et une
PR. Puis, pour chaque environnement EAS (`development`, `preview`, `production`), déclarer les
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
   Apple ou, sans `APP_BUNDLE_ID`, l'identifiant provisoire `app.statpulse.mobile.dev`. De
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
`APPLE_CLIENT_IDS` (`.env` de l'API) : `<identifiant>.dev`, ou `app.statpulse.mobile.dev` sans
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
  `.cxx`.
  1. Supprimer les dossiers `.cxx` déjà créés : `node_modules/.pnpm/*/node_modules/*/android/.cxx`.
  2. Ajouter `expo.android.cmakeObjectPathMax=250` à la fin de
     `apps/mobile/android/gradle.properties`. Ce fichier est généré et ignoré par git ; le
     réajouter après chaque `expo prebuild --clean`.
- Le NDK 27.1, imposé par React Native 0.88.
- `npx expo run:android` réécrit des `scripts` de `apps/mobile/package.json`. Ne pas commiter ce
  changement : `git checkout -- apps/mobile/package.json`.

## Client de développement sur un téléphone Android

Comme sur l'iPhone, l'app ne s'ouvre pas dans Expo Go : elle embarque des modules natifs. Le
téléphone reçoit le client de développement, puis le code JavaScript vient de Metro, sur le PC.

1. **Installer le client de développement**, de l'une de ces deux façons :
   - **par EAS** : depuis `apps/mobile`, le titulaire du compte Expo lance
     `eas build --profile development --platform android`. Il ouvre ensuite sur le téléphone le
     lien ou le QR code affiché à la fin du build et installe l'APK ; Android demande alors
     d'autoriser l'installation d'applications depuis le navigateur ;
   - **en local** : brancher le téléphone en USB, avec le débogage USB activé (Options pour les
     développeurs), puis lancer `npx expo run:android --device` avec les contournements de la
     section précédente.
2. **Rendre l'API et Metro joignables depuis le Wi-Fi** : l'étape 5 de l'iPhone s'applique telle
   quelle (adresse du PC, profil « Privé », pare-feu, `--host`,
   `REACT_NATIVE_PACKAGER_HOSTNAME`, `--clear`).
3. **Ouvrir** : dans le client, « New development server », saisir `http://192.168.1.20:8081`,
   puis « Connect » ; ou scanner le QR code de Metro avec l'appareil photo.

Le client de développement accepte une API en `http://`. Un build `preview` ou `production` exige
HTTPS (`app.config.ts`) : il ne se teste qu'avec l'API du serveur.

## « Impossible de joindre le serveur » sur un appareil

L'app a été chargée par Metro, mais elle ne joint pas l'API.

1. **Tester l'API depuis le navigateur du téléphone** : `http://192.168.1.20:8000/health` doit
   afficher un petit JSON.
   - **Rien ne s'affiche** : le téléphone ne joint pas le PC. Les causes possibles :
     - l'API est arrêtée ;
     - l'API n'écoute que sur `127.0.0.1` : c'est le cas par défaut d'uvicorn, d'où `--host` ;
     - le pare-feu bloque : Python n'est pas autorisé en « Privé », ou le Wi-Fi a le profil
       « Public » ;
     - la box isole les appareils entre eux : Wi-Fi invité, option « isolation des clients ».
       Désactiver l'option, ou passer par le partage de connexion du téléphone.
   - **Le JSON s'affiche** : c'est l'adresse figée dans l'app qui est fausse (point suivant).
2. **Vérifier l'adresse de l'API dans l'app** : `EXPO_PUBLIC_API_URL` est figée dans le code au
   moment où Metro le construit.
   - Sans cette variable, l'app vise `http://localhost:8000`, c'est-à-dire le téléphone lui-même.
   - `10.0.2.2` ne vaut que dans l'émulateur Android.
   - Après tout changement, relancer Metro avec `--clear`.
   - Un autre Metro lancé sur le PC peut servir une autre configuration. Il n'en faut qu'un sur
     le port 8081.
3. **L'adresse du PC a changé** (box redémarrée) : relancer `ipconfig` et mettre à jour
   `--host`, `EXPO_PUBLIC_API_URL` et `REACT_NATIVE_PACKAGER_HOSTNAME`.
