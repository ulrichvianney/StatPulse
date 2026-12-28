# ADR 0018 — Logos des clubs, barre des jours et calendrier

- Statut : accepté
- Date : 2026-12-27
- Issue : #85 (phase 6)

## Contexte

L'écran des matchs ne montre qu'un jour à la fois, avec des flèches. Les testeurs veulent :
- choisir le jour dans une barre de jours qu'on fait défiler ;
- ouvrir un calendrier du mois qui montre les jours où il y a des matchs ;
- voir le logo de chaque club.

Ce sont les usages des applications de résultats. Il n'y a pas de bouton « en direct » : les
scores en direct ne sont pas couverts (phase 7).

API-Sports fournit un logo PNG par équipe sur un hôte d'images à part
(`media.api-sports.io/football/teams/{id}.png`). Ce fournisseur ne compte pas ces images dans le
quota du jour, mais il limite leur débit. Il demande de les garder en cache de notre côté.

Deux contraintes s'y ajoutent. D'abord, l'app ne doit jamais appeler le fournisseur, ni
connaître ses adresses (règles 1 et 5). Ensuite, les logos sont des marques des clubs : leur
usage dans une app commerciale doit être vérifié avant le lancement public.

## Décision

### Logos téléchargés par le serveur, servis par notre API

1. **Fournisseur** : `ApiSportsProvider.team_logo(id)`.
   - Il appelle l'hôte des images **sans la clé** et ne suit jamais une redirection.
   - Il respecte la réserve de quota (règle 5). Il n'enregistre pas d'appel, puisque les
     images ne sont pas comptées ; `/status` corrigerait sinon notre compteur.
   - Il lit la réponse en flux, plafonnée à 256 Ko.
   - Il n'accepte qu'un PNG complet (`check_png`) : signature, en-tête lisible, 1 024 px de
     côté au plus, fin de fichier présente.
   - Pas de nouvel essai : l'équipe est reprise à la passe suivante. Une erreur n'est jamais
     stockée.
2. **Base** : table `team_logos`, dans le schéma `public` comme les équipes (commune aux modes
   normal et démo).
   - Colonnes : l'image, son empreinte SHA-256, l'identifiant fournisseur et l'heure de
     réception (heure réelle, comme toute ingestion).
   - Cette table tient lieu de cache brut pour les images : `raw_payloads` ne garde que du
     JSON.
3. **Ingestion** : `statpulse logos fetch`. Équipes visées :
   - par défaut, celles qui jouent entre la veille et les 7 jours suivants ;
   - avec `--all`, toutes les équipes ayant un identifiant API-Sports.

   Seules les équipes sans logo sont téléchargées, sauf avec `--refresh`. Le prochain match
   passe d'abord. Une pause d'une seconde sépare deux images. Un logo absent (404) ou refusé
   est noté et la passe continue. Le quota, la limite par minute ou une coupure réseau
   arrêtent la passe ; ce qui est déjà enregistré reste. `statpulse logos status` donne l'état.
4. **Worker** : la synchronisation de nuit télécharge en dernier les logos manquants de la
   semaine, 60 au plus en 120 s, même en plan gratuit. Elle ne le fait que si le drapeau est
   activé quelque part. Une erreur de cette étape est notée et ne fait jamais échouer la tâche.
5. **API** :
   - `GET /v1/teams/{id}/logo` sert le PNG avec son ETag (l'empreinte) et
     `X-Content-Type-Options: nosniff`. Elle répond 304 si le client a déjà cette version.
   - L'URL donnée par l'API (`Team.logo_url`, `/v1/teams/{id}/logo?v=<12 caractères de
     l'empreinte>`) change avec l'image. Elle est donc mise en cache sans limite
     (`immutable`) ; sans version, ou avec une version périmée, le cache dure une heure.
   - La route a son propre compteur de débit (`API_MEDIA_RATE_LIMIT_PER_MINUTE`, 600 par
     minute et par IP), séparé de celui des routes JSON : une liste de matchs affiche des
     dizaines de logos à la fois.
   - Elle répond 404 tant que le drapeau n'est activé nulle part.
6. **Drapeau `team_logos_enabled`**, désactivé par défaut (migration 0019), par pays et par
   plateforme comme les autres.
   - `GET /v1/config` le donne à l'app (`team_logos`), en mode normal comme en démo.
   - `Team.logo_url` est rempli dès qu'un logo est enregistré, quel que soit le drapeau : les
     réponses en cache ne dépendent ni du pays ni de la plateforme. C'est l'app qui n'affiche
     les logos que si `team_logos` est vrai ; sinon, elle montre les initiales du club.

### Barre des jours et calendrier

- `GET /v1/fixtures/days?from&to&tz&competition` donne les jours de la période qui comptent au
  moins un match, avec leur nombre de matchs.
  - Les jours sont comptés dans le fuseau de l'utilisateur, avec les mêmes bornes que
    `/v1/fixtures`.
  - La période va de 1 à 62 jours ; sinon, 422.
  - Cache de 5 minutes.
  - La route est déclarée avant `/v1/fixtures/{id}`.
- L'app montre une barre de jours qui défile, centrée sur le jour choisi. Une icône ouvre le
  calendrier du mois : les jours sans match y sont estompés et la semaine commence le lundi.
  Le calendrier va de 12 mois en arrière à 3 mois en avant ; il remplace l'ancienne limite des
  flèches (de la veille à J+6). Les deux suivent la date de l'app (simulée en démo).

## Conséquences

- Les logos sont désactivés à la livraison. Pour les activer :
  1. remplir la table avec `statpulse logos fetch --all` ;
  2. activer le drapeau dans le back-office.

  La procédure est dans `docs/exploitation/production.md`.
- **Vérification juridique avant le lancement public** : les logos des clubs sont des marques.
  API-Sports les fournit sans accorder de droit sur elles. Leur usage dans l'app (affichage
  d'identification, sans association commerciale) est à valider. Le drapeau permet de les
  couper par pays sans nouvelle version de l'app.
- Volume : quelques centaines de logos de quelques Ko, dans la sauvegarde nocturne.
- Les tests n'utilisent que des PNG synthétiques fabriqués en mémoire
  (`statpulse_core.testing.synthetic_png`), jamais un vrai logo (règle 11).

## Alternatives écartées

- **L'app charge les logos chez le fournisseur** : cela exposerait son adresse et chaque
  testeur l'appellerait. Il n'y aurait ni contrôle de l'image ni moyen de couper l'affichage.
- **Stockage sur disque ou dans un service d'objets** : c'est une pièce de plus à sauvegarder
  et à exposer pour quelques Mo. PostgreSQL suffit, et le cache HTTP fait le reste.
- **Bouton « en direct »** : il n'y a pas de scores en direct fiables avec le plan actuel ;
  ce sera en phase 7.
