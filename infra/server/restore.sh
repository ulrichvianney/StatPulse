#!/usr/bin/env bash
# Restauration d'une sauvegarde (docs/exploitation/production.md).
#
# Toujours d'abord dans une base de TEST, à côté de la production (aucune interruption) :
#   restore.sh --identity /dev/shm/age.txt --latest --target statpulse_restore_test
#   restore.sh --identity /dev/shm/age.txt --file statpulse-20270102T004500Z-nightly.dump.age \
#              --target statpulse_restore_test
#
# Remplacement de la production, en cas de sinistre seulement : --replace-production.
#   1. La sauvegarde est restaurée et vérifiée dans une base à part (<base>_restauration),
#      pendant que la production tourne : une archive illisible ne touche à rien. Sauvegarde
#      d'avant le rôle des bases (docs/adr/0020) : migrée et marquée « production » à ce stade,
#      refus (données de démonstration) sans toucher la production.
#   2. Refus si la production a des lignes de journal plus récentes que la sauvegarde (elles
#      seraient effacées) ou si son journal est illisible, sauf --accept-ledger-loss. Refus
#      aussi pendant un déploiement (verrou de deploy.sh).
#   3. Confirmation (sauf --yes), puis bascule de quelques secondes, site, API et worker
#      arrêtés : la production devient <base>_avant_<date> (gardée) et la restauration prend
#      sa place.
#
# Serveur en démonstration (docs/adr/0020) : sauvegardes lues dans BACKUP_REMOTE/demo,
# restauration en base de test seulement (--replace-production refusé) ; en production, une
# sauvegarde de la démonstration ne remplace jamais la base de production.
#
# La clé privée age n'est lue que pendant la commande : la supprimer du serveur juste après.
# Vérifications : nombre de lignes des tables clés et `statpulse ledger verify` sur la base
# restaurée (--no-verify pour omettre la seconde).
set -Eeuo pipefail
ROOT="${STATPULSE_ROOT:-/opt/statpulse}"
cd "$ROOT"
# shellcheck source=lib.sh
. "$ROOT/server/lib.sh"

identity="" file="" latest="" target="" replace="" yes="" verify=1 accept_loss=""
while (($#)); do
  case "$1" in
    --identity) identity="${2:?}"; shift 2 ;;
    --file) file="${2:?}"; shift 2 ;;
    --latest) latest=1; shift ;;
    --target) target="${2:?}"; shift 2 ;;
    --replace-production) replace=1; shift ;;
    --accept-ledger-loss) accept_loss=1; shift ;;
    --yes) yes=1; shift ;;
    --no-verify) verify=""; shift ;;
    *) echo "option inconnue : $1" >&2; exit 2 ;;
  esac
done

die() { echo "$*" >&2; exit 2; }
compose() { "$ROOT/server/compose.sh" "$@"; }
in_pg() { # $1 : base (variable DB du conteneur) ; $2 : commande du conteneur PostgreSQL
  compose exec -T -e DB="$1" postgres sh -c "$2"
}
query() { # $1 : base ; requête SQL sur l'entrée standard ; valeurs brutes
  in_pg "$1" 'psql -U "$POSTGRES_USER" -d "$DB" -v ON_ERROR_STOP=1 -At -F " : "'
}

[[ -f "$identity" ]] || die "--identity : fichier de clé privée age introuvable"
[[ -n "$file" || -n "$latest" ]] || die "--file <sauvegarde> ou --latest"

# nom réel de la base de production : celui du conteneur, pas une relecture de .env
production_db="$(compose exec -T postgres printenv POSTGRES_DB)" \
  || die "PostgreSQL ne répond pas (server/compose.sh up -d postgres)"
[[ "$production_db" =~ ^[a-z_][a-z0-9_]{0,39}$ ]] || die "POSTGRES_DB inattendu : $production_db"
mode=""
if [[ -f release.env ]]; then
  mode="$(load_env release.env && printf '%s' "${SERVER_MODE:-}")" || die "release.env illisible"
fi
chain=normal
if [[ "$mode" == demo ]]; then
  chain=demo
  [[ -z "$replace" ]] || die "serveur de démonstration : --replace-production est réservé à la production (la démo se remet à zéro avec statpulse demo reset)"
fi
if [[ -n "$replace" ]]; then
  # verrou de deploy.sh, gardé jusqu'à la fin : aucun déploiement ne relance les services
  # pendant la bascule
  deploy_lock "$ROOT" || die "un déploiement est en cours : attendre sa fin (deploy-logs/)"
  [[ "$(query postgres <<<"SELECT count(*) FROM pg_database WHERE datname = '$production_db'")" == 1 ]] \
    || die "base de production « $production_db » absente : la recréer vide (server/compose.sh exec postgres createdb -U <POSTGRES_USER> $production_db), puis relancer"
  target="$production_db"
  staging="${production_db}_restauration"
else
  [[ -n "$target" ]] || die "--target <base de test> (ou --replace-production)"
  [[ "$target" =~ ^[a-z_][a-z0-9_]{0,62}$ ]] || die "nom de base invalide : $target"
  [[ "$target" != "$production_db" ]] || die "la base de production se remplace avec --replace-production"
  case "$target" in
    postgres | template0 | template1 | "${production_db}_demo" | "${production_db}_restauration" | "${production_db}_avant_"*)
      die "base réservée : $target" ;;
  esac
  staging="$target"
fi

work="$(mktemp -d)"
stopped="" # services arrêtés pour la bascule, relancés quoi qu'il arrive
on_exit() {
  local status=$?
  if [[ -n "$stopped" ]]; then
    # shellcheck disable=SC2086
    compose up -d $stopped || echo "!! services non relancés : server/compose.sh up -d" >&2
  fi
  rm -rf "$work"
  exit "$status"
}
trap on_exit EXIT

if [[ -n "$file" && -f "$file" ]]; then
  archive="$file" # copie locale déjà téléchargée
else
  load_env backup.env
  [[ -n "${BACKUP_REMOTE:-}" ]] || die "BACKUP_REMOTE absent de backup.env"
  remote="${BACKUP_REMOTE%/}"
  if [[ "$mode" == demo ]]; then remote="$remote/demo"; fi # dossier du mode en service
  if [[ -n "$latest" ]]; then
    file="$(rclone lsf "$remote" --max-depth 1 --include "statpulse-*.dump.age" | sort | tail -n 1)"
    [[ -n "$file" ]] || die "aucune sauvegarde sur $remote"
  fi
  [[ "$file" =~ ^statpulse-[0-9TZ]+-[A-Za-z0-9._-]+\.dump\.age$ ]] || die "nom de sauvegarde invalide : $file"
  rclone copyto "$remote/$file" "$work/$file"
  archive="$work/$file"
fi
echo "== Sauvegarde : $(basename "$archive") -> base $staging"

in_pg "$staging" 'dropdb --if-exists --force -U "$POSTGRES_USER" "$DB" && createdb -U "$POSTGRES_USER" "$DB"'
age -d -i "$identity" "$archive" \
  | in_pg "$staging" 'pg_restore -U "$POSTGRES_USER" -d "$DB" --no-owner --exit-on-error'

# rôle de la base sauvegardée (docs/adr/0020) ; « - » : sauvegarde d'avant le rôle des bases.
# Il choisit la chaîne vérifiée : une sauvegarde de la démonstration restaurée sur le serveur de
# production (consultation en base de test) voit sa chaîne démo vérifiée, pas une chaîne vide.
saved_role="$(query "$staging" <<<"SELECT CASE WHEN to_regclass('public.server_role') IS NULL THEN '-'
  ELSE coalesce((SELECT role FROM public.server_role WHERE id = 1), '-') END")" || saved_role="?"
case "$saved_role" in
  demo) chain=demo ;;
  production) chain=normal ;;
esac

echo "== Lignes restaurées"
query "$staging" <<'SQL'
SELECT 'users', count(*) FROM users
UNION ALL SELECT 'fixtures', count(*) FROM fixtures
UNION ALL SELECT 'prediction_ledger', count(*) FROM prediction_ledger
UNION ALL SELECT 'ledger_daily_hashes', count(*) FROM ledger_daily_hashes;
SQL
if [[ "$chain" == demo ]]; then
  query "$staging" <<'SQL'
SELECT 'demo.prediction_ledger', count(*) FROM demo.prediction_ledger
UNION ALL SELECT 'demo.ledger_daily_hashes', count(*) FROM demo.ledger_daily_hashes;
SQL
fi
echo "rôle de la base : $saved_role"

if [[ -n "$verify" ]]; then
  echo "== Vérification de la chaîne du journal"
  # mode de la chaîne vérifiée, hors des gardes du serveur (lecture seule, base de restauration)
  compose run --rm --no-deps -e TARGET="$staging" -e CHAIN="$chain" -e STATPULSE_MODE="$chain" \
    -e STATPULSE_SERVER=false -e STATPULSE_REHEARSAL_CLOCK= migrate sh -c \
    'DATABASE_URL="postgresql+asyncpg://$POSTGRES_USER:$POSTGRES_PASSWORD@postgres:5432/$TARGET" statpulse ledger verify --chain "$CHAIN"'
fi

if [[ -z "$replace" ]]; then
  echo "== Restauration terminée dans « $target » (base de test)"
  echo "   à supprimer ensuite : server/compose.sh exec postgres dropdb -U <POSTGRES_USER> $target"
  exit 0
fi

# ------------------------------------------------------------- remplacement de la production
ledger_head() { # $1 : base -> « <dernier seq> <dernier jour scellé> » de la chaîne de production
  local tables head
  tables="$(query "$1" <<<"SELECT (to_regclass('public.prediction_ledger') IS NOT NULL)::int
                          + (to_regclass('public.ledger_daily_hashes') IS NOT NULL)::int")" || return 1
  case "$tables" in
    0) echo "0 -"; return 0 ;; # base sans schéma (serveur neuf) : rien à perdre
    2) ;;
    *) return 1 ;; # une seule des deux tables : schéma abîmé, journal illisible
  esac
  head="$(
    query "$1" <<'SQL'
SELECT (SELECT coalesce(max(seq), 0) FROM public.prediction_ledger)
  || ' ' || (SELECT coalesce(max(day)::text, '-') FROM public.ledger_daily_hashes);
SQL
  )" || return 1
  [[ "$head" =~ ^[0-9]+\ (-|[0-9]{4}-[0-9]{2}-[0-9]{2})$ ]] || return 1
  echo "$head"
}
refuse_replace() { # $1 : motif ; la restauration est retirée, la production reste en place
  in_pg "$staging" 'dropdb --if-exists --force -U "$POSTGRES_USER" "$DB"' || true
  die "!! Refusé : $1"
}
[[ "$saved_role" != demo ]] || refuse_replace "sauvegarde de la démonstration : elle ne remplace jamais la base de production"
[[ "$saved_role" != "?" ]] || refuse_replace "rôle de la sauvegarde restaurée illisible"
if [[ "$saved_role" == - ]]; then
  # sauvegarde d'avant le rôle des bases : sans marque, l'API et le worker refuseraient de
  # démarrer. Migrations puis marque « production » sur la restauration, AVANT la bascule :
  # refusée (base qui contient de la démo), la production reste en place
  echo "== Rôle de la base restaurée : production (sauvegarde d'avant le rôle des bases)"
  compose run --rm --no-deps -e TARGET="$staging" migrate sh -c \
    'export DATABASE_URL="postgresql+asyncpg://$POSTGRES_USER:$POSTGRES_PASSWORD@postgres:5432/$TARGET" && alembic upgrade head && statpulse server claim --role production' ||
    refuse_replace "la restauration ne peut pas devenir la base de production (motif ci-dessus)"
fi
saved_head="$(ledger_head "$staging")" || refuse_replace "journal de la sauvegarde restaurée illisible"
read -r saved_seq saved_day <<<"$saved_head"
if ((saved_seq == 0)); then
  # sinistre : la sauvegarde de nuit d'un serveur neuf (base vide) peut être la plus récente
  echo "!! la sauvegarde $(basename "$archive") ne contient aucune ligne du journal de production : est-ce la bonne ? (--file pour en choisir une autre)" >&2
fi
guard_ledger() { # refuse d'effacer des lignes du journal absentes de la sauvegarde
  local head prod_seq prod_day lost message
  if ! head="$(ledger_head "$production_db")"; then
    [[ -n "$accept_loss" ]] || refuse_replace "journal de la production illisible ; base inutilisable : --accept-ledger-loss pour la remplacer quand même"
    echo "!! journal de la production illisible : remplacement forcé (--accept-ledger-loss)" >&2
    return 0
  fi
  read -r prod_seq prod_day <<<"$head"
  echo "== Journal : production jusqu'à la ligne $prod_seq (scellé : $prod_day), sauvegarde jusqu'à la ligne $saved_seq (scellé : $saved_day)"
  lost="$(ledger_loss "$prod_seq" "$prod_day" "$saved_seq" "$saved_day")" || return 0
  message="la production a $lost ligne(s) de journal plus récente(s) que la sauvegarde (jours scellés jusqu'au $prod_day) : le remplacement les effacerait, jours publiés compris"
  [[ -n "$accept_loss" ]] || refuse_replace "$message. Réservé au sinistre : --accept-ledger-loss pour passer outre."
  echo "!! $message (--accept-ledger-loss)" >&2
}
guard_ledger

if [[ -z "$yes" ]]; then
  read -r -p "Remplacer la base de PRODUCTION « $production_db » par la sauvegarde ? Retapez son nom : " answer
  [[ "$answer" == "$production_db" ]] || die "abandon (la restauration reste dans « $staging »)"
fi

old="${production_db}_avant_$(date -u +%Y%m%d%H%M%S)"
# services qui écrivent (tous sauf postgres, redis et caddy), en marche ou en redémarrage ; une
# erreur de compose arrête ici, avant tout arrêt
services="$(compose ps --services --status running --status restarting)"
stopped="$(grep -Ev '^(postgres|redis|caddy)$' <<<"$services" | tr '\n' ' ' || true)"
if [[ -n "${stopped// /}" ]]; then
  # shellcheck disable=SC2086
  compose stop $stopped
else
  stopped=""
fi
# services arrêtés : plus aucune écriture ; une ligne écrite depuis la première lecture (attente
# de la confirmation comprise) est vue ici (refus : services relancés par on_exit)
guard_ledger
echo "== Bascule : « $production_db » devient « $old », la restauration prend sa place"
query postgres >/dev/null <<SQL
SELECT pg_terminate_backend(pid) FROM pg_stat_activity
WHERE datname IN ('$production_db', '$staging') AND pid <> pg_backend_pid();
BEGIN;
ALTER DATABASE "$production_db" RENAME TO "$old";
ALTER DATABASE "$staging" RENAME TO "$production_db";
COMMIT;
SQL
if [[ -n "$stopped" ]]; then
  # shellcheck disable=SC2086
  compose up -d $stopped
  stopped=""
fi
echo "== Production remplacée par la sauvegarde $(basename "$archive")"
echo "   ancienne base gardée : « $old » (à supprimer une fois tout vérifié :"
echo "   server/compose.sh exec postgres dropdb -U <POSTGRES_USER> $old)"
