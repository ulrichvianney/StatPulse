#!/usr/bin/env bash
# Captures des stores (docs/stores/captures.md) sur l'émulateur, en français puis en anglais, contre
# l'API de la répétition (mode production), puis contrôle des formats par la pré-revue.
#
#   apps/mobile/.maestro/captures/run.sh <dossier hors du dépôt> <jour AAAA-MM-JJ>
#
# Prérequis (Git Bash, depuis la racine du dépôt) :
#   - répétition démarrée et déployée (infra/rehearsal/rehearsal.sh status), un jour avec des
#     pronostics publiés : c'est <jour> ;
#   - relais vers l'API : node infra/rehearsal/api-relay.cjs (port 8096) ;
#   - client de développement installé, Metro lancé avec l'API du relais :
#       cd apps/mobile && EXPO_PUBLIC_API_URL=http://localhost:8096 npx expo start --dev-client
#   - maestro dans le PATH (ou MAESTRO=<chemin>).
# Les captures montrent les données de la répétition : elles restent hors du dépôt.
set -euo pipefail

OUT=${1:?dossier des captures (hors du dépôt)}
DAY=${2:?jour avec des pronostics publiés (AAAA-MM-JJ)}
MAESTRO=${MAESTRO:-maestro}
APP_ID=${APP_ID:-app.statpulseafro.mobile.dev}
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../../../.." && pwd)

mkdir -p "$OUT"
case "$(cd "$OUT" && pwd)/" in
  "$REPO"/*) echo "le dossier des captures doit être hors du dépôt" >&2; exit 2 ;;
esac
# chemin Windows (D:/…) sous Git Bash, pour Maestro et Node
OUT=$(cd "$OUT" && (pwd -W 2> /dev/null || pwd))

restore() {
  adb shell wm size reset || true
  adb shell am broadcast -a com.android.systemui.demo -e command exit > /dev/null || true
}
trap restore EXIT

adb reverse tcp:8081 tcp:8081 > /dev/null
adb reverse tcp:8096 tcp:8096 > /dev/null
adb shell settings put secure autofill_service null
# 1080 × 1920 : le grand côté au plus le double du petit (Google Play)
adb shell wm size 1080x1920
# barre d'état propre : mode démo du système (heure fixe, batterie pleine, sans notification)
adb shell settings put global sysui_demo_allowed 1
demo() { adb shell am broadcast -a com.android.systemui.demo -e command "$@" > /dev/null; }
demo enter
demo clock -e hhmm 1200
demo battery -e level 100 -e plugged false
demo network -e wifi show -e level 4
demo notifications -e visible false

for LANG_CODE in FR EN; do
  lower=$(echo "$LANG_CODE" | tr '[:upper:]' '[:lower:]')
  "$MAESTRO" test \
    -e APP_ID="$APP_ID" -e DEV_SERVER=http://localhost:8081 \
    -e DAY="$DAY" -e LANG="$LANG_CODE" -e SHOTS="$OUT/$lower" \
    "$HERE/captures.yaml"
done

cd "$REPO"
pnpm store:prereview --captures "$OUT"
