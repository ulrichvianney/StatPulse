# Questionnaires des stores — réponses préparées (brouillon à valider)

Réponses aux questionnaires de Google Play Console et d'App Store Connect, établies d'après ce
que l'app et le serveur collectent **vraiment** (inventaire ci-dessous, vérifié dans le code au
27/12/2026). `pnpm store:prereview` le compare aux modèles du serveur et aux dépendances de l'app. À reprendre si une fonction ajoute une donnée : un formulaire faux peut valoir un
retrait de l'app.

Les libellés des consoles changent souvent : ceux cités ici sont ceux des pages d'aide lues le
27/12/2026 ; vérifiez-les à l'écran au moment de remplir.

## 1. Inventaire des données

L'app reste utilisable **sans compte** : rien n'est alors envoyé, sauf les requêtes de lecture
(matchs, track record) qui ne contiennent aucune donnée personnelle.

| Donnée | Quand | Où | Durée |
| --- | --- | --- | --- |
| Adresse e-mail | compte créé avec e-mail et mot de passe | `users.email` | jusqu'à la suppression du compte |
| Empreinte de l'adresse transmise par Apple ou Google (HMAC avec une clé du serveur ; l'adresse en clair n'est jamais conservée) | connexion avec Apple ou Google | `auth_identities.email_hash` (sert à retrouver le compte pour la suppression sur le site) | idem |
| Nom et lien de la photo du profil Google (contenus dans le jeton d'identité) | connexion avec Google | **non conservés** : le serveur ne lit que l'identifiant et l'adresse vérifiée | durée de la requête |
| Identifiants de compte : UUID StatPulse, identifiant Apple ou Google (`subject`) | compte créé | `users`, `auth_identities` | idem |
| Jeton de rafraîchissement d'Apple et identifiant de l'app qui l'a obtenu | connexion avec Apple | `auth_identities` (sert seulement à révoquer l'autorisation Apple à la suppression du compte, ADR 0008) | idem ; révoqué chez Apple à la suppression |
| Pays de résidence (déclaré), langue | compte créé | `users` | idem |
| Date de naissance | inscription | **non conservée** : sert au seul contrôle 18+ | durée de la requête |
| Sessions : empreinte du jeton de renouvellement (jamais le jeton en clair), famille, échéance (30 jours), révocation | connexion | `refresh_tokens` | jusqu'à la suppression du compte (les sessions échues ou révoquées restent en base, inutilisables) |
| Liens envoyés par e-mail (mot de passe oublié, suppression sur le site) : empreinte du lien, usage, échéance, date d'utilisation | demande d'un lien | `email_tokens` | un seul par compte et par usage, remplacé à la demande suivante ; effacé avec le compte |
| Jeton de notification Expo, plateforme, langue, fuseau horaire | notifications activées | `devices` | jusqu'à la désactivation ou la suppression du compte |
| Matchs suivis, préférences de notification, plafond quotidien, pause | réglages du compte | `followed_fixtures`, `notification_preferences`, `responsible_gaming` | idem |
| Notifications envoyées (type, match, statut) | envoi | `notifications` | idem |
| Abonnement : droit VIP, échéance, produit ; événements RevenueCat (identifiant d'utilisateur = UUID StatPulse, produit, prix, devise, pays du store, transactions) | achat, renouvellement, résiliation | `entitlements`, `revenuecat_events` | idem |
| Avis : message, version de l'app, système (iOS ou Android) | Compte → Donner un avis | `feedback` | 12 mois après réception (`FEEDBACK_RETENTION_MONTHS`, ADR 0017), ou jusqu'à la suppression du compte si elle vient avant |
| Capture d'écran jointe à un avis | seulement si l'utilisateur la joint **et** coche l'accord | `feedback.screenshot`, réencodée en JPEG sans métadonnées (ni position, ni appareil) | supprimée avec l'avis |
| Trace de suppression : empreinte de l'identifiant, date, origine | suppression du compte | `account_deletions` | conservée (aucune donnée personnelle) |
| Adresse IP | chaque requête | limite de débit (Redis, fenêtres d'une minute) ; journaux du conteneur API (rotation, 50 Mo au plus) | éphémère |
| Empreinte SHA-256 de l'adresse saisie | connexion, mot de passe oublié, suppression sur le site (limites de tentatives et d'envois d'e-mails) | Redis | 1 heure au plus |

SDK tiers présents dans l'app :

- **RevenueCat** (`react-native-purchases`) : historique d'achats, identifiant d'utilisateur
  (UUID StatPulse, aucun attribut d'abonné, aucune adresse e-mail), pays déduit de l'adresse IP
  selon sa documentation. Il agit comme prestataire pour le compte de StatPulse.
- **Expo Push** (`expo-notifications`) : le jeton passe par le service d'Expo puis par APNs ou
  FCM pour acheminer les notifications (prestataires).
- **Connexion avec Apple** : seule l'adresse e-mail est demandée (pas le nom).
- **Connexion avec Google** : portées `openid`, `email` et `profile` (valeurs par défaut
  de `expo-auth-session`). Le jeton contient donc aussi le nom et la photo du profil, que le
  serveur ne lit ni ne conserve. Retirer `profile` (changement à part, à décider) simplifierait
  les déclarations ci-dessous.
- Aucun SDK de statistiques, de publicité ni de rapport de plantage. Aucun identifiant
  publicitaire (IDFA, AAID). Aucune géolocalisation par GPS.

Transport : HTTPS partout (Caddy). Suppression : dans l'app (Compte → Supprimer mon compte) et
sur le site (`https://[DOMAINE]/fr/account-deletion`, confirmation par e-mail). Les données sont
effacées tout de suite (cascade en base) ; les sauvegardes chiffrées qui les contiennent encore
sont supprimées au bout de 30 jours (`BACKUP_RETENTION_DAYS`).

Limite à connaître : la fiche du client chez RevenueCat (UUID StatPulse et historique d'achats)
n'est pas supprimée. La suppression du compte efface les événements RevenueCat reçus en base,
pas la fiche gardée par RevenueCat. Sur demande, supprimez-la à la main dans le tableau de bord
RevenueCat, en attendant une suppression automatique par son API (à décider). Apple et Google
gardent de leur côté l'historique des achats faits chez eux.

## 2. Classification d'âge

Consigne de la phase 6 : contenu en rapport avec les jeux d'argent, **à déclarer**, public **18+**.
L'app ne propose aucune mise, mais elle publie des probabilités de résultats de matchs et des
messages de prévention du jeu : les stores rattachent ce type de contenu aux jeux d'argent.

### App Store Connect (App Information → Age Rating)

| Rubrique | Réponse | Pourquoi |
| --- | --- | --- |
| Parental Controls | Non | |
| Age Assurance | Non | la date de naissance est une simple déclaration (contrôle 18+), pas une vérification |
| Unrestricted Web Access | Non | les liens (fichiers publiés du journal, pages légales) s'ouvrent sur une adresse précise |
| User-Generated Content | Non | les avis ne sont visibles que par l'équipe |
| Social Media, Messaging and Chat, Shared Location | Non | |
| Advertising | Non | aucune publicité |
| Thèmes matures, médical, sexualité, violence | Aucun | |
| **Gambling** | **Oui** (recommandé) | voir ci-dessous |
| Simulated Gambling | Aucun | pas de jeu simulé |
| Contests | Aucun | pas de concours ni de classement entre utilisateurs |
| Loot Boxes | Non | |

Résultat attendu : **18+**. Apple définit « Gambling » comme le fait de miser de l'argent réel,
ce que l'app ne fait pas. Mais l'App Review a déjà exigé « Oui » pour une app de prédictions de
football sans argent ni lots (guideline 2.3.6, fil des forums développeurs n° 836211, juin 2026 :
« tips, tools, predictions or other information related to real money gambling »). Répondre
« Oui » déclare le contenu et donne directement 18+.

Variante si vous préférez coller à la définition d'Apple : « Gambling : Non », puis
**Override to Higher Age Rating → 18+** (option prévue par Apple ; les descriptions de contenu
restent celles du questionnaire). Risque : un refus au titre de 2.3.6, puis la correction.

Dans les deux cas, les guidelines 5.3.3 et 5.3.4 (jeux d'argent réels : licences, géorestriction,
app gratuite) ne s'appliquent pas : aucune mise, aucun lien vers un opérateur, aucune cote
affichée. Le dire dans les notes pour l'App Review (§ 5).

### Google Play Console (Policy → App content)

1. **Content rating** (questionnaire IARC) : catégorie « Reference, news or educational » (app,
   pas un jeu). Jeu d'argent réel : **Non** ; jeu d'argent simulé : **Non** ; si une question
   porte sur des références aux jeux d'argent ou des informations liées aux paris : **Oui**
   (probabilités de résultats, messages de prévention). Le questionnaire n'est visible que dans la
   console : relisez chaque question, une fausse déclaration peut valoir un retrait.
2. **Target audience and content** : cocher seulement **18 and over**, puis activer
   **Restrict minor access** (Google bloque alors la recherche, le téléchargement et l'achat pour
   les utilisateurs identifiés comme mineurs).
3. **Ads** : l'app ne contient pas de publicité.
4. La politique « Real-Money Gambling, Games, and Contests » ne s'applique pas : pas de mise, pas
   de publicité pour des jeux d'argent, pas de lien vers un opérateur. Son exigence n° 8 (pas de
   suivi des cotes ou des scores) vise les apps qui portent des publicités de jeux d'argent.

## 3. Google Play — sécurité des données (Data safety)

Questions générales :

| Question | Réponse |
| --- | --- |
| L'app collecte-t-elle ou partage-t-elle des données des types requis ? | Oui |
| Toutes les données sont-elles chiffrées en transit ? | Oui (HTTPS) |
| Les utilisateurs peuvent-ils demander la suppression de leurs données ? | Oui : dans l'app et sur le site |
| URL de suppression du compte | `https://[DOMAINE]/fr/account-deletion` |
| Données partagées avec des tiers | **Aucune** : RevenueCat, Expo, APNs/FCM et le fournisseur d'e-mail traitent les données pour le compte de StatPulse (prestataires, exemptés par Google) |

Types de données (« collectée », jamais « partagée ») :

| Catégorie → type | Facultative ? | Éphémère ? | Finalités |
| --- | --- | --- | --- |
| Personal info → Email address | Oui (compte facultatif) | Non (conservée pour les comptes e-mail ; empreinte seulement pour Apple et Google) | App functionality, Account management |
| Personal info → Name (nom et photo du profil Google, dans le jeton) | Oui (connexion Google facultative) | **Oui** (ni lu ni conservé) | Account management |
| Personal info → User IDs | Oui | Non | App functionality, Account management |
| Personal info → Other info (pays déclaré ; date de naissance non conservée) | Oui | Non (le pays est conservé) | App functionality |
| Financial info → Purchase history | Oui (abonnement) | Non | App functionality, Analytics (tableau de bord RevenueCat) |
| Location → Approximate location (pays déduit de l'IP par RevenueCat) | Oui | Non | App functionality, Analytics |
| Photos and videos → Photos (capture jointe à un avis) | Oui | Non | App functionality |
| App activity → Other user-generated content (message d'avis) | Oui | Non | App functionality |
| App activity → Other actions (matchs suivis, préférences, plafond et pause) | Oui | Non | App functionality |
| Device or other IDs (jeton de notification) | Oui | Non | App functionality |

Non déclarés : App info and performance (aucun rapport de plantage), Web browsing, Contacts,
Calendar, Messages, Health, Audio, Files, localisation précise.

## 4. App Store — confidentialité de l'app (App Privacy)

Suivi (« tracking ») : **Non** pour toutes les données. Aucun SDK publicitaire, aucune donnée
vendue ni recoupée avec des données tierces : pas de demande ATT.

| Catégorie → type | Lié à l'identité | Finalités |
| --- | --- | --- |
| Contact Info → Email Address | Oui | App Functionality |
| Identifiers → User ID | Oui | App Functionality |
| Identifiers → Device ID (jeton de notification) | Oui | App Functionality |
| Purchases → Purchase History | Oui (l'UUID est relié au compte sur le serveur) | App Functionality, Analytics |
| Location → Coarse Location (pays déduit de l'IP par RevenueCat, pays déclaré) | Oui | App Functionality, Analytics |
| User Content → Customer Support (message d'avis, version, système) | Oui | App Functionality |
| User Content → Photos or Videos (capture jointe à un avis) | Oui | App Functionality |
| Usage Data → Product Interaction (matchs suivis, préférences, plafond et pause) | Oui | App Functionality |

Non déclarés : Diagnostics (aucun rapport de plantage), Browsing et Search History, Contacts,
Health, Financial Info (le paiement est saisi chez Apple, jamais accessible à l'app), Sensitive
Info. La date de naissance n'est pas « collectée » au sens d'Apple : elle sert à la requête
d'inscription et n'est pas conservée. De même pour le nom du profil Google contenu dans le jeton
de connexion : ni lu ni conservé. Pour les comptes Apple et Google, l'adresse e-mail n'est gardée
que sous forme d'empreinte, toujours liée au compte : la déclarer reste juste.

Note : les avis pourraient devenir facultatifs à déclarer si le formulaire affichait l'adresse du
compte (critère d'Apple : nom du compte visible dans le formulaire, envoi choisi à chaque fois).
Plus simple et plus sûr : les déclarer.

Liens : Privacy Policy `https://[DOMAINE]/fr/legal/privacy` (obligatoire) ; Privacy Choices
`https://[DOMAINE]/fr/account-deletion` (facultatif).

## 5. Autres rubriques

- **App access / Sign-in information** : créer un compte de test pour les équipes de revue (un
  compte gratuit et, en bac à sable, un compte VIP), le donner dans la console, jamais dans le
  dépôt.
- **Notes pour l'App Review** (proposition) : « StatPulse is a statistical analysis app for
  football matches. It does not allow wagering, shows no odds, contains no links to betting
  operators and no ads. The VIP subscription unlocks the analysis of every match. The app is
  rated 18+. Creating an account requires a declared date of birth showing the user is 18 or
  older; without an account, the app only shows the public match analyses. »
- **Manifeste de confidentialité (Apple)** : Expo et les SDK fournissent leurs fichiers
  `PrivacyInfo.xcprivacy`. Avant la soumission, générer le rapport de confidentialité de
  l'archive (Xcode : Organizer → archive → Generate Privacy Report) et vérifier qu'il concorde
  avec les réponses du § 4.
- **Chiffrement à l'export** : HTTPS standard uniquement, `ITSAppUsesNonExemptEncryption = false`
  (déjà dans `app.config.ts`).
- **Connexion avec Apple** : présente (guideline 4.8, l'app propose aussi Google).
- **Suppression du compte dans l'app** : présente (guideline 5.1.1(v)) ; sur le web pour Google.
- **Abonnements** : la fiche Apple donne les liens des conditions d'utilisation et de la
  confidentialité (guideline 3.1.2) ; les pages légales du site sont encore marquées
  « [À COMPLÉTER] » et doivent l'être avant la soumission. À créer aussi dans les consoles :
  groupe d'abonnements Apple, nom affiché et description de chaque formule (FR et EN), capture
  de l'écran d'abonnement pour la revue ; formules de base Google. Prix fixés dans les stores, pays par
  pays (XOF ou XAF pour la bêta en Afrique francophone).
- **URL d'assistance (Apple, obligatoire)** : `apple/<langue>/support_url.txt` pointe vers
  `https://[DOMAINE]/fr/support`. La page contient le contact (`SUPPORT_EMAIL`), « Donner un
  avis », la gestion de l'abonnement et la suppression du compte. L'adresse de contact est à
  renseigner avant la soumission. `privacy_url.txt` donne la politique de confidentialité.
- **Identifiant publicitaire (Google, App content → Advertising ID)** : Non. Vérifier dans le
  manifeste fusionné du build que la permission `com.google.android.gms.permission.AD_ID`
  n'est ajoutée par aucune dépendance ; sinon la bloquer avec
  `"android": { "blockedPermissions": [...] }` dans `app.json` (le dossier `android/` est
  régénéré à chaque build : une retouche du manifeste ne tiendrait pas).
- **Fonctions financières, santé, app gouvernementale, app d'actualités (Google, App content)** :
  aucune ; l'app n'est pas une app d'actualités.
- **Photos et vidéos (Google, politique des autorisations)** : la capture jointe à un avis
  passe par le sélecteur de photos du système, sans autorisation d'accès à la galerie.
  `expo-image-picker` ne déclare pas `READ_MEDIA_IMAGES`. `RECORD_AUDIO` est retirée par
  l'option `microphonePermission: false` du plugin. `CAMERA`, `READ_EXTERNAL_STORAGE` et
  `WRITE_EXTERNAL_STORAGE` (déclarées par `expo-image-picker` et `expo-file-system`) le sont par
  `android.blockedPermissions` dans `app.json` : `CAMERA` doit y rester, car l'option
  `cameraPermission` porte maintenant un texte iOS (§ 6) et ne la bloque donc plus.
  Vérifier le manifeste fusionné du premier build : aucune de ces quatre autorisations ne doit y
  figurer, sinon Google exige une déclaration. La pré-revue de la première APK preview a relevé
  d'autres ajouts, bloqués aussi dans `app.json` : `SYSTEM_ALERT_WINDOW` (modèle Expo ; bloquée
  aussi en développement, où seul le Perf Monitor de React Native s'en sert), `BIND_GET_INSTALL_REFERRER_SERVICE` (bibliothèque Install Referrer
  d'`expo-application`, dont l'app ne lit que la version) et les permissions de pastilles des
  lanceurs (`READ_APP_BADGE`, Samsung, Huawei, Oppo, HTC, Sony…, ajoutées par
  `expo-notifications` ; l'app n'affiche pas de compteur sur son icône). `VIBRATE` et
  `ACCESS_WIFI_STATE` (netinfo) restent, sans demande à l'utilisateur.
- **Droits sur le contenu (Apple, Content Rights)** : l'app affiche du contenu de tiers (données
  de matchs fournies par API-Sports, noms de clubs et de compétitions) : répondre Oui, avec les
  droits nécessaires. Vérifier que les conditions du plan API-Sports souscrit autorisent
  l'affichage dans une app commerciale. Les logos des clubs (#85) demandent une vérification juridique avant le
  lancement public.
- **Statut de professionnel (Apple et Google, Digital Services Act)** : pour une diffusion dans
  l'Union européenne, Apple comme Google Play demandent si le compte est un professionnel (« trader ») ; avec des
  abonnements payants, c'est le cas, et l'adresse, le téléphone et l'e-mail sont alors affichés
  sur la fiche. Sans effet pour TestFlight et pour les pays hors de l'UE.

## 6. Textes d'autorisation iOS (Info.plist)

Apple refuse un build (ITMS-90683) dont le binaire référence une API protégée sans le texte
d'autorisation correspondant, même si l'app ne l'appelle jamais. L'inventaire ci-dessous part
des modules natifs liés sur iOS (`npx expo-modules-autolinking resolve --platform apple` et
`react-native-config`). Il recense leurs appels aux API protégées : caméra, micro, photos,
localisation, contacts, calendrier, Bluetooth, suivi publicitaire, Face ID, mouvement, réseau
local. Il a été fait le 29/12/2026 sur Expo SDK 58.

| Module | API protégée référencée | Clé | Décision |
| --- | --- | --- | --- |
| `expo-image-picker` | `PHPhotoLibrary` | `NSPhotoLibraryUsageDescription` | texte StatPulse (choix d'une capture pour un avis) |
| `expo-image-picker` | `AVCaptureDevice.requestAccess(for: .video)`, `sourceType = .camera` | `NSCameraUsageDescription` | exigée : texte qui dit que l'app n'utilise pas l'appareil photo |
| `expo-image-picker` | aucune API audio, seulement la lecture de la clé | `NSMicrophoneUsageDescription` | non déclarée (`microphonePermission: false`) |
| `expo-image-picker` | `PHAccessLevel.addOnly` (enregistrement dans les photos) | `NSPhotoLibraryAddUsageDescription` | non déclarée : exigée seulement à l'exécution, si l'app appelait `requestMediaLibraryPermissionsAsync(true)`, ce qu'elle ne fait pas |
| `expo-secure-store` | `LAContext`, `.biometryCurrentSet` | `NSFaceIDUsageDescription` | exigée : texte qui dit que l'app n'utilise pas Face ID (aucun appel avec `requireAuthentication`) |
| `expo-file-system` | `PHPhotoLibrary.authorizationStatus` | `NSPhotoLibraryUsageDescription` | déjà couverte |
| `react-native-reanimated` | `CMMotionManager` (capteurs) | aucune | l'accéléromètre et le gyroscope n'exigent pas `NSMotionUsageDescription` |
| `react-native-purchases` (RevenueCat 5.114.0) | `ATTrackingManager`, `ASIdentifierManager`, AdServices | aucune | suivi publicitaire en lecture seule, par des noms masqués (ROT13) résolus à l'exécution (`NSClassFromString`) ; ni AppTrackingTransparency ni AdSupport importés, jamais de demande d'autorisation ; le jeton AdServices n'est lu que si l'app appelle `enableAdServicesAttributionTokenCollection`, ce qu'elle ne fait pas |
| `@react-native-community/netinfo` | `NEHotspotNetwork` | aucune | ne sert qu'avec `shouldFetchWiFiSSID`, que l'app n'active pas (droit et localisation, pas de clé) |
| `expo-dev-launcher` (débogage seulement) | réseau local, Bonjour `_expo._tcp` | `NSLocalNetworkUsageDescription` | la phase de build du plugin retire la clé et le service des builds Release (profils `preview` et `production`) |

Les autres modules liés n'en référencent aucune, dont `expo-notifications`,
`expo-apple-authentication` (droit Sign in with Apple seulement), `expo-localization`,
`expo-device`, `expo-application`, `expo-modules-core` (qui ne nomme `AVCaptureSession` que dans
une interface), `async-storage`, `react-native-screens`, `react-native-svg`, `gesture-handler`
et React Native lui-même.

Les textes anglais de base sont dans les options des plugins (`app.json`), les textes français
et anglais dans `apps/mobile/locales/`. `src/ios-permissions.test.ts` vérifie la configuration
écrite : les deux sources concordent, aucun texte ne reprend la formule par défaut des
bibliothèques, chaque plugin n'est déclaré qu'une fois (sinon la première entrée, sans options,
remettrait le texte par défaut), `ios.infoPlist` n'ajoute aucune clé à la main, et le micro
reste absent. Il ne calcule pas l'Info.plist produit : la commande ci-dessous le fait, et la
pré-revue des stores l'automatisera.

À refaire à chaque nouveau module natif ou mise à jour d'Expo :

1. chercher les API protégées dans tout le paquet de chaque module lié, sauf `android/` et les
   tests (`node_modules/.pnpm/<module>/node_modules/<module>/`) : le code natif est sous `ios/`,
   `apple/` ou à la racine selon les modules, et sous `React/` et `ReactCommon/` pour React
   Native ;
2. pour RevenueCat, absent de `node_modules` (CocoaPods le télécharge) : lire la version de
   `PurchasesHybridCommon` dans `RNPurchases.podspec`, puis celle de `RevenueCat` dans le
   podspec de PurchasesHybridCommon, et chercher dans les sources publiques à ces tags ;
3. vérifier la configuration générée, sans Mac :

```sh
cd apps/mobile
APP_VARIANT=production APP_BUNDLE_ID=org.example.app EXPO_PUBLIC_API_URL=https://api.example.org \
  npx expo config --type introspect --json   # ios.infoPlist : clés *UsageDescription
```

Au premier build iOS, lire l'Info.plist de l'IPA pour confirmer que la clé réseau local a
disparu, et surveiller l'e-mail d'Apple au premier envoi TestFlight : l'absence d'ITMS-90683
confirme la conclusion sur le micro.
