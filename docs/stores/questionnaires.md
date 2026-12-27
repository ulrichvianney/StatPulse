# Questionnaires des stores — réponses préparées (brouillon à valider)

Réponses aux questionnaires de Google Play Console et d'App Store Connect, établies d'après ce
que l'app et le serveur collectent **vraiment** (inventaire ci-dessous, vérifié dans le code au
27/12/2026). À reprendre si une fonction ajoute une donnée : un formulaire faux peut valoir un
retrait de l'app.

Les libellés des consoles changent souvent : ceux cités ici sont ceux des pages d'aide lues le
27/12/2026 ; vérifiez-les à l'écran au moment de remplir.

## 1. Inventaire des données

L'app reste utilisable **sans compte** : rien n'est alors envoyé, sauf les requêtes de lecture
(matchs, track record) qui ne contiennent aucune donnée personnelle.

| Donnée | Quand | Où | Durée |
| --- | --- | --- | --- |
| Adresse e-mail | compte créé (e-mail et mot de passe, ou adresse transmise par Apple ou Google) | `users.email` | jusqu'à la suppression du compte |
| Identifiants de compte : UUID StatPulse, identifiant Apple ou Google (`subject`) | compte créé | `users`, `auth_identities` | idem |
| Pays de résidence (déclaré), langue | compte créé | `users` | idem |
| Date de naissance | inscription | **non conservée** : sert au seul contrôle 18+ | durée de la requête |
| Jeton de notification Expo, plateforme, langue, fuseau horaire | notifications activées | `devices` | jusqu'à la désactivation ou la suppression du compte |
| Matchs suivis, préférences de notification, plafond quotidien, pause | réglages du compte | `followed_fixtures`, `notification_preferences`, `responsible_gaming` | idem |
| Notifications envoyées (type, match, statut) | envoi | `notifications` | idem |
| Abonnement : droit VIP, échéance, produit ; événements RevenueCat (identifiant d'utilisateur = UUID StatPulse, produit, prix, devise, pays du store, transactions) | achat, renouvellement, résiliation | `entitlements`, `revenuecat_events` | idem |
| Avis : message, version de l'app, système (iOS ou Android) | Compte → Donner un avis | `feedback` | idem (durée de conservation à fixer, ADR 0017) |
| Capture d'écran jointe à un avis | seulement si l'utilisateur la joint **et** coche l'accord | `feedback.screenshot`, réencodée en JPEG sans métadonnées (ni position, ni appareil) | idem |
| Trace de suppression : empreinte de l'identifiant, date, origine | suppression du compte | `account_deletions` | conservée (aucune donnée personnelle) |
| Adresse IP | chaque requête | limite de débit (Redis, quelques minutes) ; journaux du conteneur API (rotation, 50 Mo au plus) | éphémère |

SDK tiers présents dans l'app :

- **RevenueCat** (`react-native-purchases`) : historique d'achats, identifiant d'utilisateur
  (UUID StatPulse, aucun attribut d'abonné, aucune adresse e-mail), pays déduit de l'adresse IP
  selon sa documentation. Il agit comme prestataire pour le compte de StatPulse.
- **Expo Push** (`expo-notifications`) : le jeton passe par le service d'Expo puis par APNs ou
  FCM pour acheminer les notifications (prestataires).
- **Connexion avec Apple / Google** : seule l'adresse e-mail est demandée (pas le nom).
- Aucun SDK de statistiques, de publicité ni de rapport de plantage. Aucun identifiant
  publicitaire (IDFA, AAID). Aucune géolocalisation par GPS.

Transport : HTTPS partout (Caddy). Suppression : dans l'app (Compte → Supprimer mon compte) et
sur le site (`https://[DOMAINE]/fr/account-deletion`, confirmation par e-mail). Les données sont
effacées tout de suite (cascade en base) ; les sauvegardes chiffrées qui les contiennent encore
sont supprimées au bout de 30 jours (`BACKUP_RETENTION_DAYS`).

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
| Personal info → Email address | Oui (compte facultatif) | Non | App functionality, Account management |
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
d'inscription et n'est pas conservée.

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
  operators and no ads. The VIP subscription unlocks the analysis of every match. Users must
  declare they are 18 or older. »
- **Chiffrement à l'export** : HTTPS standard uniquement, `ITSAppUsesNonExemptEncryption = false`
  (déjà dans `app.config.ts`).
- **Connexion avec Apple** : présente (guideline 4.8, l'app propose aussi Google).
- **Suppression du compte dans l'app** : présente (guideline 5.1.1(v)) ; sur le web pour Google.
- **Abonnements** : la fiche Apple donne les liens des conditions d'utilisation et de la
  confidentialité (guideline 3.1.2) ; les pages légales du site sont encore marquées
  « [À COMPLÉTER] » et doivent l'être avant la soumission.
