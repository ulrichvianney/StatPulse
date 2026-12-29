# ADR 0019 — Alertes de sécurité des dépendances : overrides pnpm et alerte Pillow

Statut : acceptée (phase 6 bis, étape 0.1)

## Contexte

Le 29/12/2026, Dependabot signale 14 alertes ouvertes :

- **13 alertes npm, toutes sur des dépendances transitives** :
  - `domutils` ≤ 4.0.2 (dont deux hautes) et `css-what` < 8.1.0 arrivent par `react-native-svg` 15,
    qui demande `css-select` 5 ;
  - `glob` 9 à 14.0.5 et `minimatch` 7 à 11.0.7 arrivent par les outils de couverture de Jest
    (`test-exclude`, `@jest/reporters`) et par Expo.

  Aucune dépendance directe n'a encore de version qui les corrige. `react-native-svg` demande
  toujours `css-select` 5 dans sa dernière version (15.16.2 ; l'app suit la 15.16.0 choisie par
  Expo). `jest` et `babel-plugin-istanbul` sont déjà à leur dernière version, et la dernière
  version de `@jest/reporters` demande toujours `glob` 13.
- **1 alerte Python** : Pillow ≤ 13.0.0, GHSA-rr9w-vmjp-9cg9. Une division entière ou un modulo dans
  `ImageMath` peut déclencher une exception matérielle qui arrête le processus. Aucune version
  corrigée n'est publiée.

Pillow ne sert qu'à l'API, pour réencoder les captures jointes aux retours des testeurs
(`statpulse_api/feedback.py`, ADR 0017). Le code y appelle `Image.open` (PNG, JPEG ou WebP),
`thumbnail`, `ImageOps.exif_transpose`, `convert`, `paste` et `save`. Le script d'amorçage des
tests de bout en bout et les tests utilisent aussi `ImageDraw`. Aucun de ces appels ne passe par
`ImageMath`, et Pillow ne s'en sert pas en interne : seul `PIL/ImageMath.py` le contient.

## Décision

1. **Overrides pnpm ciblés** dans `pnpm-workspace.yaml`. Chacun porte un commentaire avec les
   identifiants GHSA et la condition pour le retirer :
   - `react-native-svg>css-select` passe à ^7.0.0, qui dépend de `css-what` 8.1 et `domutils` 4.1.
     Ces versions ne sont publiées qu'en modules ES. Seul le module `react-native-svg/css` s'en
     sert, et l'app ne l'importe pas : le bundle de l'app ne change pas ;
   - `glob` de 9.0.0 à 14.0.5 passe à ^14.0.6, et `minimatch` de 7.0.0 à 11.0.7 passe à ^11.0.8.
     Ces deux versions gardent une version CommonJS, donc `require()` continue de fonctionner.
     Les suites Jest passent avec et sans couverture. `glob` 7 et `minimatch` 3 ou 5, encore
     présents, ne sont pas concernés.
2. **Pillow reste en 13.0.0** tant qu'aucun correctif n'existe : l'alerte n'est pas exploitable
   chez nous, car aucun code n'importe `ImageMath`.
3. **Cette condition est vérifiée automatiquement** : la règle ruff `TID251` (banned-api)
   interdit `PIL.ImageMath` dans tout le code Python, ce qui casse la CI si quelqu'un l'importe.
4. **Une issue de rappel (#102)** suit la sortie du correctif : mettre à jour Pillow, fermer l'alerte,
   puis retirer l'interdiction si elle n'a plus de raison d'être.

## Conséquences

- Le dépôt n'a plus d'alerte npm ouverte, et l'alerte Pillow est documentée comme non
  exploitable.
- Les overrides font porter au dépôt la compatibilité de versions majeures non demandées par les
  paquets parents. Chaque mise à jour d'Expo, de React Native SVG ou de Jest doit donc être
  suivie de `pnpm why css-select glob minimatch`, pour retirer les overrides devenus inutiles.
- Pillow ne devient exploitable que si du code évalue une expression `ImageMath`, a fortiori sur
  une entrée d'un utilisateur. La règle ruff le refuse.
