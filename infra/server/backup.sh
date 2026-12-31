#!/usr/bin/env bash
# Sauvegarde de la base (docs/exploitation/production.md) : chaque nuit (timer systemd
# statpulse-backup.timer, 00:45 UTC, après le scellement du journal) et avant chaque migration
# (deploy.sh).
#   pg_dump (format personnalisé) -> chiffré avec age (clés PUBLIQUES seulement sur le serveur :
#   la clé privée reste hors du serveur) -> copié par rclone sur le stockage objet compatible S3
#   -> suppression des copies de plus de BACKUP_RETENTION_DAYS jours (30 par défaut).
# Battement de cœur : BACKUP_HEARTBEAT_URL en cas de succès, BACKUP_HEARTBEAT_URL/fail sinon
# (sans succès depuis 25 h, le service de surveillance alerte).
# Serveur en démonstration (docs/adr/0020) : base <POSTGRES_DB>_demo, copiée dans
# BACKUP_REMOTE/demo sous le nom statpulse-<date>-demo-<étiquette> ; jamais mélangée aux
# sauvegardes de la production (restore.sh --latest ne lit que le dossier du mode en service).
#
# Usage : backup.sh [étiquette]      (défaut : nightly)
set -Eeuo pipefail
ROOT="${STATPULSE_ROOT:-/opt/statpulse}"
LABEL="${1:-nightly}"
cd "$ROOT"
# shellcheck source=lib.sh
. "$ROOT/server/lib.sh"
[[ "$LABEL" =~ ^[A-Za-z0-9._-]{1,40}$ ]] || { echo "étiquette invalide" >&2; exit 2; }

beat() { # $1 : "" (succès) ou "/fail" ; $2 : message court
  [[ -n "${BACKUP_HEARTBEAT_URL:-}" ]] || return 0
  curl -fsS -m 10 --retry 3 -o /dev/null --data-raw "$2" "${BACKUP_HEARTBEAT_URL%/}$1" || true
}
fail() { # erreur de configuration : signalée au service de surveillance, puis arrêt
  echo "$*" >&2
  beat /fail "sauvegarde StatPulse en échec : $*"
  exit 1
}

# lu, jamais exécuté (lib.sh) ; une erreur de lecture est signalée si l'URL a déjà été lue
load_env backup.env || fail "backup.env illisible"
trap 'beat /fail "sauvegarde StatPulse en échec (ligne $LINENO)"' ERR
[[ -n "${BACKUP_AGE_RECIPIENTS:-}" ]] || fail "BACKUP_AGE_RECIPIENTS vide (clés publiques age1...)"
[[ -n "${BACKUP_REMOTE:-}" ]] || fail "BACKUP_REMOTE vide (ex. offsite:statpulse-backups/db)"
RETENTION="${BACKUP_RETENTION_DAYS:-30}"
[[ "$RETENTION" =~ ^[0-9]+$ ]] || fail "BACKUP_RETENTION_DAYS invalide : $RETENTION"

read -r -a keys <<<"$BACKUP_AGE_RECIPIENTS"
recipients=()
for key in "${keys[@]}"; do
  [[ "$key" =~ ^age1[0-9a-z]{50,}$ ]] || fail "clé publique age invalide dans BACKUP_AGE_RECIPIENTS : ${key:0:12}..."
  recipients+=(-r "$key")
done

# pile en service (release.env de deploy.sh) : base et dossier de la démonstration à part
mode="" database=""
if [[ -f release.env ]]; then
  # une seule lecture : mode et base toujours de la même version (release.env réécrit d'un bloc)
  pair="$(load_env release.env && printf '%s %s' "${SERVER_MODE:--}" "${STATPULSE_DATABASE:--}")" ||
    fail "release.env illisible"
  read -r mode database <<<"$pair"
  [[ "$mode" != - ]] || mode=""
  [[ "$database" != - ]] || database=""
fi
[[ -z "$database" || "$database" =~ ^[a-z_][a-z0-9_]{0,62}$ ]] || fail "STATPULSE_DATABASE invalide (release.env)"
REMOTE="${BACKUP_REMOTE%/}"
prefix=""
if [[ "$mode" == demo ]]; then
  REMOTE="$REMOTE/demo"
  prefix="demo-"
fi

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
name="statpulse-$(date -u +%Y%m%dT%H%M%SZ)-$prefix$LABEL.dump.age"

# pg_dump dans le conteneur PostgreSQL (même version que le serveur), identifiants du conteneur ;
# base de la pile en service (défaut : POSTGRES_DB, version d'avant le mode du serveur)
"$ROOT/server/compose.sh" exec -T -e DB="$database" postgres sh -c \
  'pg_dump -U "$POSTGRES_USER" -d "${DB:-$POSTGRES_DB}" --format=custom --no-owner' \
  | age "${recipients[@]}" -o "$work/$name"

size="$(stat -c %s "$work/$name")"
if (( size < 1024 )); then
  echo "sauvegarde anormalement petite ($size octets)" >&2
  false
fi

rclone copyto "$work/$name" "$REMOTE/$name"
if (( RETENTION > 0 )); then
  # uniquement le dossier des sauvegardes du mode en service, pas ses sous-dossiers
  rclone delete "$REMOTE" --max-depth 1 --min-age "${RETENTION}d" --include "statpulse-*.dump.age"
fi

human="$(numfmt --to=iec "$size")"
echo "sauvegarde $name ($human) copiée vers $REMOTE"
beat "" "sauvegarde $name ($human)"
