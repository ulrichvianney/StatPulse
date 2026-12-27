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
- `eas.json` : quatre profils, chacun lié à l'environnement EAS de même nom (`environment`).
  - `development` : client de développement, APK interne, simulateur iOS.
  - `development-device` : le même client, pour un iPhone enregistré (voir « Client de
    développement sur iPhone »).
  - `preview` : build interne, APK.
  - `production` : stores, numéro de build incrémenté à distance.

  Les serveurs EAS installent la version de pnpm fixée par profil (`pnpm`), à garder égale au
  `packageManager` du `package.json` racine : leur image en fournit une plus ancienne.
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

`eas init` ne peut pas modifier une configuration dynamique : recopier le projectId (public)
dans `app.json`, sous `expo.extra.eas.projectId`, et commiter. Ensuite, pour chaque
environnement EAS (`development`, `preview`, `production`), déclarer les variables publiques :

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
par les `.gitignore` restent sur le poste (`.git/info/exclude` n'est pas lu). Avant un build,
`git status --short` ne doit lister aucun fichier local à garder pour soi.

Avant la production, il faut :

- **Apple** : un compte développeur, l'identifiant d'app et la capacité « Sign in with Apple ».
  EAS gère les certificats.
- **Google Play** : un compte développeur, une première version envoyée à la main, puis une clé
  de compte de service pour `eas submit`.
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
- une copie à jour de `develop`, dépendances installées (`pnpm install`) ;
- l'iPhone et le PC sur le même Wi-Fi.

Les commandes `eas` se lancent depuis `apps/mobile`, par le titulaire des comptes : EAS demande
lui-même l'identifiant Apple, le mot de passe et le code de validation.

1. **Identifiant de l'app.** Le premier build enregistre `<APP_BUNDLE_ID>.dev` sur le compte
   Apple, et à défaut l'identifiant provisoire `app.statpulse.mobile.dev`. De préférence,
   déclarer d'abord l'identifiant de base retenu :

   ```powershell
   eas env:create --name APP_BUNDLE_ID --value <identifiant> --environment development --visibility plaintext
   ```

2. **Enregistrer l'iPhone** :

   ```powershell
   eas device:create
   ```

   Choisir « Website », ouvrir le lien (ou le QR code) dans Safari sur l'iPhone et autoriser le
   téléchargement. Installer ensuite le profil : Réglages > Profil téléchargé > Installer. Sur un
   abonnement Apple récent, un nouvel appareil peut mettre 24 à 72 h à être accepté.

3. **Construire** :

   ```powershell
   eas build --profile development-device --platform ios
   ```

   Se connecter au compte Apple quand EAS le propose et vérifier que l'iPhone est coché. EAS
   crée lui-même le certificat de distribution et le profil de provisionnement. La clé des
   notifications push peut attendre la bêta.

4. **Installer.** À la fin du build, ouvrir le lien affiché sur l'iPhone (ou scanner le QR code
   avec l'appareil photo), puis « Installer ». Au premier lancement, iOS 16 et suivants exigent
   le mode développeur : Réglages > Confidentialité et sécurité > Mode développeur. L'activer,
   redémarrer, puis confirmer « Activer ».

5. **Rendre l'API et Metro joignables depuis le Wi-Fi.**
   - Adresse du PC : `ipconfig`, ligne « Adresse IPv4 » de la carte Wi-Fi (dans les exemples,
     `192.168.1.20`).
   - Pour Windows, le Wi-Fi doit être un réseau privé : Paramètres > Réseau et Internet >
     Wi-Fi > propriétés du réseau > Type de profil réseau. Au premier lancement de Python et de
     Node, le pare-feu demande l'accès : l'accorder aux réseaux privés seulement. S'il a été
     refusé, cocher « Privé » pour Python et Node.js dans Panneau de configuration > Pare-feu
     Windows Defender > Autoriser une application.
   - L'API, depuis la racine du dépôt. Par défaut, uvicorn n'écoute que `127.0.0.1` :

     ```powershell
     uv run uvicorn statpulse_api.main:app --reload --host 0.0.0.0 --port 8000
     ```

   - Metro, dans `apps/mobile`. `REACT_NATIVE_PACKAGER_HOSTNAME` fixe l'adresse du QR code :
     sinon Metro peut prendre une carte virtuelle (WSL, Hyper-V, émulateur). `--clear` vide le
     cache, où l'adresse de l'API est figée :

     ```powershell
     $env:APP_VARIANT = "development"
     $env:EXPO_PUBLIC_API_URL = "http://192.168.1.20:8000"
     $env:REACT_NATIVE_PACKAGER_HOSTNAME = "192.168.1.20"
     npx expo start --dev-client --clear
     ```

6. **Ouvrir.** Scanner le QR code de Metro avec l'appareil photo, ou saisir
   `http://192.168.1.20:8081` dans « Enter URL manually ». Accepter l'accès au réseau local. En
   cas de refus, le rétablir dans Réglages > Confidentialité et sécurité > Réseau local.

La connexion avec Apple demande en plus `<identifiant>.dev` dans `APPLE_CLIENT_IDS` (`.env` de
l'API). La connexion par e-mail fonctionne sans.

Lancée avec `--host 0.0.0.0`, l'API est joignable depuis tout le réseau local : l'arrêter après
la séance, et ne jamais la lancer ainsi sur un Wi-Fi public.

## Client de développement Android sous Windows

Ces contournements ne touchent que ce poste ; ils ne sont pas commités.

- Un JDK 17 complet dans `JAVA_HOME`.
- Un chemin de SDK sans espace. CMake appelle sinon `clang++` par son nom court (`CLANG_~1.EXE`),
  et l'édition de liens perd libc++. Une jonction suffit : `mklink /J D:\asdk
  "%LOCALAPPDATA%\Android\Sdk"`, puis `ANDROID_HOME=D:\asdk`.
- Des chemins courts. Au-delà de 260 caractères, ninja échoue. Le dépôt doit donc être cloné
  près de la racine du disque, avec `virtualStoreDirMaxLength: 24` dans `pnpm-workspace.yaml`.
- Le NDK 27.1, imposé par React Native 0.88.
