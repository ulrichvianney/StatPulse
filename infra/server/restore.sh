#!/usr/bin/env bash
# Restauration d'une sauvegarde (docs/exploitation/production.md). Toujours d'abord dans une
# base de TEST, à côté de la production (aucune interruption) :
#   restore.sh --identity /root/cle-age.txt --latest --target statpulse_restore_test
#   restore.sh --identity /root/cle-age.txt --file statpulse-20270102T023000Z-nightly.dump.age \
#              --target statpulse_restore_test
# Remplacement de la base de production (sinistre) : --replace-production (site, API et worker
# arrêtés pendant l'opération, confirmation demandée sauf --yes).
# La clé privée age n'est lue que pendant la commande : la supprimer du serveur juste après.
# Vérification finale : nombre de lignes des tables clés et `statpulse ledger verify` sur la
# base restaurée (--no-verify pour l'omettre).
set -Eeuo pipefail
ROOT="${STATPULSE_ROOT:-/opt/statpulse}"
cd "$ROOT"

identity="" file="" latest="" target="" replace="" yes="" verify=1
while (($#)); do
  case "$1" in
    --identity) identity="${2:?}"; shift 2 ;;
    --file) file="${2:?}"; shift 2 ;;
    --latest) latest=1; shift ;;
    --target) target="${2:?}"; shift 2 ;;
    --replace-production) replace=1; shift ;;
    --yes) yes=1; shift ;;
    --no-verify) verify=""; shift ;;
    *) echo "option inconnue : $1" >&2; exit 2 ;;
  esac
done

die() { echo "$*" >&2; exit 2; }
env_value() { sed -n "s/^$1=//p" .env | tail -n 1 | sed -e 's/^"\(.*\)"$/\1/' -e "s/^'\(.*\)'$/\1/"; }
compose() { "$ROOT/server/compose.sh" "$@"; }
pg() { # commande dans le conteneur PostgreSQL, base cible dans $TARGET
  compose exec -T -e TARGET="$target" postgres sh -c "$1"
}

[[ -f "$identity" ]] || die "--identity : fichier de clé privée age introuvable"
[[ -n "$file" || -n "$latest" ]] || die "--file <sauvegarde> ou --latest"
production_db="$(env_value POSTGRES_DB)"
[[ -n "$production_db" ]] || die "POSTGRES_DB absent de .env"
if [[ -n "$replace" ]]; then
  target="$production_db"
else
  [[ -n "$target" ]] || die "--target <base de test> (ou --replace-production)"
  [[ "$target" != "$production_db" ]] || die "la base de production se remplace avec --replace-production"
fi
[[ "$target" =~ ^[a-z_][a-z0-9_]{0,62}$ ]] || die "nom de base invalide : $target"

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

if [[ -n "$file" && -f "$file" ]]; then
  archive="$file" # copie locale déjà téléchargée
else
  set -a
  # shellcheck disable=SC1091
  . ./backup.env
  set +a
  : "${BACKUP_REMOTE:?BACKUP_REMOTE absent de backup.env}"
  if [[ -n "$latest" ]]; then
    file="$(rclone lsf "$BACKUP_REMOTE" --include "statpulse-*.dump.age" | sort | tail -n 1)"
    [[ -n "$file" ]] || die "aucune sauvegarde sur $BACKUP_REMOTE"
  fi
  [[ "$file" =~ ^statpulse-[0-9TZ]+-[A-Za-z0-9._-]+\.dump\.age$ ]] || die "nom de sauvegarde invalide : $file"
  rclone copyto "$BACKUP_REMOTE/$file" "$work/$file"
  archive="$work/$file"
fi
echo "== Sauvegarde : $(basename "$archive") -> base $target"

running=""
if [[ -n "$replace" ]]; then
  if [[ -z "$yes" ]]; then
    read -r -p "Remplacer la base de PRODUCTION « $target » ? Retapez son nom : " answer
    [[ "$answer" == "$target" ]] || die "abandon"
  fi
  running="$(compose ps --services --status running | grep -Ev '^(postgres|redis|caddy)$' || true)"
  if [[ -n "$running" ]]; then
    # shellcheck disable=SC2086
    compose stop $running
  fi
fi

pg 'dropdb --if-exists --force -U "$POSTGRES_USER" "$TARGET" && createdb -U "$POSTGRES_USER" "$TARGET"'
age -d -i "$identity" "$archive" \
  | pg 'pg_restore -U "$POSTGRES_USER" -d "$TARGET" --no-owner --exit-on-error'

echo "== Lignes restaurées"
pg 'psql -U "$POSTGRES_USER" -d "$TARGET" -v ON_ERROR_STOP=1 -At -F " : "' <<'SQL'
SELECT 'users', count(*) FROM users
UNION ALL SELECT 'fixtures', count(*) FROM fixtures
UNION ALL SELECT 'prediction_ledger', count(*) FROM prediction_ledger
UNION ALL SELECT 'ledger_daily_hashes', count(*) FROM ledger_daily_hashes;
SQL

if [[ -n "$verify" ]]; then
  echo "== Vérification de la chaîne du journal"
  compose run --rm --no-deps -e TARGET="$target" migrate sh -c \
    'DATABASE_URL="postgresql+asyncpg://$POSTGRES_USER:$POSTGRES_PASSWORD@postgres:5432/$TARGET" statpulse ledger verify --chain normal'
fi

if [[ -n "$running" ]]; then
  # shellcheck disable=SC2086
  compose up -d $running
fi
echo "== Restauration terminée dans « $target »"
[[ -n "$replace" ]] || echo "   base de test à supprimer ensuite : restore.sh n'y touche plus (dropdb $target)"
