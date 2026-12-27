# Captures d'écran et icône — liste à produire (brouillon à valider)

Les captures se font en **mode production avec données réelles** (jamais le bandeau « Démo »),
depuis l'émulateur Android et le simulateur iOS, avec un compte de test (aucune donnée
personnelle à l'écran). Une série en français, une en anglais. Les formats sont ceux des pages
d'aide lues le 27/12/2026 : revérifiez-les dans les consoles au moment de l'envoi.

## Formats

| Store | Élément | Format |
| --- | --- | --- |
| App Store | Captures iPhone | 6,9 pouces : 1320 × 2868 (ou 1290 × 2796), portrait ; à défaut 6,5 pouces : 1284 × 2778. 1 à 10 par langue. L'app est iPhone seulement (pas de `supportsTablet`) : pas de captures iPad |
| App Store | Icône | 1024 × 1024, sans transparence (fournie par le build : `assets/expo.icon`) |
| Google Play | Captures téléphone | 2 à 8, PNG 24 bits ou JPEG, côtés entre 320 et 3840 px, **le grand côté au plus le double du petit** : 1080 × 1920 ou 1080 × 2160 conviennent, pas 1080 × 2400 (rogner ou choisir un profil d'émulateur adapté) ; 4 au moins de 1080 px de large pour les mises en avant |
| Google Play | Icône | 512 × 512, PNG 32 bits avec transparence, 1 Mo au plus |
| Google Play | Image de présentation | 1024 × 500, JPEG ou PNG 24 bits, sans transparence (obligatoire pour publier la fiche) |

## Écrans à capturer (ordre proposé)

1. **Matchs du jour** : puces de compétitions, une carte « Analyse gratuite » et une carte VIP,
   barres de probabilités, confiance.
2. **Fiche match → Probabilités** : score le plus probable, plus de 2,5 buts, les deux équipes
   marquent, buts attendus.
3. **Fiche match → Pourquoi** : facteurs favorables et défavorables, avec leur poids en points.
4. **Fiche match → Absences** : absents pondérés par leur importance la saison précédente.
5. **Track record** : calibration (annoncé et observé), journal scellé avec son empreinte. Avant
   200 matchs réglés, l'écran affiche le message de volume insuffisant : le garder tel quel.
6. **Abonnement VIP** : formules avec les prix du store (XOF ou XAF selon le compte de test) et
   les mentions (renouvellement, informatif, 18+).
7. **Compte** : notifications des matchs suivis, plafond quotidien et pause.

Facultatif : la page d'accueil « Des estimations, pas des certitudes ».

Règles : pas de texte ajouté qui promette un résultat ; pas de cote, de logo ni de nom
d'opérateur de paris ; pas d'emoji. Une légende courte par capture est possible (« Comprendre
chaque match », « Un historique vérifiable »…), dans la même règle de vocabulaire que les fiches.

## Préparer l'appareil

- Android : barre d'état propre avec le mode démo du système
  (`adb shell settings put global sysui_demo_allowed 1`, puis
  `adb shell am broadcast -a com.android.systemui.demo -e command clock -e hhmm 1200`), capture
  avec `adb exec-out screencap -p > capture.png`.
- iOS : `xcrun simctl status_bar booted override --time 9:41 --batteryState charged
  --batteryLevel 100`, capture avec `xcrun simctl io booted screenshot capture.png`.
- Langue de l'app : Compte → langue (FR ou EN) ; langue du système assortie pour les dates.

## Icône définitive (à prévoir)

L'icône actuelle est celle du modèle Expo (`assets/images/icon.png`, `assets/expo.icon`, icônes
adaptatives Android) : elle doit être remplacée avant toute soumission, l'App Review refusant les
icônes provisoires. Cahier des charges proposé, d'après DESIGN.md :

- fond `#0B1020`, motif à l'accent unique `#C8F169` (par exemple un pouls ou trois barres de
  probabilités), lisible à 48 px, sans texte, sans ballon trompe-l'œil ni symbole de jeu d'argent ;
- livrables : 1024 × 1024 sans transparence (iOS, à placer dans `assets/expo.icon` via Icon
  Composer), premier plan et arrière-plan adaptatifs Android 1024 × 1024 (zone sûre au centre,
  66 %), version monochrome Android, 512 × 512 pour Google Play, image de présentation 1024 × 500 ;
- vérifier l'absence de ressemblance avec une marque existante (recherche faite avec le dépôt de
  la marque StatPulse).
