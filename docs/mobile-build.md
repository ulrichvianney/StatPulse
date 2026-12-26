# Build de l'app mobile

L'app (`apps/mobile`) se construit avec EAS Build, dans le cloud. Aucun Mac n'est nécessaire,
même pour iOS. En local, on ne construit que le client de développement Android, pour
l'émulateur.

## Configuration

- `app.json` : configuration statique (icône, splash, plugins).
- `app.config.ts` : ce qui dépend de l'environnement. Les identifiants iOS et Android viennent
  de `APP_BUNDLE_ID` et prennent un suffixe `.dev` ou `.preview` selon `APP_VARIANT` ; le nom et
  le schéma reçoivent le même suffixe. Avec `EAS_PROJECT_ID`, l'app reçoit aussi le projectId
  (jetons Expo Push) et l'URL des mises à jour.
- `eas.json` : trois profils.
  - `development` : client de développement, APK interne, simulateur iOS.
  - `preview` : build interne, APK.
  - `production` : stores, numéro de build incrémenté à distance.
- `apps/mobile/.env.example` : liste des variables. Les `EXPO_PUBLIC_*` sont intégrées au bundle :
  ce ne sont que des valeurs publiques (URL de l'API, clés SDK RevenueCat, identifiants clients
  OAuth). Aucun secret.

## Premiers pas EAS

```powershell
npm i -g eas-cli
eas login
cd apps/mobile
eas init                      # crée le projet, donne EAS_PROJECT_ID
eas env:create --name APP_BUNDLE_ID --value app.statpulse.mobile --environment production
eas build --profile development --platform android
eas build --profile production --platform all
eas submit --profile production --platform ios
```

Avant la production, il faut :

- **Apple** : un compte développeur, l'identifiant d'app et la capacité « Sign in with Apple ».
  EAS gère les certificats.
- **Google Play** : un compte développeur, une première version envoyée à la main, puis une clé
  de compte de service pour `eas submit`.
- **RevenueCat** : les produits hebdomadaire, mensuel et annuel dans l'offre courante, les clés
  SDK publiques iOS et Android, et le webhook signé vers l'API (`REVENUECAT_WEBHOOK_SECRET`
  côté serveur).
- **Google Sign-In** : des identifiants clients OAuth iOS, Android et web.

## Client de développement Android sous Windows

Ces contournements ne touchent que ce poste ; ils ne sont pas commités.

- Un JDK 17 complet dans `JAVA_HOME`.
- Un chemin de SDK sans espace. CMake appelle sinon `clang++` par son nom court (`CLANG_~1.EXE`),
  et l'édition de liens perd libc++. Une jonction suffit : `mklink /J D:\asdk
  "%LOCALAPPDATA%\Android\Sdk"`, puis `ANDROID_HOME=D:\asdk`.
- Des chemins courts. Au-delà de 260 caractères, ninja échoue. Le dépôt doit donc être cloné
  près de la racine du disque, avec `virtualStoreDirMaxLength: 24` dans `pnpm-workspace.yaml`.
- Le NDK 27.1, imposé par React Native 0.88.
