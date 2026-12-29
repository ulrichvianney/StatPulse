# Tests de bout en bout (Maestro)

Ces parcours tournent sur l'émulateur Android, avec le client de développement, contre l'API
locale en mode démo.

| Fichier | Parcours |
| --- | --- |
| `01-sans-compte.yaml` | Premier lancement, matchs du jour, fiche complète d'un match découverte, match VIP verrouillé, track record réel et backtest, écran VIP sans clé. |
| `02-inscription.yaml` | Inscription par e-mail (majeur, pays choisi), déconnexion, reconnexion, suppression en deux temps, connexion refusée ensuite. |
| `03-avis.yaml` | Inscription, Compte → Donner un avis : message vide refusé, envoi confirmé, suppression du compte jetable. |
| `04-jours-calendrier.yaml` | Barre des jours (demain, retour à aujourd'hui), calendrier (jours avec matchs marqués, changement de mois, jour choisi, fermeture), logo ou initiales des clubs. |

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
maestro test -e APP_ID=app.statpulse.mobile.dev -e DEV_SERVER=http://localhost:8081 .maestro
```

Prérequis et limites :

- `JWT_SECRET` doit être défini dans `.env`, sinon l'inscription répond 503.
- Ne définissez pas `EXPO_PUBLIC_REVENUECAT_*` : le parcours sans compte attend l'écran VIP « non
  disponible », affiché quand aucune clé RevenueCat n'est configurée.
- Un build preview exige une API en `https://` (pas l'API démo locale) et s'identifie
  `app.statpulse.mobile.preview` : `-e APP_ID=app.statpulse.mobile.preview`, sans `DEV_SERVER`.
- Pour rétablir la saisie automatique de l'émulateur : `adb shell settings delete secure autofill_service`.

`common/launch.yaml` démarre l'app à état vierge. Avec `DEV_SERVER`, il se connecte à Metro depuis
l'écran du client de développement, puis masque son bouton flottant « Tools », qui recouvre
« Passer » sur l'écran d'accueil. Après l'effacement des données, le lanceur du client de
développement met une vingtaine de secondes à s'afficher, et son champ d'adresse est replié
derrière « New development server » : `launch.yaml` attend ce lanceur, puis ouvre le champ.
Si Maestro signale que son pilote Android n'a pas démarré à temps, allonger le délai dans le
terminal qui lance les parcours : `$env:MAESTRO_DRIVER_STARTUP_TIMEOUT = "180000"`.
`common/dismiss-password-prompt.yaml` ferme la proposition d'enregistrer le mot de passe si elle
apparaît malgré tout.

Il faut Maestro (https://maestro.dev) et un JDK 17 dans `JAVA_HOME`. Les parcours s'appuient sur
les `testID` de l'app et ne dépendent donc pas de la langue de l'appareil. Seuls font exception les
écrans du client de développement et du système, qui sont en anglais.
