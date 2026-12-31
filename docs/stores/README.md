# Préparation des stores (phase 6, étape 4) — brouillons à valider

| Livrable | Fichier |
| --- | --- |
| Fiches FR et EN (titre, sous-titre, description, mots-clés, notes de version) | [`apps/mobile/store/`](../../apps/mobile/store/) |
| Réponses aux questionnaires (classification d'âge, sécurité des données Google, confidentialité Apple) | [`questionnaires.md`](questionnaires.md) |
| Captures d'écran à produire et icône définitive | [`captures.md`](captures.md) |
| Revue d'accessibilité (lecteurs d'écran, texte agrandi) | [`accessibilite.md`](accessibilite.md) |
| Liste de contrôle VoiceOver, sur iPhone après le renouvellement de l'adhésion Apple | [`voiceover.md`](voiceover.md) |

## Pré-revue automatique

```bash
pnpm store:prereview                                   # depuis la racine du dépôt
NODE_EXTRA_CA_CERTS=~/.statpulse-rehearsal/caddy-root.crt \
  pnpm store:prereview --site https://statpulse.localhost   # avec le site de la répétition
pnpm store:prereview --apk <fichier .apk>              # avec une build Android preview ou production
pnpm store:prereview --captures <dossier>              # avec les captures (.maestro/captures/run.sh)
```

Elle vérifie, sans compte ni build dans le cloud, ce que Google et Apple contrôlent, et écrit
un rapport Markdown hors du dépôt (dossier temporaire, ou `--out <dossier>`). Elle sort avec le
code 1 s'il reste une erreur bloquante :

- **Textes** : app, site, fiches et notifications du worker, sans vocabulaire de pari (liste
  commune `apps/mobile/test/forbidden-words.ts`).
- **Obligations** : suppression du compte dans l'app et sur le site, 18+, pages légales, URL
  d'assistance et de confidentialité des fiches Apple.
- **Paywall** : formules, prix donné par le store, restauration, renouvellement automatique,
  liens des conditions et de la confidentialité.
- **iOS** : configuration de la variante production résolue par `expo config --type introspect`.
  Elle contrôle l'identifiant, HTTPS seul, Sign in with Apple, l'APNs de production, le
  chiffrement à l'export, et chaque texte d'autorisation (bibliothèque qui l'exige, traductions).
- **Questionnaires** : les tables du serveur qui contiennent des données d'un utilisateur
  (`services/api/scripts/store_prereview_facts.py`) et les dépendances de l'app sont comparées
  à `questionnaires.md`. Une nouvelle dépendance doit être classée dans
  `apps/mobile/prereview/questionnaires.ts` (collecte ou non).
- **Build Android** (avec `--apk`, `ANDROID_HOME` défini pour `aapt2`) : identifiant de la
  variante, build non débogable, pas de HTTP en clair, permissions comparées à la liste justifiée
  de `apps/mobile/prereview/android.ts` (toute autre est une erreur), pas d'URL de développement
  ni de clé de test dans le bundle JavaScript. Les hôtes des URL citées par le bundle sont listés,
  quel que soit le schéma (Hermes fait chevaucher ses chaînes : « https » n'y est pas toujours
  entier) ; la valeur de repli `http://localhost:8081/` de React Native (getDevServer), présente
  dans tout bundle, n'est pas comptée comme URL de développement ;
  un service de statistiques, de publicité ou de rapports de plantage est une erreur, ces
  services étant déclarés absents dans `questionnaires.md`.
- **Site en ligne** (avec `--site`) : pages ouvertes par les stores et les équipes de revue.
- **Captures** (avec `--captures`) : écrans prévus par `captures.md`, formats de Google Play ;
  copie en PNG 24 bits dans `<dossier>/play`.

La build Android vient d'EAS (`eas build --profile preview --platform android`, APK à
télécharger depuis la page de la build). Une build Release locale sous Windows n'aboutit pas :
la compilation C++ dépasse la limite de 260 caractères des chemins (ninja 1.10 du SDK Android)
avec les dossiers de pnpm, même raccourcis.

`eas credentials` lit la configuration sur le poste avec l'`env` du profil, mais sans les
variables de l'environnement EAS (onglet « Environment variables ») : pour les variantes preview
et production, définir d'abord `EXPO_PUBLIC_API_URL` dans le terminal (PowerShell :
`$env:EXPO_PUBLIC_API_URL = "https://…"`). Toute URL https convient : elle n'entre pas dans les
identifiants.
Les profils n'ont pas de `channel` : le projet n'utilise pas EAS Update (`expo-updates`), chaque
version passe par une build et par les stores. Si `eas build` propose d'installer
`expo-updates`, répondre non.

Les décisions qui vous reviennent (textes juridiques, numéro d'aide par pays, domaine) sortent
en « à vérifier », pas en erreur.

## Fiches

Un fichier par champ, au format de fastlane (`deliver` pour Apple, `supply` pour Google) : on
copie chaque fichier dans la console, et un envoi automatique reste possible plus tard.

```
apps/mobile/store/apple/<fr-FR|en-US>/   name, subtitle, promotional_text, keywords,
                                          description, release_notes, support_url, privacy_url
apps/mobile/store/google/<fr-FR|en-US>/  title, short_description, full_description,
                                          changelogs/default
```

Le test `apps/mobile/src/store-listings.test.ts` vérifie les limites des consoles (titre et
sous-titre 30 caractères, texte promotionnel 170, description 4 000, mots-clés Apple 100 octets,
description courte Google 80, notes de version Google 500) et les règles de contenu :
- aucun mot de pari : la liste commune avec les textes de l'app (`apps/mobile/test/forbidden-words.ts` :
  « gagner », « gains », « parier », « cote », « miser », « bookmaker », « bet », « odds »,
  « code promo », noms d'opérateurs…), plus les interdits propres aux fiches (« pari »,
  « gagnant », « tips », « gambling », « prono »…), avec des limites de mot qui tiennent compte
  des accents ; « Paris Saint-Germain » reste possible ;
- « pronostic » hors des titres et des mots-clés, aucune mention de l'autre store ;
- « 18 ans et plus » (ou « (18+) ») et « sans garantie de résultat » dans chaque description ;
- liens des conditions et de la confidentialité dans la description Apple, URL d'assistance et
  de confidentialité (guideline 3.1.2) ;
- aucun fichier de fiche hors de ceux que le test contrôle.

Notes de version Google : `changelogs/default.txt` sert à toutes les versions ; un fichier
`changelogs/<versionCode>.txt` le remplace pour une version donnée.

## À valider ou compléter

1. **Nom dans les stores** : « StatPulse : analyse football » / « StatPulse: Football Analysis »
   (30 caractères au plus). Le nom affiché sous l'icône reste « StatPulse » (`APP_NAME`).
2. **« Pronostic » écarté des titres et des mots-clés** : le mot est employé dans l'app, mais dans
   les stores il rapproche StatPulse des apps de paris. Les fiches parlent d'« analyse » et de
   « probabilités ».
3. **`[DOMAINE]`** : à remplacer par votre domaine dans les descriptions Apple et dans
   `questionnaires.md` une fois le serveur en ligne.
4. **Classification d'âge Apple** : « Gambling : Oui » (recommandé, 18+) ou « Non » avec
   l'option « 18+ » imposée ; le choix est expliqué dans `questionnaires.md`.
5. **Pages légales** : conditions d'utilisation et politique de confidentialité sont encore des
   brouillons (« [À COMPLÉTER] ») ; elles doivent être finalisées avant la première soumission,
   avec les dispositions propres à chaque pays de lancement (site `/legal/<doc>/<pays>` et app,
   #97). Un pays de lancement sans dispositions propres suit la version générale.
6. **Icône** : celle du modèle Expo est encore en place ; cahier des charges dans `captures.md`.
7. **Page d'assistance** : `https://[DOMAINE]/<fr|en>/support` (obligatoire chez Apple) existe
   sur le site (#129). Il reste à choisir l'adresse de contact et à la renseigner dans
   `SUPPORT_EMAIL` (`.env` du serveur). Sans elle, la page affiche un texte d'attente.
8. **Connexion Google** : la portée `profile` (nom et photo dans le jeton, jamais conservés) est
   déclarée telle quelle ; la retirer est un changement à part, à décider.
9. **Suppression chez RevenueCat** : la fiche du client n'est pas effacée par l'app ; manuel en
   attendant une suppression automatique (voir `questionnaires.md`).
