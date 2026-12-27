# Préparation des stores (phase 6, étape 4) — brouillons à valider

| Livrable | Fichier |
| --- | --- |
| Fiches FR et EN (titre, sous-titre, description, mots-clés, notes de version) | [`apps/mobile/store/`](../../apps/mobile/store/) |
| Réponses aux questionnaires (classification d'âge, sécurité des données Google, confidentialité Apple) | [`questionnaires.md`](questionnaires.md) |
| Captures d'écran à produire et icône définitive | [`captures.md`](captures.md) |
| Revue d'accessibilité (lecteurs d'écran, texte agrandi) | [`accessibilite.md`](accessibilite.md) |

## Fiches

Un fichier par champ, au format de fastlane (`deliver` pour Apple, `supply` pour Google) : on
copie chaque fichier dans la console, et un envoi automatique reste possible plus tard.

```
apps/mobile/store/apple/<fr-FR|en-US>/   name, subtitle, promotional_text, keywords,
                                          description, release_notes
apps/mobile/store/google/<fr-FR|en-US>/  title, short_description, full_description,
                                          changelogs/default
```

Le test `apps/mobile/src/store-listings.test.ts` vérifie les limites des consoles (titre et
sous-titre 30 caractères, texte promotionnel 170, description 4 000, mots-clés Apple 100 octets,
description courte Google 80, notes de version Google 500) et les règles de contenu : aucun mot
de pari (« gagner », « gains », « pari », « cote », « bookmaker », « bet », « odds », « tips »…),
mention 18+ et « sans garantie de résultat » dans chaque description, liens des conditions et
de la confidentialité dans la description Apple (guideline 3.1.2).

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
   brouillons (« [À COMPLÉTER] ») ; elles doivent être finalisées avant la première soumission.
6. **Icône** : celle du modèle Expo est encore en place ; cahier des charges dans `captures.md`.
