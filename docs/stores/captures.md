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
| Google Play | Captures téléphone | 2 à 8, PNG 24 bits ou JPEG, côtés entre 320 et 3840 px, **le grand côté au plus le double du petit** : 1080 × 1920 ou 1080 × 2160 conviennent, pas 1080 × 2400 (sur l'émulateur : `adb shell wm size 1080x1920` avant les captures, `adb shell wm size reset` après) ; pour les mises en avant, 4 au moins au format 9:16 et d'au moins 1080 px de large (1080 × 1920) |
| Google Play | Icône | 512 × 512, PNG 32 bits, 1 Mo au plus ; carré plein et opaque, sans coins arrondis ni ombre (Google les ajoute) |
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

## Générer les captures Android

`apps/mobile/.maestro/captures/run.sh <dossier hors du dépôt> <jour>` fait les captures 1 à 7 sur
l'émulateur, en français puis en anglais, contre l'API de la répétition en mode production. Il
prépare aussi l'appareil comme décrit ci-dessous, puis lance `pnpm store:prereview --captures`,
qui vérifie les formats de Google Play et copie les captures en PNG 24 bits (sans couche alpha)
dans `<dossier>/play`. Prérequis et commandes : `apps/mobile/.maestro/README.md`. La capture VIP
demande un build relié au store (formules et prix réels) : elle se refait avec le build de test.

## Préparer l'appareil

- Android : barre d'état propre avec le mode démo du système
  (`adb shell settings put global sysui_demo_allowed 1`, puis
  `adb shell am broadcast -a com.android.systemui.demo -e command clock -e hhmm 1200`), capture
  avec `adb exec-out screencap -p > capture.png` depuis Git Bash ou cmd. Dans Windows PowerShell,
  la redirection `>` réécrit les octets et corrompt le PNG : passer par
  `adb shell screencap -p /sdcard/capture.png` puis `adb pull /sdcard/capture.png`.
- iOS : `xcrun simctl status_bar booted override --time 9:41 --batteryState charged
  --batteryLevel 100`, capture avec `xcrun simctl io booted screenshot capture.png`.
- Langue de l'app : Compte → langue (FR ou EN). Les dates suivent la langue de l'app, les heures
  le fuseau horaire de l'appareil.

## Icône définitive (à prévoir)

L'icône actuelle est celle du modèle Expo (`assets/images/icon.png`, `assets/expo.icon`, icônes
adaptatives Android) : elle doit être remplacée avant toute soumission, l'App Review refusant les
icônes provisoires. Cahier des charges proposé, d'après DESIGN.md :

- fond `#0B1020`, la couleur `background` des tokens. `app.json` l'utilise déjà pour la vue
  racine, l'écran de démarrage et le fond de l'icône adaptative (vérifié par
  `src/build-config.test.ts`). Pour que cette couleur s'applique derrière l'icône adaptative,
  retirer `backgroundImage` ou livrer une image de fond `#0B1020` avec l'icône définitive :
  tant que l'image bleu clair du modèle reste déclarée, c'est elle qui s'affiche ;
- motif à l'accent unique `#C8F169` (par exemple un pouls ou trois barres de probabilités),
  lisible à 48 px, sans texte, sans ballon trompe-l'œil ni symbole de jeu d'argent ;
- livrables :
  - iOS : `assets/expo.icon` est un document Icon Composer, en calques (fond, motif) avec ses
    variantes claire, sombre et teintée : il se crée dans Icon Composer à partir des calques,
    pas d'une simple image. Export App Store 1024 × 1024 sans transparence ;
  - Android : premier plan et arrière-plan adaptatifs de 1024 × 1024 (108 dp). Le motif tient
    dans la zone sûre, un cercle de 66 dp de diamètre au centre, soit environ 61 % du côté. Plus
    une version monochrome ;
  - Google Play : icône 512 × 512 et image de présentation 1024 × 500 ;
- vérifier l'absence de ressemblance avec une marque existante (recherche faite avec le dépôt de
  la marque StatPulse).
