# Tests de bout en bout (Maestro)

Ces parcours tournent sur l'émulateur Android, avec le client de développement, contre l'API
locale en mode démo.

| Fichier | Parcours |
| --- | --- |
| `01-sans-compte.yaml` | Premier lancement, matchs du jour, fiche complète d'un match découverte, match VIP verrouillé, track record réel et backtest, écran VIP sans clé. |
| `02-inscription.yaml` | Inscription par e-mail (18+ et pays), déconnexion, reconnexion, suppression en deux temps, connexion refusée ensuite. |

## Lancer (PowerShell)

```powershell
# 1. API en mode démo, avec des pronostics publiés pour le 15/01/2025
$env:STATPULSE_MODE = "demo"
uv run statpulse demo reset --yes
uv run statpulse demo start --date 2025-01-12
uv run statpulse demo advance --days 3
uv run uvicorn statpulse_api.main:app --host 127.0.0.1 --port 8000

# 2. Client de développement sur l'émulateur, puis Metro
cd apps/mobile
$env:EXPO_PUBLIC_API_URL = "http://10.0.2.2:8000"
npx expo run:android
# (dans un autre terminal) npx expo start

# 3. Émulateur : Metro joignable en localhost, sans proposition d'enregistrer les mots de passe
adb reverse tcp:8081 tcp:8081
adb shell settings put secure autofill_service null

# 4. Parcours (DEV_SERVER : Metro vu depuis l'émulateur ; à omettre avec un build preview)
maestro test -e APP_ID=app.statpulse.mobile.dev -e DEV_SERVER=http://localhost:8081 .maestro
```

`JWT_SECRET` doit être défini dans `.env`, sinon l'inscription répond 503.

`common/launch.yaml` démarre l'app à état vierge. Avec `DEV_SERVER`, il se connecte à Metro depuis
l'écran du client de développement, puis masque son bouton flottant « Tools », qui recouvre
« Passer » sur l'écran d'accueil. `common/dismiss-password-prompt.yaml` ferme la proposition
d'enregistrer le mot de passe si elle apparaît malgré tout.

Il faut Maestro (https://maestro.dev) et un JDK 17 dans `JAVA_HOME`. Les parcours s'appuient sur
les `testID` de l'app et ne dépendent donc pas de la langue de l'appareil. Seuls font exception les
écrans du client de développement et du système, qui sont en anglais.
