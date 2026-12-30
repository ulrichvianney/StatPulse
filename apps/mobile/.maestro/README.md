# Tests de bout en bout (Maestro)

Ces parcours tournent sur l'émulateur Android, avec le client de développement, contre l'API
locale en mode démo.

| Fichier | Parcours |
| --- | --- |
| `01-sans-compte.yaml` | Premier lancement, matchs du jour, fiche complète d'un match découverte, match VIP verrouillé, track record réel et backtest, écran VIP sans clé. |
| `02-inscription.yaml` | Inscription par e-mail (majeur, pays choisi), déconnexion, reconnexion, suppression en deux temps, connexion refusée ensuite. |
| `03-avis.yaml` | Inscription, Compte → Donner un avis : message vide refusé, envoi confirmé, suppression du compte jetable. |
| `04-jours-calendrier.yaml` | Barre des jours (demain, retour à aujourd'hui), calendrier (jours avec matchs marqués, changement de mois, jour choisi, fermeture), logo ou initiales des clubs. |
| `achats/achats-faux-sdk.yaml` | Achat annulé, paiement en attente, achat annuel (VIP accordé par le serveur), résiliation (VIP gardé), expiration (plus de VIP), rien à restaurer, achat mensuel, restauration sur un second compte (transfert). |
| `captures/captures.yaml` | Captures des stores (`docs/stores/captures.md`) contre l'API de la répétition : matchs d'un jour, fiche (probabilités, pourquoi, absences), track record, VIP si le store affiche les formules, compte jetable (notifications), supprimé ensuite. Lancé par `captures/run.sh`. |
| `pays-de-lancement/pays-pages-legales-absences.yaml` | Motifs d'absence traduits, motif inconnu gardé tel quel ; inscription limitée aux pays de lancement CI, SN, CM (sans saisie libre) ; confidentialité avec les dispositions du Sénégal ; suppression du compte jetable. |

## Lancer (PowerShell)

```powershell
# 1. Terminal 1, à la racine du dépôt : API en mode démo, avec des pronostics publiés pour le
#    15/01/2025 (uvicorn occupe ce terminal)
$env:STATPULSE_MODE = "demo"
uv run statpulse demo reset --yes
uv run statpulse demo start --date 2025-01-12
uv run statpulse demo advance --days 3
uv run uvicorn statpulse_api.main:app --host 127.0.0.1 --port 8000

# 2. Terminal 2 : compile et installe le client de développement, puis démarre Metro dans ce même
#    terminal. EXPO_PUBLIC_API_URL est lue par Metro au moment du bundle : si vous relancez Metro
#    plus tard, redéfinissez-la avant `npx expo start --dev-client`.
cd apps/mobile
$env:EXPO_PUBLIC_API_URL = "http://10.0.2.2:8000"
npx expo run:android

# 3. Terminal 3 : émulateur : Metro joignable en localhost, sans proposition d'enregistrer les mots de passe
adb reverse tcp:8081 tcp:8081
adb shell settings put secure autofill_service null

# 4. Parcours (DEV_SERVER : Metro vu depuis l'émulateur)
maestro test -e APP_ID=app.statpulseafro.mobile.dev -e DEV_SERVER=http://localhost:8081 .maestro
```

Le parcours `pays-de-lancement/` demande une API lancée avec `LAUNCH_COUNTRIES=CI,SN,CM`, et `02` et `03` une API
sans cette variable (ils choisissent la Belgique). Il est rangé dans un sous-dossier, que
`maestro test .maestro` ne lance pas, et se lance à part, avec un match qui a des
absences : `DAY` est son jour (calendrier), `MATCH_ID` son identifiant, et il doit avoir une absence
« Knee Injury » et une autre au motif inconnu `UNKNOWN_REASON` (par exemple, sur une base de test
synthétique, `update absences set reason = …`) :

```powershell
maestro test -e APP_ID=app.statpulseafro.mobile.dev -e DEV_SERVER=http://localhost:8081 `
  -e DAY=2025-01-18 -e MATCH_ID=1345 -e UNKNOWN_REASON="Synthetic Strain" `
  .maestro/pays-de-lancement
```

Le parcours `achats/` se lance lui aussi à part. L'app y parle au faux RevenueCat
(`python -m rehearsal_standins revenuecat`, dans `tools/rehearsal-standins`), qui envoie à l'API les webhooks signés que
RevenueCat enverrait. Le secret est une valeur de test quelconque, la même des deux côtés, et
l'API n'est pas en mode démo :

```powershell
# Terminal 1 : API sans mode démo (base de test), avec le secret des webhooks
$env:REVENUECAT_WEBHOOK_SECRET = "<valeur de test>"
uv run uvicorn statpulse_api.main:app --host 127.0.0.1 --port 8010

# Terminal 2 : faux RevenueCat (port 8092, boucle locale seulement : l'émulateur la joint par
# 10.0.2.2 ; ne pas l'ouvrir au réseau avec STANDIN_HOST, il signe des webhooks pour tout compte)
$env:PYTHONPATH = "tools/rehearsal-standins"
$env:REVENUECAT_STANDIN_WEBHOOK_URL = "http://127.0.0.1:8010/v1/webhooks/revenuecat"
$env:REVENUECAT_STANDIN_AUTH = "Bearer <valeur de test>"
uv run python -m rehearsal_standins revenuecat

# Terminal 3 : Metro, avec l'API et le faux RevenueCat vus depuis l'émulateur
cd apps/mobile
$env:EXPO_PUBLIC_API_URL = "http://10.0.2.2:8010"
$env:EXPO_PUBLIC_PURCHASES_STANDIN_URL = "http://10.0.2.2:8092"
npx expo start --dev-client

maestro test -e APP_ID=app.statpulseafro.mobile.dev -e DEV_SERVER=http://localhost:8081 `
  -e STANDIN=http://localhost:8092 .maestro/achats/achats-faux-sdk.yaml
```

Le parcours `captures/` se lance par son script (Git Bash), en français puis en anglais, contre
l'API de la répétition en mode production : pas de bandeau « Démo », données de la répétition.
Le relais `infra/rehearsal/api-relay.cjs` expose cette API en HTTP sur le port 8096 de la boucle
locale (l'émulateur ne connaît ni `api.statpulse.localhost` ni l'autorité de Caddy). Le script
règle l'écran à 1080 × 1920 (format accepté par Google Play) et la barre d'état (mode démo du
système), puis rétablit l'émulateur et lance `pnpm store:prereview --captures`, qui contrôle les
formats et copie les captures en PNG 24 bits dans `<dossier>/play`. Le dossier doit être hors du
dépôt, et son chemin sans espace (le lanceur de Maestro sous Windows coupe les arguments aux
espaces). Si le parcours s'arrête entre l'inscription et la suppression, le compte jetable
(`e2e-…@example.org`) reste dans la base de la répétition : le supprimer depuis l'app.

```bash
node infra/rehearsal/api-relay.cjs &                      # relais, port 8096
(cd apps/mobile && EXPO_PUBLIC_API_URL=http://localhost:8096 npx expo start --dev-client) &
apps/mobile/.maestro/captures/run.sh D:/statpulse-captures 2027-01-03   # chemin sans espace, jour avec des pronostics publiés
```

Sans clé RevenueCat, l'écran VIP n'affiche pas les formules : sa capture est sautée, et la
pré-revue le signale. Elle se refait avec le build de test et un compte testeur de Google Play.

Prérequis et limites :

- `JWT_SECRET` doit être défini dans `.env`, sinon l'inscription répond 503.
- Ne définissez pas `EXPO_PUBLIC_REVENUECAT_*` : le parcours sans compte attend l'écran VIP « non
  disponible », affiché quand aucune clé RevenueCat n'est configurée.
- Un build preview exige une API en `https://` (pas l'API démo locale) et s'identifie
  `app.statpulseafro.mobile.preview` : `-e APP_ID=app.statpulseafro.mobile.preview`, sans `DEV_SERVER`.
- Pour rétablir la saisie automatique de l'émulateur : `adb shell settings delete secure autofill_service`.

`common/launch.yaml` démarre l'app à état vierge. Avec `DEV_SERVER`, il se connecte à Metro depuis
l'écran du client de développement, puis masque son bouton flottant « Tools », qui recouvre
« Passer » sur l'écran d'accueil. Après l'effacement des données, le lanceur du client de
développement met une vingtaine de secondes à s'afficher. Selon la version du client, son champ
d'adresse est replié derrière « New development server » ou affiché d'emblée avec « Connect » :
`launch.yaml` attend l'un ou l'autre, puis ouvre le champ s'il est replié.
Si Maestro signale que son pilote Android n'a pas démarré à temps, allonger le délai dans le
terminal qui lance les parcours : `$env:MAESTRO_DRIVER_STARTUP_TIMEOUT = "180000"`.
`common/dismiss-password-prompt.yaml` ferme la proposition d'enregistrer le mot de passe si elle
apparaît malgré tout.

Il faut Maestro (https://maestro.dev) et un JDK 17 dans `JAVA_HOME`. Les parcours s'appuient sur
les `testID` de l'app et ne dépendent donc pas de la langue de l'appareil. Seuls font exception les
écrans du client de développement et du système, qui sont en anglais, et le parcours
`pays-de-lancement/`, qui vérifie des textes traduits en acceptant le français ou l'anglais.
