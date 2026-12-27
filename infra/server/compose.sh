#!/usr/bin/env bash
# Docker Compose de production (docs/adr/0015), utilisable depuis n'importe quel dossier :
#   /opt/statpulse/server/compose.sh ps
#   /opt/statpulse/server/compose.sh logs -f worker
#   /opt/statpulse/server/compose.sh exec api statpulse ledger verify
# Secrets : .env (interpolation du fichier Compose) ; version : release.env (IMAGE_TAG...).
set -euo pipefail
ROOT="${STATPULSE_ROOT:-/opt/statpulse}"
cd "$ROOT"
# shellcheck source=lib.sh
. "$ROOT/server/lib.sh"
if [[ -f release.env ]]; then
  load_env release.env
else
  # aucune version encore en service (premier déploiement interrompu) : valeurs de repli pour
  # que ps, logs et les commandes PostgreSQL fonctionnent ; les images, elles, n'existent pas
  export IMAGE_OWNER="${IMAGE_OWNER:-aucune}" IMAGE_TAG="${IMAGE_TAG:-aucune}"
fi
exec docker compose --env-file .env -f compose.prod.yml "$@"
