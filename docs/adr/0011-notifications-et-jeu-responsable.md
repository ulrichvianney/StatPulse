# ADR 0011 — Notifications, jeu responsable et rattrapage du worker

Statut : acceptée (phase 4, étape 0)

## Contexte

L'app mobile (phase 4) doit pouvoir prévenir l'utilisateur quand les analyses du lendemain
paraissent, ou quand l'analyse d'un match qu'il suit est recalculée avant le coup d'envoi. Elle
doit aussi proposer des réglages de jeu responsable : un plafond de notifications et une
pause. Ces réglages ne valent que s'ils sont appliqués par le serveur, pas par l'app.

## Décision

1. **Tables** (migration 0012, schéma `public`, communes aux deux modes comme les comptes,
   supprimées avec le compte) :
   - `devices` : jeton Expo Push (unique), plateforme, langue (`fr`/`en`), fuseau IANA ;
   - `notification_preferences` ; `followed_fixtures` ; `responsible_gaming` ;
   - `notifications` : une ligne par (compte, mode, clé), avec son statut final :
     - `sent` : envoyée ;
     - `skipped_pause` : sautée, car une pause est en cours ;
     - `skipped_cap` : sautée, car le plafond est atteint ;
     - `skipped_no_device` : sautée, car le compte n'a aucun appareil ;
     - `expired` : le moment est passé avant l'envoi ;
     - `failed` : refusée par Expo.

     La clé unique rend la préparation idempotente.
2. **API** (`/v1/me/...`, compte obligatoire) :
   - **Appareils** : `POST /devices` crée ou met à jour l'appareil ; `DELETE /devices`
     (corps `expo_token`) l'oublie.
     - Le jeton et le fuseau sont validés.
     - Un jeton déjà connu passe au dernier compte connecté.
     - Au plus 10 appareils par compte.
   - **Préférences** : `GET/PUT /notifications`. Sans réglage enregistré, les matchs suivis
     déclenchent une alerte et les nouveaux pronostics non.
   - **Matchs suivis** : `GET /follows`, `PUT/DELETE /follows/{fixture_id}`, 200 au plus.
   - **Jeu responsable** : `GET/PUT /responsible-gaming`.
     - Plafond de 0 à 10 notifications par 24 h glissantes, 3 par défaut.
     - Pause jusqu'à une date, entre maintenant et un an.
     - **Une pause en cours peut être prolongée, jamais raccourcie ni levée** : c'est le
       principe d'une pause de jeu responsable. Une tentative est refusée en 409.
3. **Deux sortes de notifications**, préparées d'après le journal des 6 dernières heures :
   - `followed_update` : une ligne `supersede` (recalcul H-45) sur un match suivi ; elle
     expire au coup d'envoi ;
   - `new_predictions` : des lignes `publish` pour un jour de matchs. Il y en a une seule par
     compte et par jour de matchs, et elle expire au premier coup d'envoi.

   Les textes (FR/EN, langue de l'appareil) ne contiennent **aucune probabilité** : rien de VIP
   ne sort par une notification. Ils ne contiennent non plus aucun vocabulaire de pari (un
   test le vérifie). Les données (`fixture_id`, `kind`, `mode`) servent à ouvrir la fiche du
   match.
4. **Le serveur applique les réglages** au moment de l'envoi. Pause, plafond et nuit suivent
   l'**heure réelle**, même en démo : ce sont des décisions et des téléphones de la vraie vie.
   - **Pause** : aucune notification tant qu'elle court.
   - **Plafond** : compté sur les vraies 24 h glissantes (`sent_real_at`), tous modes
     confondus. Une avance de la démo ne le remet donc pas à zéro.
   - **Nuit** : jamais d'envoi entre 22 h et 8 h dans le fuseau de l'appareil. La notification
     attend le matin, et expire si son moment est passé.
   - **Expiration** : elle suit l'horloge du mode (coup d'envoi simulé en démo).
   - **Jour annoncé** (« pour le JJ/MM ») : celui du premier match, dans le fuseau de
     l'appareil.
5. **Envoi** : tâche `statpulse.send_notifications`, toutes les 5 min en production et chaque
   minute en démo (horloge simulée, titre préfixé « Démo »).
   - Elle s'exécute sous verrou et laisse une ligne `job_runs`.
   - Les messages partent par lots de 100 vers l'API Expo Push (`statpulse_providers.expo_push`).
   - Un jeton `DeviceNotRegistered` supprime l'appareil.
   - Si Expo est indisponible, la tâche se met en pause et les notifications restent en
     attente.
   - Rien n'est envoyé sans `NOTIFICATIONS_ENABLED=true`.
   - `demo reset` efface les notifications démo, car leurs clés renvoient à l'ancienne chaîne.
6. **Rattrapage** : au démarrage du worker (signal `worker_ready`), si Beat est actif en mode
   normal, `statpulse.catch_up` règle les matchs dus et scelle les jours écoulés.
   - Ces deux tâches sont idempotentes : sans retard, le rattrapage n'a aucun effet.
   - La ligne `job_runs` « catch_up » garde la date du dernier succès de chacune.
   - En démo, le tick rattrape déjà tout jusqu'à l'heure simulée.

## Limites connues

- Les lots partent un par un, et chaque lot est enregistré dès son envoi. Si Expo échoue, les
  lots déjà partis ne sont jamais renvoyés, et les suivants restent en attente pour la relance.
- Les reçus Expo (deuxième étape de vérification d'Expo, qui confirme la livraison à Apple ou
  Google) ne sont pas encore relus. Seuls les tickets d'envoi le sont, message par message.
- Pas d'alerte « compos » dédiée (cahier des charges) : elle est couverte par l'alerte de
  recalcul H-45. Avec le plan Pro, les compositions officielles sont lues avant ce recalcul
  (ADR 0016), mais elles n'entrent que dans l'indice de confiance, pas dans les probabilités.
  Le plan gratuit ne les fournit pas.
- Un jeton Expo connu d'un tiers peut être rattaché à son compte : le propriétaire ne reçoit
  alors plus ses alertes. Le risque est faible, car les jetons ne sont pas publics, et la
  reconnexion du propriétaire récupère l'appareil.
- La préparation relit les 6 dernières heures du journal (filtre sur `created_at`, sans
  index). C'est négligeable au volume de la bêta ; un index ou un curseur sur `seq` suivra si
  le journal grossit.

Variables : `NOTIFICATIONS_ENABLED`, `EXPO_ACCESS_TOKEN` (facultatif).
