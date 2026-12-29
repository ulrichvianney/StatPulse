# ADR 0019 — Alertes de sécurité des dépendances : overrides pnpm et alerte Pillow

Statut : acceptée (phase 6 bis, étape 0.1)

## Contexte

Le 29/12/2026, Dependabot signale 14 alertes ouvertes :

- **13 alertes npm, toutes sur des dépendances transitives** :
  - `domutils` ≤ 4.0.2 (dont deux hautes) et `css-what` < 8.1.0 arrivent par `react-native-svg` 15,
    qui demande `css-select` 5 ;
  - `glob` 9 à 14.0.5 et `minimatch` 7 à 11.0.7 arrivent par Jest (`test-exclude`,
    `@jest/reporters`, `jest-config`, `jest-runtime`). `@expo/fingerprint`, qui demande
    `minimatch` 10, était déjà corrigé par un override plus ancien que cette ADR remplace.

  Aucune dépendance directe n'a encore de version qui les corrige. `react-native-svg` demande
  toujours `css-select` 5 dans sa dernière version (15.16.2 ; l'app suit la 15.16.0 choisie par
  Expo). `jest` et `babel-plugin-istanbul` sont déjà à leur dernière version, et la dernière
  version de `@jest/reporters` demande toujours `glob` 13.
- **1 alerte Python** : Pillow ≤ 13.0.0, GHSA-rr9w-vmjp-9cg9. Une division entière ou un modulo dans
  `ImageMath` peut déclencher une exception matérielle qui arrête le processus. Aucune version
  corrigée n'est publiée.

Pillow ne sert qu'à l'API, pour réencoder les captures jointes aux retours des testeurs
(`statpulse_api/feedback.py`, ADR 0017). Le code y appelle `Image.open` (PNG, JPEG ou WebP),
`thumbnail`, `ImageOps.exif_transpose`, `convert`, `Image.new`, `getchannel`, `paste` et `save`.
Le script d'amorçage des tests de bout en bout utilise aussi `ImageDraw`, et les tests `ExifTags`
et `PngImagePlugin`. Aucun de ces appels ne passe par `ImageMath`, et Pillow ne s'en sert pas en
interne : seul `PIL/ImageMath.py` le contient.

## Décision

1. **Overrides pnpm ciblés** dans `pnpm-workspace.yaml`. Chacun porte un commentaire avec les
   identifiants GHSA et la condition pour le retirer :
   - `react-native-svg>css-select` passe à ^7.0.0. css-select 7 accepte `css-what` 8.1 et
     `domutils` 4.1 sans les exiger (il demande `css-what` ^8.0.0 et `domutils` ^4.0.2) : deux
     overrides `css-select>css-what` ^8.1.0 et `css-select>domutils` ^4.1.0 les imposent donc.
     css-select 7 et toutes ses dépendances (`css-what`, `domutils`, `domhandler`,
     `domelementtype`, `dom-serializer`, `entities`, `nth-check`, `boolbase`) ne sont publiés
     qu'en modules ES. Seul le module `react-native-svg/css` s'en sert, et l'app ne l'importe
     pas : le bundle de l'app ne change pas. Si l'app l'importe un jour, il faudra ajouter ces
     paquets à `transformIgnorePatterns` dans `apps/mobile/jest.config.js` ;
   - `glob` de 9.0.0 à 14.0.5 passe à ^14.0.6, et `minimatch` de 7.0.0 à 11.0.7 passe à ^11.0.8.
     Ces deux versions gardent une version CommonJS, donc `require()` continue de fonctionner.
     Les suites Jest passent avec et sans couverture. `glob` 7 et `minimatch` 3 ou 5, encore
     présents, ne sont pas concernés.
2. **Pillow reste en 13.0.0** tant qu'aucun correctif n'existe : l'alerte n'est pas exploitable
   chez nous, car aucun code n'importe `ImageMath`.
3. **Cette condition est vérifiée automatiquement** : la règle ruff `TID251` (banned-api)
   interdit l'import de `PIL.ImageMath` dans le code que vérifie ruff, ce qui casse la CI si
   quelqu'un l'importe. `research/` est exclu de ruff mais n'importe pas Pillow. Un import
   dynamique (`importlib.import_module`) échapperait à la règle : la relecture des PR reste la
   dernière barrière.
4. **Une issue de rappel (#102)** suit la sortie du correctif : mettre à jour Pillow, fermer l'alerte,
   puis retirer l'interdiction si elle n'a plus de raison d'être.

## Conséquences

- Le dépôt n'a plus d'alerte npm ouverte, et l'alerte Pillow est documentée comme non
  exploitable.
- Les overrides font porter au dépôt la compatibilité de versions majeures non demandées par les
  paquets parents. Chaque mise à jour d'Expo, de React Native SVG ou de Jest doit donc être
  suivie de `pnpm why -r css-select css-what domutils glob minimatch`, pour retirer les overrides
  devenus inutiles.
- D'après l'avis GHSA, la faille demande une division ou un modulo `ImageMath` dont un
  opérande vaut −1, appliqué à une image en mode « I » contenant `INT32_MIN`, par exemple un TIFF
  forgé. En pratique, il faudrait donc deux changements pour l'exposer : du code qui appelle
  `ImageMath` (la règle ruff le refuse) et une façon de lui faire traiter une telle valeur, par
  exemple des images d'utilisateur acceptées en TIFF, alors que `feedback.py` n'ouvre que PNG,
  JPEG et WebP (`FORMATS`).
