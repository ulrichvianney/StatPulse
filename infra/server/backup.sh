#!/usr/bin/env bash
# Sauvegarde de la base (docs/exploitation/production.md) : chaque nuit (timer systemd
# statpulse-backup.timer, 02:30 UTC) et avant chaque migration (deploy.sh).
#   pg_dump (format personnalisé) -> chiffré avec age (clés PUBLIQUES seulement sur le serveur :
#   la clé privée reste hors du serveur) -> copié par rclone sur le stockage objet compatible S3
#   -> suppression des copies de plus de BACKUP_RETENTION_DAYS jours (30 par défaut).
# Battement de cœur : BACKUP_HEARTBEAT_URL en cas de succès, BACKUP_HEARTBEAT_URL/fail sinon
# (sans succès depuis 25 h, le service de surveillance alerte).
#
# Usage : backup.sh [étiquette]      (défaut : nightly)
set -Eeuo pipefail
ROOT="${STATPULSE_ROOT:-/opt/statpulse}"
LABEL="${1:-nightly}"
cd "$ROOT"
[[ "$LABEL" =~ ^[A-Za-z0-9._-]{1,40}$ ]] || { echo "étiquette invalide" >&2; exit 2; }

set -a
# shellcheck disable=SC1091
. ./backup.env # variables simples (pas de secret partagé avec l'application)
set +a
: "${BACKUP_AGE_RECIPIENTS:?clés publiques age (age1...) dans backup.env}"
: "${BACKUP_REMOTE:?destination rclone (ex. offsite:statpulse-backups/db) dans backup.env}"
RETENTION="${BACKUP_RETENTION_DAYS:-30}"

beat() { # $1 : "" (succès) ou "/fail" ; $2 : message court
  [[ -n "${BACKUP_HEARTBEAT_URL:-}" ]] || return 0
  curl -fsS -m 10 --retry 3 -o /dev/null --data-raw "$2" "${BACKUP_HEARTBEAT_URL%/}$1" || true
}
trap 'beat /fail "sauvegarde StatPulse en échec (ligne $LINENO)"' ERR

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
name="statpulse-$(date -u +%Y%m%dT%H%M%SZ)-$LABEL.dump.age"

read -r -a keys <<<"$BACKUP_AGE_RECIPIENTS"
recipients=()
for key in "${keys[@]}"; do recipients+=(-r "$key"); done

# pg_dump dans le conteneur PostgreSQL (même version que le serveur), identifiants du conteneur
"$ROOT/server/compose.sh" exec -T postgres sh -c \
  'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --format=custom --no-owner' \
  | age "${recipients[@]}" -o "$work/$name"

size="$(stat -c %s "$work/$name")"
if (( size < 1024 )); then
  echo "sauvegarde anormalement petite ($size octets)" >&2
  false
fi

rclone copyto "$work/$name" "$BACKUP_REMOTE/$name"
[[ "$RETENTION" =~ ^[0-9]+$ ]] || { echo "BACKUP_RETENTION_DAYS invalide" >&2; false; }
if (( RETENTION > 0 )); then
  rclone delete "$BACKUP_REMOTE" --min-age "${RETENTION}d" --include "statpulse-*.dump.age"
fi

human="$(numfmt --to=iec "$size")"
echo "sauvegarde $name ($human) copiée vers $BACKUP_REMOTE"
beat "" "sauvegarde $name ($human)"
