// Textes du site public, en français et en anglais (règle 9). L'anglais a exactement la même
// forme que le français (vérifié par le typage et par un test). Règles de contenu (DESIGN.md) :
// aucun vocabulaire de pari, aucune promesse de résultat ; « informatif, sans garantie » et 18+.

const fr = {
  meta: {
    siteName: "StatPulse",
    defaultTitle: "StatPulse — comprendre chaque match de football",
    description:
      "Probabilités expliquées et historique vérifiable pour 7 compétitions européennes. Informatif, sans garantie, réservé aux 18 ans et plus.",
  },
  nav: {
    home: "Accueil",
    trackRecord: "Track record",
    verify: "Vérifier le journal",
    methodology: "Méthodologie",
    competitions: "Compétitions",
    switchLanguage: "English",
    switchLanguageLabel: "Read this page in English",
    skip: "Aller au contenu",
    menu: "Navigation principale",
  },
  demo: "Démo · données rejouées · {date}",
  footer: {
    adults: "Réservé aux 18 ans et plus.",
    informative:
      "StatPulse publie des estimations statistiques à titre informatif, sans garantie. Ce n'est pas un conseil.",
    legal: "Informations et assistance",
    notice: "Mentions légales",
    privacy: "Confidentialité",
    terms: "Conditions d'utilisation",
    responsible: "Jeu responsable",
    deletion: "Supprimer mon compte",
    support: "Assistance",
    cookies: "Aucun cookie de mesure d'audience.",
  },
  common: {
    unavailable: "Données momentanément indisponibles. Réessayez dans quelques minutes.",
    loading: "Chargement…",
  },
  confidence: { high: "Confiance élevée", medium: "Confiance moyenne", low: "Confiance faible" },
  outcomes: { home: "Domicile", draw: "Nul", away: "Extérieur" },
  home: {
    title: "Comprendre chaque match",
    lead: "Des probabilités expliquées, bien calibrées et vérifiables, pour la Premier League, la Liga, la Serie A, la Bundesliga, la Ligue 1, la Ligue des champions et la Ligue Europa.",
    whatTitle: "Ce qu'est StatPulse",
    what: [
      {
        title: "Des probabilités, pas des certitudes",
        body: "Victoire, nul, plus de 2,5 buts, les deux équipes marquent et score le plus probable : chaque issue reçoit une probabilité, mise à jour jusqu'à 45 minutes avant le coup d'envoi.",
      },
      {
        title: "Le pourquoi de chaque analyse",
        body: "Forme récente, absences pondérées par l'importance des joueurs, calendrier : les facteurs qui font pencher la balance sont affichés avec leur poids.",
      },
      {
        title: "Un historique vérifiable",
        body: "Chaque analyse est inscrite avant le match dans un journal scellé chaque jour. N'importe qui peut vérifier qu'aucune n'a été modifiée après coup.",
      },
    ],
    notTitle: "Ce que StatPulse n'est pas",
    not: [
      "Ni un conseil, ni une incitation à jouer.",
      "Aucune promesse de résultat : le marché reste plus précis que notre modèle, et nous le publions.",
      "Aucun lien, logo ni offre promotionnelle d'opérateur de jeu.",
    ],
    previewTitle: "Aperçu de l'app",
    previewNote: "Exemple d'analyse, avec des équipes et des chiffres fictifs.",
    previewCompetition: "Championnat · 21:00",
    previewHome: "Équipe A",
    previewAway: "Équipe B",
    previewFactors: ["Forme récente favorable à l'Équipe A", "Deux titulaires absents côté Équipe B"],
    storesTitle: "Télécharger l'app",
    appStore: "App Store [À VENIR]",
    googlePlay: "Google Play [À VENIR]",
    storesNote: "L'app n'est pas encore publiée.",
    trackCta: "Voir le track record",
    verifyCta: "Vérifier le journal",
  },
  track: {
    title: "Track record",
    lead: "Deux vues à ne jamais confondre : les analyses publiées avant les matchs puis réglées, et le backtest du prototype sur des saisons passées.",
    liveTitle: "En conditions réelles",
    liveLead: "Analyses inscrites dans le journal avant le coup d'envoi, puis réglées après le match.",
    notEnough:
      "Pas encore assez de matchs réglés pour des chiffres significatifs : {settled} sur {min}. Les chiffres ci-dessous sont provisoires.",
    empty: "Aucune analyse réglée pour l'instant.",
    settled: "{n} matchs réglés",
    replays: "{n} rejeux exclus (matchs passés recalculés, jamais comptés).",
    backtestTitle: "Backtest du prototype",
    backtestBadge: "Backtest",
    backtestLead:
      "Résultats du prototype sur les saisons {period}, {n} matchs coupes d'Europe comprises. Calculé sur des saisons passées, pas sur des analyses publiées à l'avance.",
    methodNote:
      "Validation glissante : modèle réentraîné chaque lundi, sans aucune donnée postérieure au réentraînement ; réglages choisis sur une saison antérieure, exclue de la mesure.",
    // notes du fichier de référence, reformulées sans chiffre (même ordre, même nombre) : la
    // troisième emploie « gain », refusé par la liste des mots interdits du site
    notes: [
      "Les coupes d'Europe ne sont pas comparées au marché : la source n'a pas de données de marché pour elles.",
      "Pour une partie des matchs récents, la référence de marché est une moyenne de plusieurs sources.",
      "La prise en compte des absences n'améliore pas la précision de façon significative, et n'ajoute pas d'information une fois connues les probabilités du marché avant le match : elle sert aux explications.",
    ],
    favourite: "Favori du modèle gagnant",
    favouriteNote: "sur les 3 issues possibles",
    highConfidence: "Quand le favori est à {p} ou plus",
    highConfidenceNote: "de réussite, {n} matchs",
    logLoss: "Log loss 1N2",
    logLossNote: "plus bas = meilleur",
    calibrationTitle: "Calibration : annoncé et observé",
    calibrationLead: "Quand le modèle annonce 30 %, l'issue doit se produire environ 3 fois sur 10.",
    calibrationGap: "Écart moyen : {gap} point.",
    calibrationHead: ["Tranche annoncée", "Annoncé (moyenne)", "Observé", "Issues"],
    calibrationLow: "Tranches en retrait : moins de {min} issues, trop peu pour conclure.",
    byCompetition: "Par compétition",
    competitionHead: ["Compétition", "Matchs", "Favori gagnant", "Log loss", "Marché (clôture)"],
    marketTitle: "Face au marché",
    marketBody:
      "Sur les {n} matchs de championnat dont le prix de marché est connu, les prix du marché à la clôture restent plus précis que notre modèle : log loss {marketLoss} contre {modelLoss}, favori gagnant dans {market} des cas contre {model} pour le nôtre. Nous le publions parce qu'un track record honnête va dans les deux sens.",
    marketCups: "Les coupes d'Europe n'ont pas de prix de marché dans la source : pas de comparaison pour elles.",
    notesTitle: "Notes du backtest",
    sealedLink: "Les analyses réelles sont scellées chaque jour : voir comment les vérifier.",
  },
  methodology: {
    title: "Méthodologie",
    lead: "Comment StatPulse estime les probabilités d'un match, et ce que ces probabilités veulent dire.",
    sections: [
      {
        title: "Le modèle en langage simple",
        body: [
          "Chaque équipe reçoit une force offensive et défensive, estimée à partir des buts et des tirs cadrés de ses matchs passés, les plus récents comptant davantage.",
          "Ces forces sont combinées à un classement de type Elo, qui suit la valeur des équipes au fil des résultats. Le mélange est recalibré pour que les probabilités annoncées correspondent aux fréquences observées.",
          "De ces estimations, on tire la probabilité de chaque score, puis celles de la victoire, du nul, de plus de 2,5 buts et des deux équipes qui marquent.",
        ],
      },
      {
        title: "Ce que signifie une probabilité",
        body: [
          "Une probabilité de 60 % ne veut pas dire que l'issue arrivera : elle doit se produire environ 6 fois sur 10 sur un grand nombre de matchs comparables. L'issue la moins probable arrive souvent.",
          "La calibration, publiée sur le track record, montre si nos probabilités tiennent cette promesse.",
        ],
      },
      {
        title: "Les limites, sans détour",
        body: [
          "Le marché reste plus précis que notre modèle. Combiné aux prix d'ouverture du marché, notre modèle n'apporte pas d'information supplémentaire.",
          "Les absences servent surtout à expliquer : pondérées par l'importance des joueurs la saison précédente, elles n'améliorent pas la précision de façon significative.",
          "Les données d'un match peuvent être incomplètes (compositions tardives, absences non confirmées) : chaque analyse indique la qualité des données utilisées.",
        ],
      },
      {
        title: "Un journal qu'on ne peut pas réécrire",
        body: [
          "Chaque analyse est inscrite avant le coup d'envoi dans un journal en ajout seul : chaque ligne contient l'empreinte (sha256) de la précédente. Une correction ajoute une ligne motivée, elle n'efface jamais.",
          "L'empreinte de chaque jour est publiée hors de nos serveurs, dans un dépôt public.",
        ],
      },
    ],
  },
  competitions: {
    title: "Compétitions",
    lead: "Les 7 compétitions analysées par StatPulse.",
    upcoming: "Matchs à venir",
    upcomingEmpty: "Aucun match programmé dans les 7 prochains jours.",
    upcomingNote:
      "Analyse gratuite pour les 2 premiers matchs de chaque jour ; les autres sont réservées aux abonnés, dans l'app.",
    free: "Analyse gratuite",
    vip: "Voir dans l'app",
    pending: "Analyse publiée la veille du match",
    methodTitle: "Méthode",
    methodBody:
      "Mêmes règles pour toutes les compétitions : forces offensives et défensives tirées des buts et des tirs cadrés, classement Elo, recalibration. Les coupes d'Europe mêlent des équipes de championnats différents : leur incertitude est plus grande.",
    methodLink: "Lire la méthodologie",
    trackTitle: "Track record de la compétition",
    liveLine: "En conditions réelles : {n} matchs réglés, favori gagnant dans {rate} des cas.",
    liveNone: "En conditions réelles : aucun match réglé pour l'instant.",
    backtestLine: "Backtest du prototype : {n} matchs, favori gagnant dans {rate} des cas, log loss {loss}.",
    marketLine: "Marché à la clôture sur les mêmes matchs : log loss {loss} (plus bas = meilleur).",
    noMarket: "Pas de prix de marché dans la source pour cette compétition.",
    vs: "contre",
  },
  legal: {
    draft: "Texte juridique à compléter avant publication.",
    notice: {
      title: "Mentions légales",
      sections: [
        { title: "Éditeur", body: ["Raison sociale, adresse, numéro d'immatriculation : [À COMPLÉTER].", "Directeur de la publication : [À COMPLÉTER]."] },
        { title: "Hébergement", body: ["Hébergeur, adresse : [À COMPLÉTER]."] },
        { title: "Contact", body: ["Adresse de contact : [À COMPLÉTER]."] },
      ],
    },
    privacy: {
      title: "Politique de confidentialité",
      sections: [
        { title: "Données collectées", body: ["Compte : adresse e-mail, pays, confirmation de majorité (la date de naissance n'est pas conservée). Compte Apple ou Google : une empreinte chiffrée de l'adresse vérifiée par le fournisseur, jamais l'adresse elle-même, pour permettre la suppression du compte depuis ce site. Préférences de notification et matchs suivis. Abonnement : statut fourni par le magasin d'applications via RevenueCat. Avis envoyés depuis l'app : message, version de l'app et système (iOS ou Android) ; capture d'écran seulement si vous la joignez et acceptez de l'envoyer, enregistrée sans ses métadonnées (position, appareil). Les avis sont supprimés, capture comprise, 12 mois après leur réception, ou avec le compte s'il est supprimé avant. [À COMPLÉTER]"] },
        { title: "Mesure d'audience", body: ["Ce site ne dépose aucun cookie de mesure d'audience. Si une mesure est ajoutée, elle ne fonctionnera qu'après votre consentement, et la refuser sera aussi simple que l'accepter."] },
        { title: "Durées de conservation et droits", body: ["Avis envoyés depuis l'app : 12 mois après leur réception ; la suppression a lieu chaque nuit, et les sauvegardes chiffrées en gardent une copie environ 30 jours. Autres durées, base légale, droits d'accès, de rectification et d'effacement, réclamation auprès de l'autorité de contrôle : [À COMPLÉTER]."] },
      ],
    },
    terms: {
      title: "Conditions d'utilisation",
      sections: [
        { title: "Objet", body: ["StatPulse fournit des analyses statistiques de matchs de football à titre informatif, sans garantie. Elles ne constituent pas un conseil. [À COMPLÉTER]"] },
        { title: "Accès", body: ["Service réservé aux personnes majeures (18 ans et plus). [À COMPLÉTER]"] },
        { title: "Abonnement", body: ["Conditions d'abonnement, de renouvellement et de résiliation via les magasins d'applications : [À COMPLÉTER]."] },
      ],
    },
    countries: {
      versions: "Autres versions",
      general: "Version générale",
      section: "Dispositions propres au pays : {country}",
      byCountry: {
        CI: {
          name: "Côte d'Ivoire",
          notice: ["Mentions propres au pays (représentant local, enregistrement) : [À COMPLÉTER]."],
          privacy: ["Loi applicable, autorité de protection des données, formalités préalables, transferts hors du pays et réclamation : [À COMPLÉTER]."],
          terms: ["Droit applicable, juridiction compétente, prix et moyens de paiement locaux : [À COMPLÉTER]."],
        },
        SN: {
          name: "Sénégal",
          notice: ["Mentions propres au pays (représentant local, enregistrement) : [À COMPLÉTER]."],
          privacy: ["Loi applicable, autorité de protection des données, formalités préalables, transferts hors du pays et réclamation : [À COMPLÉTER]."],
          terms: ["Droit applicable, juridiction compétente, prix et moyens de paiement locaux : [À COMPLÉTER]."],
        },
        CM: {
          name: "Cameroun",
          notice: ["Mentions propres au pays (représentant local, enregistrement) : [À COMPLÉTER]."],
          privacy: ["Loi applicable, autorité de protection des données, formalités préalables, transferts hors du pays et réclamation : [À COMPLÉTER]."],
          terms: ["Droit applicable, juridiction compétente, prix et moyens de paiement locaux : [À COMPLÉTER]."],
        },
      },
    },
  },
  responsible: {
    title: "Jeu responsable",
    lead: "StatPulse est un outil d'analyse. Les jeux d'argent comportent des risques : endettement, isolement, dépendance.",
    sections: [
      { title: "Repères", body: ["Fixez-vous des limites de temps et d'argent, et tenez-vous-y.", "Ne cherchez jamais à « vous refaire » après une perte.", "Aucune analyse statistique ne garantit un résultat."] },
      { title: "Dans l'app", body: ["Limitez le nombre de notifications par jour et mettez l'app en pause pour la durée de votre choix (Compte > Jeu responsable). Ces limites sont appliquées par nos serveurs."] },
      { title: "Se faire aider", body: ["Numéros et sites d'aide : [À COMPLÉTER selon le pays].", "France : [À COMPLÉTER] · Belgique : [À COMPLÉTER] · Suisse : [À COMPLÉTER] · Canada : [À COMPLÉTER]."] },
    ],
  },
  support: {
    title: "Assistance",
    lead: "Une question sur l'app, votre compte ou votre abonnement ? Voici les réponses aux demandes les plus fréquentes, et comment nous écrire.",
    contactTitle: "Nous écrire",
    contact: "Écrivez-nous à {email}. Nous répondons en français et en anglais.",
    contactPending: "L'adresse de contact sera publiée ici à l'ouverture du service. D'ici là, utilisez « Donner un avis » dans l'app, une fois connecté.",
    sections: [
      { title: "Donner un avis depuis l'app", body: ["Connecté à votre compte, onglet Compte, puis « Donner un avis ». Votre message nous parvient avec la version de l'app et le type de téléphone (iOS ou Android). Vous pouvez y joindre une capture d'écran si vous le souhaitez."] },
      {
        title: "Abonnement VIP",
        body: [
          "L'abonnement est payé et géré dans le magasin d'applications. Pour le résilier ou changer de formule : sur iPhone, Réglages, votre nom, puis Abonnements ; sur Android, Google Play, votre profil, Paiements et abonnements, puis Abonnements.",
          "Après une résiliation, l'accès VIP reste ouvert jusqu'à la fin de la période déjà payée.",
          "Nouveau téléphone ou app réinstallée : connectez-vous à votre compte StatPulse, puis touchez « Restaurer mes achats » sur l'écran VIP. L'accès VIP est lié à votre compte StatPulse et vérifié par nos serveurs.",
        ],
      },
      { title: "Mot de passe oublié", body: ["Onglet Compte, « Se connecter » : saisissez votre adresse e-mail, puis touchez « Mot de passe oublié ? ». Vous recevez par e-mail un lien pour choisir un nouveau mot de passe. Pour un compte créé avec Apple ou Google, connectez-vous avec Apple ou Google : il n'y a pas de mot de passe StatPulse."] },
      { title: "Supprimer votre compte", body: ["Depuis l'app (onglet Compte, « Supprimer mon compte ») ou sans l'app, sur la page dédiée. Supprimer le compte n'arrête pas un abonnement en cours : résiliez-le aussi dans le magasin d'applications."] },
    ],
    linksTitle: "À lire aussi",
  },
  deletion: {
    title: "Supprimer votre compte",
    lead: "Vous pouvez supprimer votre compte StatPulse et les données associées, avec ou sans l'app.",
    webTitle: "Sans l'app",
    webBody: [
      "Tapez l'adresse e-mail de votre compte. Pour un compte créé avec Apple ou Google, tapez l'adresse de ce compte Apple ou Google.",
      "Vous recevez un lien valable un temps limité : ouvrez-le, puis confirmez sur la page. Ouvrir le lien ne supprime rien.",
    ],
    confirmTitle: "Confirmer la suppression",
    confirmLead: "La suppression est immédiate et définitive : votre compte et ses données personnelles sont effacés.",
    sections: [
      { title: "Depuis l'app", body: ["Ouvrez l'onglet Compte, puis « Supprimer mon compte » et confirmez. La suppression est immédiate."] },
      { title: "Ce qui est supprimé", body: ["Votre compte, vos préférences de notification, vos appareils, vos matchs suivis et vos limites de jeu responsable.", "Les analyses du journal public ne contiennent aucune donnée personnelle et restent publiées.", "Un abonnement en cours se résilie dans le magasin d'applications (App Store ou Google Play) : supprimer le compte ne l'arrête pas."] },
    ],
  },
  verify: {
    title: "Vérifier le journal",
    lead: "Chaque analyse est inscrite avant le match dans un journal en ajout seul, scellé chaque jour par une empreinte. Vous pouvez recalculer la chaîne vous-même ; comparée au dépôt public, elle montre qu'aucun jour publié n'a été modifié depuis.",
    principleTitle: "Le principe",
    principle:
      "Empreinte d'une ligne = sha256(JSON canonique de la ligne + empreinte de la ligne précédente). Modifier, supprimer ou réordonner une seule ligne change toutes les empreintes suivantes, donc l'empreinte de clôture du jour.",
    daysTitle: "Jours scellés",
    daysHead: ["Jour (UTC)", "Lignes", "Empreinte de clôture", "Copie publique"],
    published: "Fichier publié",
    pending: "Publication en attente",
    entries: "lignes (JSON)",
    entriesLabel: "Lignes du {day} au format JSON",
    demoChain: "Chaîne de démonstration : elle n'est jamais publiée dans le dépôt public.",
    repository: "Dépôt public des empreintes",
    noDays: "Aucun jour scellé pour l'instant.",
    howTitle: "Comment vérifier",
    steps: [
      "Téléchargez le script de vérification : Python 3.8 ou plus, rien à installer, code lisible en une page.",
      "Lancez-le contre l'API publique : il télécharge les lignes des derniers jours scellés (jusqu'à 60), recalcule chaque empreinte et contrôle qu'elles s'enchaînent sans trou.",
      "Il lit aussi le fichier de chaque jour déjà publié dans le dépôt public (hors de notre base, jamais réécrit) et compare : c'est ce qui prouve qu'un jour n'a pas été modifié après sa publication, le lendemain vers 00:20 UTC. Sans cette copie, il ne prouve que la cohérence du journal.",
      "L'heure d'inscription de chaque ligne (created_at) se compare au coup d'envoi du match.",
    ],
    download: "Télécharger verify_ledger.py",
    commandLabel: "Exemples de commandes",
  },
  resetPassword: {
    title: "Nouveau mot de passe",
    lead: "Choisissez un nouveau mot de passe pour votre compte StatPulse. Tous vos appareils seront déconnectés.",
    requestLead: "Tapez l'adresse e-mail de votre compte : vous recevez un lien, valable un temps limité, pour choisir un nouveau mot de passe. Les comptes créés avec Apple ou Google n'ont pas de mot de passe StatPulse.",
  },
  emailLink: {
    emailLabel: "Adresse e-mail",
    send: "Recevoir le lien",
    sending: "Envoi…",
    sent: "Si un compte correspond à cette adresse, un e-mail vient d'être envoyé. Pensez à regarder dans les indésirables.",
    tooMany: "Trop de demandes. Réessayez dans une minute.",
    invalidEmail: "Adresse e-mail invalide.",
    failed: "Le service est momentanément indisponible. Réessayez dans quelques minutes.",
    missing: "Ce lien est incomplet. Ouvrez le lien reçu par e-mail, ou demandez-en un nouveau.",
    expired: "Ce lien est invalide, expiré ou déjà utilisé. Demandez-en un nouveau.",
    newLink: "Demander un nouveau lien",
    confirmDelete: "Supprimer définitivement mon compte",
    deleting: "Suppression…",
    deleted: "Votre compte a été supprimé. Un abonnement en cours se résilie dans l'App Store ou Google Play.",
    passwordLabel: "Nouveau mot de passe",
    confirmLabel: "Confirmer le mot de passe",
    passwordRule: "10 caractères au minimum.",
    mismatch: "Les deux mots de passe ne correspondent pas.",
    savePassword: "Enregistrer le mot de passe",
    saving: "Enregistrement…",
    passwordChanged: "Mot de passe modifié. Connectez-vous dans l'app avec le nouveau mot de passe.",
  },
  notFound: { title: "Page introuvable", body: "Cette page n'existe pas ou a été déplacée.", back: "Retour à l'accueil" },
};

type Shape<T> = T extends string
  ? string
  : T extends readonly (infer U)[]
    ? readonly Shape<U>[]
    : { readonly [K in keyof T]: Shape<T[K]> };

export type Messages = Shape<typeof fr>;

const en: Messages = {
  meta: {
    siteName: "StatPulse",
    defaultTitle: "StatPulse — understand every football match",
    description:
      "Explained probabilities and a verifiable record for 7 European competitions. Informative, no guarantee, adults (18+) only.",
  },
  nav: {
    home: "Home",
    trackRecord: "Track record",
    verify: "Verify the ledger",
    methodology: "Methodology",
    competitions: "Competitions",
    switchLanguage: "Français",
    switchLanguageLabel: "Lire cette page en français",
    skip: "Skip to content",
    menu: "Main navigation",
  },
  demo: "Demo · replayed data · {date}",
  footer: {
    adults: "Adults (18+) only.",
    informative: "StatPulse publishes statistical estimates for information only, with no guarantee. It is not advice.",
    legal: "Information and support",
    notice: "Legal notice",
    privacy: "Privacy",
    terms: "Terms of use",
    responsible: "Responsible gambling",
    deletion: "Delete my account",
    support: "Support",
    cookies: "No audience measurement cookies.",
  },
  common: {
    unavailable: "Data temporarily unavailable. Please try again in a few minutes.",
    loading: "Loading…",
  },
  confidence: { high: "High confidence", medium: "Medium confidence", low: "Low confidence" },
  outcomes: { home: "Home", draw: "Draw", away: "Away" },
  home: {
    title: "Understand every match",
    lead: "Explained, well-calibrated and verifiable probabilities for the Premier League, LaLiga, Serie A, Bundesliga, Ligue 1, Champions League and Europa League.",
    whatTitle: "What StatPulse is",
    what: [
      {
        title: "Probabilities, not certainties",
        body: "Win, draw, over 2.5 goals, both teams to score and most likely score: every outcome gets a probability, updated up to 45 minutes before kick-off.",
      },
      {
        title: "The why behind every analysis",
        body: "Recent form, absences weighted by player importance, schedule: the factors that tip the balance are shown with their weight.",
      },
      {
        title: "A verifiable record",
        body: "Every analysis is recorded before the match in a ledger sealed every day. Anyone can check that none was changed afterwards.",
      },
    ],
    notTitle: "What StatPulse is not",
    not: [
      "Neither advice nor an incentive to gamble.",
      "No promise of results: the market remains more accurate than our model, and we publish it.",
      "No link, logo or promotional offer from any gambling operator.",
    ],
    previewTitle: "App preview",
    previewNote: "Example analysis, with fictitious teams and figures.",
    previewCompetition: "League · 21:00",
    previewHome: "Team A",
    previewAway: "Team B",
    previewFactors: ["Recent form favours Team A", "Two starters missing for Team B"],
    storesTitle: "Get the app",
    appStore: "App Store [COMING SOON]",
    googlePlay: "Google Play [COMING SOON]",
    storesNote: "The app is not published yet.",
    trackCta: "See the track record",
    verifyCta: "Verify the ledger",
  },
  track: {
    title: "Track record",
    lead: "Two views that must never be confused: analyses published before matches then settled, and the prototype backtest on past seasons.",
    liveTitle: "Live",
    liveLead: "Analyses recorded in the ledger before kick-off, then settled after the match.",
    notEnough:
      "Not enough settled matches yet for meaningful figures: {settled} of {min}. The figures below are provisional.",
    empty: "No settled analysis yet.",
    settled: "{n} settled matches",
    replays: "{n} replays excluded (past matches recomputed, never counted).",
    backtestTitle: "Prototype backtest",
    backtestBadge: "Backtest",
    backtestLead:
      "Prototype results on the {period} seasons, {n} matches including European cups. Computed on past seasons, not on analyses published in advance.",
    methodNote:
      "Walk-forward validation: the model is retrained every Monday, with no data from after the retraining; settings were chosen on an earlier season, left out of the measurement.",
    // notes du fichier de référence, reformulées sans chiffre (même ordre, même nombre)
    notes: [
      "European cups are not compared with the market: the source has no market data for them.",
      "For some recent matches, the market reference is an average of several sources.",
      "Taking absences into account does not improve accuracy significantly, and adds no information once the market probabilities known before the match are included: it is used for explanations.",
    ],
    favourite: "Model favourite wins",
    favouriteNote: "out of 3 possible outcomes",
    highConfidence: "When the favourite is at {p} or more",
    highConfidenceNote: "hit rate, {n} matches",
    logLoss: "1X2 log loss",
    logLossNote: "lower is better",
    calibrationTitle: "Calibration: stated vs observed",
    calibrationLead: "When the model states 30%, the outcome should happen about 3 times out of 10.",
    calibrationGap: "Average gap: {gap} point.",
    calibrationHead: ["Stated bucket", "Stated (mean)", "Observed", "Outcomes"],
    calibrationLow: "Dimmed buckets: fewer than {min} outcomes, too few to conclude.",
    byCompetition: "By competition",
    competitionHead: ["Competition", "Matches", "Favourite wins", "Log loss", "Market (closing)"],
    marketTitle: "Against the market",
    marketBody:
      "On the {n} league matches with a known market price, closing market prices remain more accurate than our model: log loss {marketLoss} vs {modelLoss}, and its favourite came out on top {market} of the time vs {model} for ours. We publish it because an honest track record cuts both ways.",
    marketCups: "European cups have no market prices in the source: no comparison for them.",
    notesTitle: "Backtest notes",
    sealedLink: "Live analyses are sealed every day: see how to verify them.",
  },
  methodology: {
    title: "Methodology",
    lead: "How StatPulse estimates the probabilities of a match, and what those probabilities mean.",
    sections: [
      {
        title: "The model in plain words",
        body: [
          "Each team gets an attacking and a defensive strength, estimated from the goals and shots on target of its past matches, with recent matches counting more.",
          "These strengths are combined with an Elo-style rating that tracks team value as results come in. The blend is recalibrated so that stated probabilities match observed frequencies.",
          "From these estimates we derive the probability of every score, then those of a win, a draw, over 2.5 goals and both teams scoring.",
        ],
      },
      {
        title: "What a probability means",
        body: [
          "A 60% probability does not mean the outcome will happen: it should happen about 6 times out of 10 over many comparable matches. The less likely outcome often happens.",
          "Calibration, published on the track record, shows whether our probabilities keep that promise.",
        ],
      },
      {
        title: "The limits, plainly",
        body: [
          "The market remains more accurate than our model. Combined with opening market prices, our model adds no extra information.",
          "Absences mainly serve to explain: weighted by player importance in the previous season, they do not improve accuracy significantly.",
          "Match data can be incomplete (late line-ups, unconfirmed absences): every analysis states the quality of the data it used.",
        ],
      },
      {
        title: "A ledger that cannot be rewritten",
        body: [
          "Every analysis is recorded before kick-off in an append-only ledger: each line contains the fingerprint (sha256) of the previous one. A correction adds a justified line; it never erases.",
          "Each day's fingerprint is published outside our servers, in a public repository.",
        ],
      },
    ],
  },
  competitions: {
    title: "Competitions",
    lead: "The 7 competitions analysed by StatPulse.",
    upcoming: "Upcoming matches",
    upcomingEmpty: "No match scheduled in the next 7 days.",
    upcomingNote: "Free analysis for the first 2 matches of each day; the others are for subscribers, in the app.",
    free: "Free analysis",
    vip: "See in the app",
    pending: "Analysis published the day before the match",
    methodTitle: "Method",
    methodBody:
      "Same rules for every competition: attacking and defensive strengths from goals and shots on target, Elo rating, recalibration. European cups mix teams from different leagues: their uncertainty is higher.",
    methodLink: "Read the methodology",
    trackTitle: "Competition track record",
    liveLine: "Live: {n} settled matches, favourite came out on top {rate} of the time.",
    liveNone: "Live: no settled match yet.",
    backtestLine: "Prototype backtest: {n} matches, favourite came out on top {rate} of the time, log loss {loss}.",
    marketLine: "Closing market on the same matches: log loss {loss} (lower is better).",
    noMarket: "No market prices in the source for this competition.",
    vs: "vs",
  },
  legal: {
    draft: "Legal text to be completed before publication.",
    notice: {
      title: "Legal notice",
      sections: [
        { title: "Publisher", body: ["Company name, address, registration number: [TO BE COMPLETED].", "Publication director: [TO BE COMPLETED]."] },
        { title: "Hosting", body: ["Host, address: [TO BE COMPLETED]."] },
        { title: "Contact", body: ["Contact address: [TO BE COMPLETED]."] },
      ],
    },
    privacy: {
      title: "Privacy policy",
      sections: [
        { title: "Data we collect", body: ["Account: email address, country, adult confirmation (the date of birth is not stored). Apple or Google account: a keyed hash of the address verified by the provider, never the address itself, so the account can be deleted from this site. Notification preferences and followed matches. Subscription: status provided by the app store through RevenueCat. Feedback sent from the app: message, app version and system (iOS or Android); a screenshot only if you attach it and agree to send it, stored without its metadata (location, device). Feedback, screenshot included, is deleted 12 months after it is received, or with the account if it is deleted sooner. [TO BE COMPLETED]"] },
        { title: "Audience measurement", body: ["This site sets no audience measurement cookie. If measurement is added, it will only run after your consent, and refusing will be as easy as accepting."] },
        { title: "Retention and rights", body: ["Feedback sent from the app: 12 months after it is received; deletion runs every night, and encrypted backups keep a copy for about 30 days. Other retention periods, legal basis, rights of access, rectification and erasure, complaint to the supervisory authority: [TO BE COMPLETED]."] },
      ],
    },
    terms: {
      title: "Terms of use",
      sections: [
        { title: "Purpose", body: ["StatPulse provides statistical analyses of football matches for information only, with no guarantee. They are not advice. [TO BE COMPLETED]"] },
        { title: "Access", body: ["Service for adults only (18 and over). [TO BE COMPLETED]"] },
        { title: "Subscription", body: ["Subscription, renewal and cancellation terms through the app stores: [TO BE COMPLETED]."] },
      ],
    },
    countries: {
      versions: "Other versions",
      general: "General version",
      section: "Country-specific provisions: {country}",
      byCountry: {
        CI: {
          name: "Côte d'Ivoire",
          notice: ["Country-specific information (local representative, registration): [TO BE COMPLETED]."],
          privacy: ["Applicable law, data protection authority, prior formalities, transfers outside the country and complaints: [TO BE COMPLETED]."],
          terms: ["Applicable law, competent courts, local prices and payment methods: [TO BE COMPLETED]."],
        },
        SN: {
          name: "Senegal",
          notice: ["Country-specific information (local representative, registration): [TO BE COMPLETED]."],
          privacy: ["Applicable law, data protection authority, prior formalities, transfers outside the country and complaints: [TO BE COMPLETED]."],
          terms: ["Applicable law, competent courts, local prices and payment methods: [TO BE COMPLETED]."],
        },
        CM: {
          name: "Cameroon",
          notice: ["Country-specific information (local representative, registration): [TO BE COMPLETED]."],
          privacy: ["Applicable law, data protection authority, prior formalities, transfers outside the country and complaints: [TO BE COMPLETED]."],
          terms: ["Applicable law, competent courts, local prices and payment methods: [TO BE COMPLETED]."],
        },
      },
    },
  },
  responsible: {
    title: "Responsible gambling",
    lead: "StatPulse is an analysis tool. Gambling carries risks: debt, isolation, addiction.",
    sections: [
      { title: "Guidelines", body: ["Set time and money limits, and stick to them.", "Never try to win back a loss.", "No statistical analysis guarantees a result."] },
      { title: "In the app", body: ["Limit notifications per day and pause the app for as long as you like (Account > Responsible gambling). These limits are enforced by our servers."] },
      { title: "Getting help", body: ["Helplines and websites: [TO BE COMPLETED per country].", "France: [TO BE COMPLETED] · Belgium: [TO BE COMPLETED] · Switzerland: [TO BE COMPLETED] · Canada: [TO BE COMPLETED]."] },
    ],
  },
  support: {
    title: "Support",
    lead: "A question about the app, your account or your subscription? Here are answers to the most common requests, and how to write to us.",
    contactTitle: "Write to us",
    contact: "Write to us at {email}. We reply in English and French.",
    contactPending: "The contact address will be published here when the service opens. Until then, use “Send feedback” in the app, once signed in.",
    sections: [
      { title: "Sending feedback from the app", body: ["Signed in to your account, Account tab, then “Send feedback”. Your message reaches us with the app version and the type of phone (iOS or Android). You can attach a screenshot if you wish."] },
      {
        title: "VIP subscription",
        body: [
          "The subscription is paid for and managed in the app store. To cancel it or change plans: on iPhone, Settings, your name, then Subscriptions; on Android, Google Play, your profile, Payments & subscriptions, then Subscriptions.",
          "After you cancel, VIP access stays open until the end of the period already paid for.",
          "New phone or reinstalled app: sign in to your StatPulse account, then tap “Restore purchases” on the VIP screen. VIP access is tied to your StatPulse account and checked by our servers.",
        ],
      },
      { title: "Forgotten password", body: ["Account tab, “Sign in”: enter your email address, then tap “Forgot password?”. You receive an email with a link to choose a new password. For an account created with Apple or Google, sign in with Apple or Google: there is no StatPulse password."] },
      { title: "Deleting your account", body: ["From the app (Account tab, “Delete my account”) or without the app, on the dedicated page. Deleting the account does not stop a running subscription: cancel it in the app store as well."] },
    ],
    linksTitle: "See also",
  },
  deletion: {
    title: "Delete your account",
    lead: "You can delete your StatPulse account and its data, with or without the app.",
    webTitle: "Without the app",
    webBody: [
      "Type your account's email address. For an account created with Apple or Google, type the address of that Apple or Google account.",
      "You receive a link valid for a limited time: open it, then confirm on the page. Opening the link deletes nothing.",
    ],
    confirmTitle: "Confirm deletion",
    confirmLead: "Deletion is immediate and permanent: your account and its personal data are erased.",
    sections: [
      { title: "From the app", body: ["Open the Account tab, then “Delete my account” and confirm. Deletion is immediate."] },
      { title: "What is deleted", body: ["Your account, notification preferences, devices, followed matches and responsible gambling limits.", "Analyses in the public ledger contain no personal data and remain published.", "An active subscription is cancelled in the app store (App Store or Google Play): deleting the account does not stop it."] },
    ],
  },
  verify: {
    title: "Verify the ledger",
    lead: "Every analysis is recorded before the match in an append-only ledger, sealed every day by a hash. You can recompute the chain yourself; compared with the public repository, it shows that no published day has been changed since.",
    principleTitle: "How it works",
    principle:
      "Hash of a line = sha256(canonical JSON of the line + hash of the previous line). Changing, deleting or reordering a single line changes every following hash, and so the day's closing hash.",
    daysTitle: "Sealed days",
    daysHead: ["Day (UTC)", "Lines", "Closing hash", "Public copy"],
    published: "Published file",
    pending: "Publication pending",
    entries: "lines (JSON)",
    entriesLabel: "Lines of {day} as JSON",
    demoChain: "Demo chain: it is never published to the public repository.",
    repository: "Public hash repository",
    noDays: "No sealed day yet.",
    howTitle: "How to verify",
    steps: [
      "Download the verification script: Python 3.8 or later, nothing to install, one page of readable code.",
      "Run it against the public API: it downloads the lines of the latest sealed days (up to 60), recomputes every hash and checks that they link up with no gap.",
      "It also reads the file of each day already published in the public repository (outside our database, never rewritten) and compares: this is what proves a day was not changed after its publication, the next day around 00:20 UTC. Without that copy, it only proves the ledger is consistent.",
      "The time each line was recorded (created_at) can be compared with the match kickoff.",
    ],
    download: "Download verify_ledger.py",
    commandLabel: "Example commands",
  },
  resetPassword: {
    title: "New password",
    lead: "Choose a new password for your StatPulse account. All your devices will be signed out.",
    requestLead: "Type your account's email address: you receive a link, valid for a limited time, to choose a new password. Accounts created with Apple or Google have no StatPulse password.",
  },
  emailLink: {
    emailLabel: "Email address",
    send: "Get the link",
    sending: "Sending…",
    sent: "If an account matches this address, an email has just been sent. Check your spam folder too.",
    tooMany: "Too many requests. Try again in a minute.",
    invalidEmail: "Invalid email address.",
    failed: "The service is temporarily unavailable. Try again in a few minutes.",
    missing: "This link is incomplete. Open the link you received by email, or ask for a new one.",
    expired: "This link is invalid, expired or already used. Ask for a new one.",
    newLink: "Ask for a new link",
    confirmDelete: "Permanently delete my account",
    deleting: "Deleting…",
    deleted: "Your account has been deleted. An active subscription is cancelled in the App Store or Google Play.",
    passwordLabel: "New password",
    confirmLabel: "Confirm password",
    passwordRule: "At least 10 characters.",
    mismatch: "The two passwords do not match.",
    savePassword: "Save password",
    saving: "Saving…",
    passwordChanged: "Password changed. Sign in to the app with the new password.",
  },
  notFound: { title: "Page not found", body: "This page does not exist or has moved.", back: "Back to home" },
};

export const messages = { fr, en } as const;
export const locales = ["fr", "en"] as const;
export type Locale = (typeof locales)[number];
export const defaultLocale: Locale = "fr";

export const hasLocale = (value: string): value is Locale => (locales as readonly string[]).includes(value);

/** Remplace les `{clé}` d'un texte. */
export function fill(text: string, values: Record<string, string | number>): string {
  return text.replace(/\{(\w+)\}/g, (_, key: string) => String(values[key] ?? `{${key}}`));
}
