# Liste de contrôle VoiceOver (iPhone)

Passage à faire sur un iPhone dès que l'adhésion Apple Developer est renouvelée
(`docs/mobile-build.md`, section « iPhone, après le renouvellement de l'adhésion Apple »). Il
complète le passage TalkBack fait sur l'émulateur (`accessibilite.md`). Les phrases attendues
viennent des textes de l'app (`apps/mobile/src/lib/messages.ts`) ; les exemples d'équipes, de
chiffres et de dates sont à remplacer par ceux de l'écran.

## Préparation

- **Build** : la build TestFlight (variante production). La build `preview` convient pour tout
  sauf le VIP et les achats : sans clé RevenueCat iOS, elle affiche « Les abonnements ne sont pas
  encore disponibles… ». Le client de développement ajoute son menu de développement.
- **Compte** : un compte de test, jamais un compte réel de bêta-testeur ; un second compte VIP
  (achat en bac à sable) pour les écrans réservés.
- **VoiceOver** : Réglages > Accessibilité > VoiceOver. Raccourci conseillé : Réglages >
  Accessibilité > Raccourci d'accessibilité > VoiceOver (triple clic sur le bouton latéral).
- **Gestes** : balayer à droite ou à gauche (élément suivant ou précédent), toucher deux fois
  (activer), balayer à trois doigts (faire défiler), « Z » à deux doigts (retour), rotor (tourner
  deux doigts) sur « Titres » pour sauter de titre en titre.
- **Langues** : un passage complet avec l'iPhone en français, puis les écrans Matchs, fiche match
  et Compte avec l'iPhone en anglais. Dans chaque cas, vérifier que l'app en français est lue avec
  la voix française (et l'inverse).
- **Tailles de texte** : Réglages > Accessibilité > Affichage et taille du texte > Police plus
  grande, « Tailles plus grandes » activé, curseur au maximum (environ ×3), puis au palier
  intermédiaire.

Chaque point se coche, ou se note avec la phrase réellement prononcée.

## Écrans

### Accueil (premier lancement)

- [ ] « Comprendre chaque match » lu comme titre, puis le texte, puis « Étape 1 sur 3 ».
- [ ] Boutons « Passer », « Suivant », puis « Commencer » sur la dernière page.

### Barre d'onglets

- [ ] « Matchs, onglet 1 sur 3, bouton », « Track record, onglet 2 sur 3, bouton », « Compte,
      onglet 3 sur 3, bouton » ; l'onglet ouvert est annoncé « sélectionné ».
- [ ] Avec les tailles d'accessibilité : la barre garde sa taille, et un appui long sur un onglet
      ouvre la loupe du système avec son libellé.

### Bandeau de démonstration (serveur en démonstration seulement)

- [ ] Un seul arrêt : « Mode démonstration. Date simulée : 19 janv. 2025, 09:00 ».
- [ ] Jamais tronqué, même à la taille maximale.

### Matchs

- [ ] « Matchs du jour » lu comme titre.
- [ ] Barre des jours : un arrêt par jour, lu en entier (« Aujourd'hui, mercredi 31 décembre »,
      « Demain, jeudi 1 janvier », « Samedi 3 janvier »), avec le rôle onglet, le jour choisi
      annoncé sélectionné ; « Choisir une date dans le calendrier » ; « Revenir à aujourd'hui »
      quand un autre jour est affiché.
- [ ] Filtre : « Tous » et chaque compétition, la choisie annoncée sélectionnée. Le libellé
      « Filtrer par compétition » est posé sur la liste défilante : noter s'il est lu.
- [ ] Carte d'un match à venir : **un seul arrêt**, lu en phrase, morceaux séparés par une
      pause : « Premier League, 21:00 », « Analyse gratuite » (ou « VIP »), « Arsenal contre
      Chelsea », « Arsenal 45 %, nul 27 %, Chelsea 28 % », « Confiance moyenne », puis
      l'indication « Ouvrir la fiche du match ». La barre colorée n'est pas lue.
- [ ] Carte réservée au VIP (sans compte VIP) : « Probabilités réservées aux abonnés VIP »,
      aucune probabilité lue.
- [ ] Carte d'un match terminé : « Score final : Arsenal 2, Chelsea 1 », sans « tiret ».
- [ ] Jour sans match : « Pas de match pour ce jour. »
- [ ] Mode avion puis retour sur l'onglet : « Hors ligne : dernières données enregistrées. »
      annoncé **une seule fois**, même avec plusieurs écrans ouverts.

### Calendrier

- [ ] « Mois précédent », « Mois suivant », « Fermer ».
- [ ] Chaque jour lu avec son nombre de matchs (« 1 match », « 3 matchs », « aucun match ») ;
      « Aujourd'hui » repérable.
- [ ] Choisir un jour ferme le calendrier et affiche ce jour dans la barre.

### Fiche match

- [ ] Initiales décoratives (« ARS ») **non lues**.
- [ ] Forme : « Arsenal, forme récente : victoire, nul, défaite… », pour chaque équipe.
- [ ] Onglets « Probabilités », « Pourquoi », « Absences », l'onglet ouvert annoncé sélectionné.
- [ ] Probabilités : « Score le plus probable : Arsenal 2, Chelsea 1, 12 % de chances » ;
      « Buts attendus, Arsenal 1,41, Chelsea 1,44 » ; plus de 2,5 buts et les deux équipes
      marquent lus avec leur pourcentage.
- [ ] Pourquoi : une phrase par facteur (« Force à domicile, +6 points » ; « +1 point » et
      « −0,4 point » au singulier).
- [ ] Absences : une phrase par joueur (« B. Saka, Absent, Blessure, −0,4 point ») ; « Aucun
      absent connu » sinon.
- [ ] Qualité des données : chaque note lue sans la puce « · ».
- [ ] Pied de page : « Pronostic enregistré le …, avant le coup d'envoi · empreinte … ».
- [ ] « Suivre ce match » sans compte : « Connectez-vous (onglet Compte) pour suivre un
      match. » annoncé une fois ; avec un compte, l'état devient « Match suivi ».
- [ ] Match réservé (sans VIP) : « Analyse réservée aux abonnés VIP », puis le bouton « Voir les
      formules VIP ».
- [ ] Taille maximale : score sur une ligne (réduit au besoin), pastilles de forme sur une
      rangée, onglets empilés, aucun texte coupé au milieu d'un mot.

### Track record

- [ ] « Track record » comme titre, puis l'introduction.
- [ ] Choix « En conditions réelles » / « Backtest du prototype », le choisi annoncé sélectionné.
- [ ] Chiffres lus avec leur légende (« Favori du modèle gagnant… », « Log loss 1N2, plus bas =
      meilleur »).
- [ ] Calibration : un arrêt par tranche, « Tranche 40-50 % : annoncé 45 %, observé 47 % », puis
      le nombre d'issues.
- [ ] Journal scellé : deux arrêts par jour, le texte (« 2025-01-18 · 11 lignes · … »), puis le
      lien « Voir le fichier publié », qui ouvre la page publiée.
- [ ] Taille maximale : tranches empilées au-dessus de leur barre, rien de tronqué.

### Compte, sans compte

- [ ] Choix « Créer un compte » / « Se connecter ».
- [ ] Champs lus **une fois**, avec leur libellé : « E-mail, champ de texte », « Mot de passe,
      champ de texte sécurisé » puis la consigne « 10 caractères au moins », « Date de naissance
      (JJ/MM/AAAA) ». Toucher le texte visible du libellé ne suffit pas : il faut toucher le champ.
- [ ] Pays lus par leur nom (« Côte d'Ivoire », « Sénégal », « Cameroun »), jamais lettre par
      lettre.
- [ ] Envoi avec un e-mail invalide : « Adresse e-mail invalide. » annoncé ; un second envoi
      identique relit le message.
- [ ] Bouton pendant l'envoi : garde son libellé (« Créer mon compte », « Se connecter ») et
      annonce l'état occupé.
- [ ] « Mot de passe oublié ? », puis le message de confirmation annoncé après l'envoi.
- [ ] « Continuer avec Apple », bouton (notre libellé, pas le bouton du système), et
      « Continuer avec Google », présent seulement si `EXPO_PUBLIC_GOOGLE_IOS_CLIENT_ID` est
      défini dans l'environnement EAS de la build.
- [ ] Première connexion Apple ou Google : « Encore une étape », champs date et pays, « Continuer ».

### Compte, connecté

- [ ] « Connecté : Apple » (compte Apple) ou « Connecté : adresse@exemple.fr » (compte e-mail),
      puis « Abonnement, Gratuit » ou « Abonnement, VIP jusqu'au … », et « Vos droits sont
      vérifiés par notre serveur. »
- [ ] Interrupteurs « Analyses du lendemain publiées » et « Analyse recalculée d'un match
      suivi » : un seul arrêt, état (activé ou désactivé), puis l'indication. Le nouvel état est
      annoncé après un double appui.
- [ ] Notifications refusées dans les réglages d'iOS : « Notifications refusées : autorisez-les
      dans les réglages du téléphone. » annoncé.
- [ ] Jeu responsable : « Notifications par jour, au plus : 3 par jour » ; « Moins de
      notifications » et « Plus de notifications » ; la nouvelle valeur annoncée **après** un
      réglage, jamais à l'ouverture de l'écran.
- [ ] Pause « 24 h », « 7 jours », « 30 jours » : après le choix, « Pause jusqu'au … : aucune
      notification. » annoncé.
- [ ] Aide : numéro lu en chiffres, « Ouvrir joueurs-info-service.fr ».
- [ ] « Donner un avis », « Se déconnecter », « Supprimer mon compte » ; la confirmation de
      suppression est lue (titre, texte, « Supprimer définitivement », « Annuler »).
- [ ] Taille maximale : réglages empilés sous leur libellé, boutons − et + sous le libellé.

### Donner un avis

- [ ] Champ du message et compteur lu « 12 sur 2000 caractères ». Le libellé visible « Votre
      message » n'est pas masqué : noter s'il est lu deux fois (texte, puis champ).
- [ ] « Joindre une capture d'écran » ouvre le sélecteur de photos du système, lisible par
      VoiceOver ; « Capture jointe », « Choisir une autre capture », « Retirer la capture ».
- [ ] Accord « J'accepte d'envoyer cette capture à l'équipe StatPulse », avec son indication.
- [ ] Erreurs annoncées (« Écrivez un message avant d'envoyer. ») ; « Merci ! Votre avis a bien
      été envoyé. » annoncé après l'envoi.

### VIP

- [ ] « Toute l'analyse, sur chaque match » comme titre, puis « 5 championnats, Ligue des
      champions et Ligue Europa. » ; chaque avantage en deux arrêts (titre, puis détail).
- [ ] Chaque formule lue dans l'ordre de ses textes : « Mensuel, Sans engagement, 4,99 € / mois »
      (prix tel que le store l'affiche) ; noter comment l'état choisi est annoncé
      (« sélectionné » ou « coché »).
- [ ] « Continuer · Mensuel », puis la feuille d'achat d'Apple, lisible par VoiceOver.
- [ ] Après l'achat : « Votre abonnement VIP est actif. » s'affiche (texte simple, noter s'il
      est annoncé) ; « Achat enregistré. Vérification de l'abonnement par notre serveur… »
      seulement si le serveur tarde.
- [ ] « Restaurer mes achats », présent seulement sur un compte sans VIP : « Achats
      restaurés. », « Abonnement retrouvé. Vérification par notre serveur en cours… » ou
      « Aucun abonnement actif à restaurer. »
- [ ] Texte légal lu en entier, liens « Conditions d'utilisation » et « Confidentialité ».

### Pages d'information (Méthodologie, Conditions, Confidentialité, Mentions légales)

- [ ] Titre lu comme titre, texte en paragraphes, « Retour » ou « Z » à deux doigts pour revenir.

## Compromis déjà connus (à ne pas relever comme nouveaux)

- Après un chargement, le focus revient en haut de l'écran.
- Sous TalkBack, « Devenir VIP » est annoncé comme un lien (sous iOS, il a le rôle bouton : noter
  la phrase réelle) ; les titres d'équipe des absences et « Résultat du match » ne sont pas des
  titres.
- Un pays est lu par son nom mais affiché par son code (« SN »).
- Sous iOS, un choix de pays n'expose plus son code aux parcours Maestro (`country-SN`).

## Après le passage

Reporter le résultat dans `accessibilite.md` (section « Reste à vérifier sur appareils réels »),
ouvrir une issue par écart, et corriger avant la bêta ce qui empêche un parcours : création de
compte, lecture d'un match, achat, réglage des limites.
