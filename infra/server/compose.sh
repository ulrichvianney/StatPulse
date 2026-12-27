#!/usr/bin/env bash
# Docker Compose de production (docs/adr/0015), utilisable depuis n'importe quel dossier :
#   /opt/statpulse/server/compose.sh ps
#   /opt/statpulse/server/compose.sh logs -f worker
#   /opt/statpulse/server/compose.sh exec api statpulse ledger verify
# Secrets : .env (interpolation du fichier Compose) ; version : release.env (IMAGE_TAG...).
set -euo pipefail
ROOT="${STATPULSE_ROOT:-/opt/statpulse}"
cd "$ROOT"
if [[ -f release.env ]]; then
  set -a
  # shellcheck disable=SC1091
  . ./release.env
  set +a
fi
exec docker compose --env-file .env -f compose.prod.yml "$@"
