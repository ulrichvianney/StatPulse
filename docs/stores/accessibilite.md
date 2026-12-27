# Revue d'accessibilité de l'app mobile

Revue demandée à l'étape 4 de la phase 6 (issue #77) : lecteurs d'écran (TalkBack, VoiceOver) et
tailles de texte maximales, avec corrections. Ce document décrit la méthode, les constats, les
corrections et ce qui reste à vérifier sur de vrais appareils.

## Méthode

- **Appareil** : émulateur Android 13 (API 33), app de développement, API locale en mode démo sur
  des données synthétiques. Écrans parcourus : Matchs (liste et cartes), fiche match (onglets
  Probabilités, Pourquoi, Absences), Track record (réel et backtest), Compte (sans compte et
  connecté), VIP, bandeau démo, barre d'onglets.
- **Lecteur d'écran Android** : l'image de l'émulateur ne contient pas TalkBack. L'arbre
  d'accessibilité vu par TalkBack est relevé avec `uiautomator dump` : libellé (`content-desc`),
  éléments focalisables, ordre de lecture. La variante `--compressed`, qui ne garde que les nœuds
  importants pour l'accessibilité, vérifie que les éléments décoratifs sont bien ignorés.
- **Tailles de texte** : réglage système `font_scale` à 1,0, 1,15, 1,3 et 2,0 sur l'émulateur,
  avec captures à chaque palier. Android transmet le palier 1,3 (le plus grand des réglages
  d'Android 13) en float, 1,2999999523… : le seuil d'empilement garde donc une marge, et les tests
  utilisent cette valeur.
- **Petit écran** : largeur de 360 dp simulée sur l'émulateur avec `wm density 480` (densité
  physique 420), à ×1,0, pour la fiche match (forme sur une rangée).
- **VoiceOver (iOS)** : les régions « live » n'existent que sur Android. Les messages d'état sont
  donc aussi annoncés avec `AccessibilityInfo.announceForAccessibility`. C'est vérifié par des
  tests Jest, qui tournent avec le préréglage iOS.

## Constats et corrections

| Écran | Constat | Correction |
|---|---|---|
| Cartes de match | Chaque carte comptait plusieurs arrêts : la barre de probabilités à part, les noms d'équipes lus deux fois. Le score se lisait « 2 tiret 1 ». | Un seul arrêt par carte, lu en phrase : compétition et heure, accès, « Arsenal contre Chelsea » ou « Score final : Arsenal 2, Chelsea 1 », probabilités ou mention VIP, confiance. La barre est décorative. |
| Cartes de match | Noms d'équipes et compétition tronqués quand le texte est agrandi. | Plus de troncature : les noms passent à la ligne. |
| Fiche match, en-tête | Les initiales décoratives (« ARS ») étaient lues. Le score passait sur deux lignes à ×2. Les pastilles de forme débordaient à ×2, et la forme se lisait sans le nom de l'équipe. | Initiales masquées aux lecteurs d'écran. Score sur une ligne, réduit si besoin. Forme lue « Arsenal, forme récente : victoire, nul… » ; les cinq pastilles tiennent sur une rangée dès 360 dp à taille normale (×1), lettres plafonnées à ×1,5. Score le plus probable lu en phrase. |
| Onglets segmentés (fiche match, connexion, Track record) | Libellés coupés au milieu du mot (« Probabili/ties », « Absence/s ») ; « Créer un compte » touchait le bord. | À partir de ×1,3, les onglets s'empilent. En dessous, un libellé trop long est réduit pour tenir sur une ligne : sur un écran de 360 dp, « Backtest du prototype » l'est un peu dès ×1. Le choix « Créer un compte / Se connecter » et celui « En conditions réelles / Backtest du prototype » utilisent le même composant. |
| Onglet Pourquoi | Chaque facteur se lisait en deux morceaux (« −9 », puis le libellé). | Une phrase par facteur et par joueur : « Force à domicile, +6 points ». « Point » est au singulier sous 2 en français (« −0,4 point »), pour 1 seulement en anglais. |
| Onglet Absences | Chaque joueur se lisait en trois morceaux. | Une phrase par joueur : « B. Saka, Absent, Injury, −0,4 point ». Le motif est transmis tel que le fournit le fournisseur de données. |
| Track record, calibration | À ×2, les colonnes étroites coupaient « issues » et « 20 % » au milieu. | À partir de ×1,3, la tranche, le nombre d'issues et le taux passent sur une ligne, au-dessus de la barre. Le taux n'a plus de largeur fixe. |
| Compte, jeu responsable | « Notifications par jour » était coupé au milieu du mot, et « 30 jours » touchait le bord de sa pastille. | À partir de ×1,3, le réglage passe sous son libellé et les durées de pause s'empilent. Sur un petit écran à taille normale (moins d'environ 388 pt, donc 360 dp et 375 pt), les boutons − et + passent sous le libellé plutôt que de l'écraser. |
| Compte, boutons | Pendant l'envoi, TalkBack n'annonçait que « occupé ». | Libellé explicite sur chaque bouton (« Se connecter », etc.), état occupé conservé. Libellés explicites aussi sur « Mot de passe oublié », l'achat et la restauration VIP, « Suivre ce match ». |
| Compte, interrupteurs | La description n'était pas liée à l'interrupteur. | Un seul arrêt par interrupteur : libellé, puis description lue comme indication (`accessibilityHint`). Le texte visible est masqué aux lecteurs d'écran, pour ne pas être lu deux fois. |
| Messages d'état | Erreurs et confirmations non annoncées sous iOS ; avertissement des notifications et pause choisie muets ; une même erreur répétée n'était pas relue ; la perte de connexion était annoncée par chaque écran ouvert. | Composant `LiveText` et crochet `useAnnounce` : région live sous Android, annonce sous iOS. Le plafond et la pause réglés sont annoncés après le réglage, jamais à l'ouverture de l'écran. `useLiveMessage` fait relire une erreur identique (deux envois refusés) ; un message qui en remplace un autre garde son conteneur et n'en change que le texte. La perte de connexion n'est annoncée qu'une fois, quel que soit le nombre d'écrans ouverts. |
| Barre d'onglets | À ×2 sous Android, libellés tronqués (« Track reco… ») et collés à la barre de gestes. Sous iOS, notre libellé privait VoiceOver de « onglet, 1 sur 3 », que la barre ne compose qu'en anglais et pour un libellé texte. | Android : libellés grossis jusqu'à ×1,3, entiers. iOS : taille fixe comme la barre native, avec la loupe du système (Large Content Viewer) à l'appui long ; VoiceOver lit « Matchs, onglet 1 sur 3, bouton », traduit (la barre d'iOS donne le rôle de bouton). La loupe ne s'ouvre qu'avec les tailles de texte d'accessibilité activées. |
| Bandeau démo | Date simulée tronquée. | Le texte passe à la ligne, jamais tronqué. |
| Titre (anglais) | « Today's matches » s'affichait aussi les autres jours. | « Matches of the day ». |

Règles retenues pour la suite du développement :

- un arrêt par information, lu en phrase ; les éléments décoratifs sont masqués ;
- pas de `numberOfLines` sur un texte de contenu, sauf un texte court réduit pour tenir sur une
  ligne (`adjustsFontSizeToFit`) : score de l'en-tête, onglets côte à côte ;
- un réglage côte à côte s'empile à partir de `STACK_FONT_SCALE` (×1,3), lu avec `useLargeText` ;
- un bouton occupé garde son libellé ;
- un message d'état passe par `LiveText` ou `useAnnounce`, et par `useLiveMessage` s'il peut se
  répéter à l'identique.

## Tests automatisés

Les tests Jest de l'app vérifient :

- le libellé d'une carte (match à venir, match terminé réservé au VIP) et l'absence de la barre dans l'arbre d'accessibilité ;
- sur la fiche match, les initiales masquées, et les libellés de la forme, du score probable, des facteurs et des absences ;
- les onglets segmentés côte à côte à ×1 et empilés au palier 1,3 tel qu'Android le transmet ;
- la calibration en ligne à ×1 et empilée à ×2, avec le même libellé lu (vérifié à ×2) ;
- la barre d'onglets : taille fixe sous iOS, grossie et plafonnée sous Android ;
- le bandeau démo jamais tronqué ;
- les annonces à VoiceOver : une seule par message, aucune sous Android (région live), erreur
  identique relue, perte de connexion annoncée une fois ;
- le Compte : un arrêt par interrupteur, avertissement des notifications lu et relu, plafond et
  pause annoncés après un réglage et pas à l'ouverture.

## Reste à vérifier sur appareils réels

- **TalkBack réel** sur un téléphone Android : ordre de lecture, gestes, onglets empilés. L'émulateur n'en fournit que l'arbre. En priorité, les messages qui apparaissent (erreurs, confirmations) : TalkBack lit sûrement le changement d'une région live, moins sûrement son apparition. C'est déjà le cas d'un message qui en remplace un autre ; si un message n'est pas lu à son apparition, garder son conteneur affiché et ne changer que le texte.
- **VoiceOver et tailles de texte d'accessibilité iOS** (jusqu'à environ ×3) sur iPhone, avec le client de développement iPhone (#80), dont la lecture des onglets du bas (« Matchs, onglet 1 sur 3, bouton ») et la loupe à l'appui long.
- **Contrastes** : non mesurés dans cette revue. À contrôler sur les textes atténués (`text-faint`) et les tranches de calibration estompées.
- **Hors accessibilité, relevé en passant** :
  - les libellés « {n} issues », « {n} matchs »… n'ont pas de singulier (« 1 issues ») ;
  - l'en-tête « Matchs du jour » occupe trois lignes à ×2. Il sera repris avec la barre des jours (#85).
