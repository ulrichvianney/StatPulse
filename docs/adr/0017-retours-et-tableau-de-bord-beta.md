# ADR 0017 — Retours des testeurs et tableau de bord de la bêta

Statut : acceptée (phase 6, étape 3)

## Contexte

La bêta fermée (20 à 50 testeurs) a besoin de deux choses :

- un **formulaire de retours** dans l'app (Compte → Donner un avis) : un message, une capture
  d'écran facultative avec accord explicite, et la version de l'app. Les retours sont stockés
  côté API et lus dans le back-office ;
- un **tableau de bord de la bêta** dans le back-office : testeurs actifs, pronostics publiés,
  calibration réelle (avec le message de volume insuffisant) et retours.

Une capture d'écran peut montrer des données personnelles. Une photo choisie par erreur dans la
galerie peut aussi porter la position et le modèle de l'appareil dans ses métadonnées EXIF.

## Décision

1. **Table `feedback`** (migration 0018, schéma `public`, commune aux deux modes comme les
   comptes, supprimée avec le compte par `ON DELETE CASCADE`). Elle contient :
   - le message (1 à 4 000 caractères) ;
   - la version de l'app avec son numéro de build (« 1.0.0 (12) ») ;
   - la plateforme (`ios`, `android`) ;
   - la capture facultative et la date de l'accord. Une contrainte interdit une capture sans
     date d'accord, et l'inverse.

   Rien d'autre n'est collecté : ni modèle d'appareil, ni version du système, ni position.
2. **Envoi** : `POST /v1/me/feedback`, compte obligatoire.
   - Au plus 10 retours par compte sur 24 heures glissantes (429 au-delà), recomptés sous
     verrou du compte juste avant l'insertion : des envois simultanés ne dépassent pas le
     plafond.
   - La capture arrive en base64 (8 Mo au plus, environ 6 Mo d'image). Elle n'est acceptée
     qu'avec `consent: true` ; l'app ne l'envoie qu'après la case d'accord.
   - L'API la décode puis la **réencode** avec Pillow : PNG, JPEG ou WebP en entrée (aucun
     autre lecteur de Pillow n'est essayé), 20 millions de pixels au plus, refusée avant
     décodage (la plus grande capture d'iPad fait environ 5,7 millions de pixels). Elle est
     réduite à 2 000 px avant d'être orientée, les zones transparentes posées sur un fond noir.
     L'API enregistre un JPEG neuf **sans aucune métadonnée** (ni EXIF, ni XMP, ni profil ICC,
     ni commentaire). Le back-office n'affiche que ce JPEG, jamais le fichier reçu.
   - Coût borné : deux réencodages à la fois par processus, hors de la boucle d'événements et
     sans garder de connexion à la base ; 20 envois avec capture par compte et par jour UTC
     (fenêtre fixe), refusés compris (compteur incrémenté avant le décodage). Un fichier malformé donne un 422, jamais
     une erreur 500.
   - Caddy plafonne le corps des requêtes de l'API à 10 Mo.
3. **Back-office** (rôle `viewer`, comme la liste des comptes) :
   - `GET /v1/admin/feedback` : retours du plus récent au plus ancien, avec l'e-mail du compte
     (pagination par `before_id`) ;
   - `GET /v1/admin/feedback/{id}/screenshot` : la capture (`image/jpeg`, `no-store`) ;
   - `GET /v1/admin/beta` : le tableau de bord.
4. **Définitions du tableau de bord** :
   - **testeurs actifs** : comptes dont une session a été ouverte ou renouvelée (jeton de
     rafraîchissement émis) dans les dernières 24 heures ou les 7 derniers jours, à l'heure
     réelle. Une session dure 15 minutes : chaque ouverture de l'app la renouvelle ;
   - **comptes avec appareil**, **VIP actifs** (RevenueCat) ;
   - **pronostics publiés** : matchs distincts ayant une ligne publiée avant match (`publish`
     ou `supersede`, rejeux exclus) jusqu'à l'heure de l'application ; annulations (celles des
     rejeux exclues aussi) ; dernier jour scellé ; dernier jour publié dans le dépôt public
     (vide en mode démo : la publication ne concerne que la chaîne de production) ;
   - **track record** : le même calcul que `/v1/track-record`, avec le seuil de 200 matchs
     réglés en dessous duquel les chiffres ne sont pas significatifs ;
   - **retours** : total, 7 derniers jours, avec capture.

## Conséquences

- L'API dépend de Pillow (réencodage des captures).
- Les captures sont stockées dans PostgreSQL et entrent dans la sauvegarde nocturne. Le volume
  reste faible pour une bêta : au plus 10 retours par jour et par compte, quelques centaines de
  Ko par capture.
- Les retours sont conservés au plus `FEEDBACK_RETENTION_MONTHS` mois après leur réception
  (12 par défaut, de 1 à 120), et moins si le compte est supprimé avant. Chaque nuit à 02:30 UTC,
  la tâche `statpulse.purge_feedback` du worker supprime les plus anciens. La capture est dans la
  même ligne et part avec elle. La purge est planifiée dès qu'un Beat tourne : en production,
  même en surveillance seule, et en démo, car la table est commune aux deux modes. Elle suit
  l'heure réelle, comme `created_at`.
- La purge passe une fois par nuit, donc un retour peut rester jusqu'à un jour de plus que la
  durée, davantage si le worker est arrêté. L'horloge de la purge est bornée par l'heure réelle :
  une horloge démo réglée dans le futur ne supprime rien trop tôt.
- Les sauvegardes chiffrées gardent une copie d'un retour supprimé environ
  `BACKUP_RETENTION_DAYS` jours (30 par défaut, rotation après une sauvegarde réussie). La valeur
  0, qui ne supprime jamais les anciennes copies, ne convient pas une fois des retours reçus.
- La politique de confidentialité (site et app, FR et EN) indique cette durée. Elle est à
  mettre à jour si la valeur change.
- Les questionnaires des stores (étape 4) doivent les déclarer : messages et contenu fourni par
  l'utilisateur, photos facultatives, pour l'assistance et le fonctionnement de l'app, liés au
  compte, jamais partagés ni utilisés pour la publicité.
