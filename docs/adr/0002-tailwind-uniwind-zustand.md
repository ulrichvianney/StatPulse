# ADR 0002 — Tailwind CSS, Uniwind et Zustand pour les fronts

- **Statut** : accepté
- **Date** : 2026-12-19

## Contexte

Le web (Next.js) et le mobile (Expo) doivent partager la même identité visuelle et les
mêmes habitudes de code, sans CSS écrit à la main. React Native n'interprète pas les
classes Tailwind : il faut un adaptateur.

## Décision

- **Tailwind CSS 4** sur les deux apps, avec un thème unique :
  `packages/ts/ui-tokens/theme.css`. Un test vérifie qu'il est identique aux tokens
  TypeScript.
- **Uniwind** sur mobile : version stable, conçue pour Tailwind 4, citée par la
  documentation d'Expo.
- **Zustand** pour l'état client partagé entre composants. Premier usage : la langue.

## Alternatives écartées

- **NativeWind 4** (stable) : conçu pour Tailwind 3, donc deux versions et deux formats
  de thème. **NativeWind 5** (Tailwind 4) n'est qu'en release candidate. À réévaluer si
  Uniwind pose problème.
- **CSS Modules, `StyleSheet`** : styles non partageables entre web et mobile.

## Conséquences

- `withUniwindConfig` doit rester l'enveloppe la plus externe de `metro.config.js`.
- `apps/mobile/src/uniwind-types.d.ts` est généré par Metro et commité, car la
  vérification des types en CI en a besoin.
- Sur le web, les composants qui lisent un store sont des composants client ; les
  données restent chargées côté serveur.
- Le choix de langue n'est pas encore mémorisé entre deux visites.
