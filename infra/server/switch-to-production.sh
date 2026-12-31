#!/usr/bin/env bash
# Bascule du serveur de la démonstration vers la production (docs/adr/0020, section
# « Démonstration puis production » de docs/exploitation/production.md) :
#   1. vérifie : démonstration en service, STATPULSE_BEAT_ENABLED=false (aucun pronostic publié
#      avant la reprise de l'historique), base de production vierge ;
#   2. arrête le site, l'API et le worker (Caddy répond 502 le temps de la bascule) ;
#   3. sauvegarde la base de démonstration hors serveur (BACKUP_REMOTE/demo, étiquette
#      fin-de-demo) : le seul retour arrière une fois la base supprimée ;
#   4. vide Redis : cache des réponses de l'API, files Celery et état des alertes de la démo ;
#   5. passe STATPULSE_SERVER_MODE à production dans .env et remet en service la même version en
#      production (server/deploy.sh <version> --from-demo : migrations sur la base neuve, rôle
#      « production », santé vérifiée jusqu'au /health public) ;
#   6. supprime la base de démonstration, puis vérifie qu'il ne reste aucune donnée de démo.
# Un échec avant l'étape 6 remet la démonstration en service telle qu'elle était (base intacte).
# Les comptes créés pendant la démonstration disparaissent avec sa base.
#
# Usage : switch-to-production.sh [--yes]
set -Eeuo pipefail
trap '' HUP # une session SSH coupée n'interrompt pas la bascule (journal dans deploy-logs/)
ROOT="${STATPULSE_ROOT:-/opt/statpulse}"
cd "$ROOT"
# shellcheck source=lib.sh
. "$ROOT/server/lib.sh"

yes=""
case "${1:-}" in
  "") ;;
  --yes) yes=1 ;;
  *) echo "usage : switch-to-production.sh [--yes]" >&2; exit 2 ;;
esac
die() { echo "!! $*" >&2; exit 2; }
compose() { "$ROOT/server/compose.sh" "$@"; }
query() { # $1 : base ; requête SQL sur l'entrée standard ; valeurs brutes
  compose exec -T -e DB="$1" postgres sh -c 'psql -U "$POSTGRES_USER" -d "$DB" -v ON_ERROR_STOP=1 -At'
}

# même verrou que deploy.sh (hérité par lui, descripteur 9) : ni déploiement ni restauration
# pendant la bascule
deploy_lock "$ROOT" || die "un déploiement est en cours : attendre sa fin (deploy-logs/)"
mkdir -p deploy-logs
exec > >(tee -p -a "deploy-logs/$(date -u +%Y%m%dT%H%M%SZ)-bascule-production.log") 2>&1

[[ -f release.env ]] || die "aucune version en service (release.env absent)"
TAG="$(load_env release.env && printf '%s' "${IMAGE_TAG:-}")"
running_mode="$(load_env release.env && printf '%s' "${SERVER_MODE:-}")"
demo_db="$(load_env release.env && printf '%s' "${STATPULSE_DATABASE:-}")"
env_mode="$(load_env .env && printf '%s' "${STATPULSE_SERVER_MODE:-}")"
base_db="$(load_env .env && printf '%s' "${POSTGRES_DB:-}")"
beat="$(load_env .env && printf '%s' "${STATPULSE_BEAT_ENABLED:-}")"

[[ "$running_mode" == demo ]] || die "le serveur n'est pas en démonstration (en service : ${running_mode:-production}) : rien à basculer"
[[ "$env_mode" == demo || "$env_mode" == production ]] || die "STATPULSE_SERVER_MODE (.env) inattendu : '$env_mode'"
[[ "$base_db" =~ ^[a-z_][a-z0-9_]{0,39}$ ]] || die "POSTGRES_DB (.env) invalide : '$base_db'"
[[ "$demo_db" == "${base_db}_demo" ]] || die "base de démonstration inattendue (release.env) : '$demo_db'"
case "${beat,,}" in
  "" | false | 0 | no | off) ;;
  *) die "STATPULSE_BEAT_ENABLED=false d'abord (.env) : la production ne publie rien avant la reprise de l'historique (docs/adr/0015)" ;;
esac

echo "== Bascule de la démonstration ($TAG, base $demo_db) vers la production (base $base_db)"
[[ "$(query postgres <<<"SELECT count(*) FROM pg_database WHERE datname = '$base_db'")" == 1 ]] ||
  die "base de production « $base_db » absente : la recréer vide (server/compose.sh exec postgres createdb -U <POSTGRES_USER> $base_db), puis relancer"
# vierge (jamais servie), ou déjà marquée « production » par une bascule interrompue
tables="$(query "$base_db" <<<"SELECT count(*) FROM pg_tables WHERE schemaname IN ('public', 'demo')")"
if [[ "$tables" != 0 ]]; then
  role="$(query "$base_db" <<<"SELECT CASE WHEN to_regclass('public.server_role') IS NULL THEN '-'
    ELSE coalesce((SELECT role FROM public.server_role WHERE id = 1), '-') END")"
  [[ "$role" == production ]] ||
    die "la base « $base_db » n'est pas vierge (rôle : $role) : la production démarre sur une base neuve"
  echo "base de production déjà préparée par une bascule interrompue : reprise"
fi

if [[ -z "$yes" ]]; then
  echo "La démonstration va être sauvegardée puis SUPPRIMÉE (comptes, pronostics, horloge démo)."
  read -r -p "Retapez « production » pour continuer : " answer
  [[ "$answer" == production ]] || die "abandon : rien n'a changé"
fi

cp release.env release.env.demo
cp -p .env .env.demo
# retour à la démo : .env en mode démo, même si l'exploitant l'avait déjà passé en production
sed -i 's/^STATPULSE_SERVER_MODE=.*/STATPULSE_SERVER_MODE=demo/' .env.demo
# jeton de la bascule : deploy.sh n'accepte --from-demo que de ce script (sauvegarde, Redis
# vidé, tâches planifiées coupées, base vierge vérifiés ici)
(umask 077 && od -An -N16 -tx1 /dev/urandom | tr -d ' \n' >.switch-token)
STATPULSE_SWITCH_TOKEN="$(cat .switch-token)"
export STATPULSE_SWITCH_TOKEN
stage="demo" # demo : la démonstration peut revenir telle quelle ; production : base supprimée
back_to_demo() {
  local status=$?
  trap - EXIT
  set +e
  rm -f .switch-token
  ((status != 0)) || exit 0
  if [[ "$stage" == demo ]]; then
    echo "!! Bascule interrompue : retour à la démonstration ($TAG, base $demo_db)" >&2
    cp -p .env.demo .env && mv release.env.demo release.env
    if compose up -d --remove-orphans --wait --wait-timeout 360; then
      echo "!! démonstration remise en service ; corriger la cause, puis relancer la bascule" >&2
    else
      echo "!! démonstration relancée mais pas encore saine : server/compose.sh ps" >&2
    fi
    rm -f .env.demo
  else
    echo "!! production en service, mais la fin de la bascule a échoué : relancer les vérifications (docs/exploitation/production.md)" >&2
  fi
  printf '%s ÉCHEC bascule vers la production (%s)\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$stage" >>releases.log
  exit "$status"
}
trap back_to_demo EXIT

echo "== Arrêt du site, de l'API et du worker"
compose stop web api worker

echo "== Sauvegarde de la démonstration (BACKUP_REMOTE/demo)"
"$ROOT/server/backup.sh" fin-de-demo

echo "== Redis vidé (cache de l'API, files Celery, alertes de la démonstration)"
compose exec -T redis redis-cli FLUSHALL

echo "== Mode production (.env)"
if grep -q '^STATPULSE_SERVER_MODE=' .env; then
  sed -i 's/^STATPULSE_SERVER_MODE=.*/STATPULSE_SERVER_MODE=production/' .env
else
  printf '\nSTATPULSE_SERVER_MODE=production\n' >>.env
fi

echo "== Mise en service de la production ($TAG)"
"$ROOT/server/deploy.sh" "$TAG" --from-demo

stage="production"
rm -f release.env.demo .env.demo .switch-token
echo "== Base de démonstration supprimée ($demo_db)"
compose exec -T -e DB="$demo_db" postgres sh -c 'dropdb --force -U "$POSTGRES_USER" "$DB"'

echo "== Vérifications"
left="$(query postgres <<<"SELECT count(*) FROM pg_database WHERE datname = '$demo_db'")"
[[ "$left" == 0 ]] || { echo "!! base de démonstration $demo_db encore présente" >&2; exit 1; }
compose exec -T api statpulse server status --expect production --no-demo-data
printf '%s bascule de la démonstration vers la production (%s)\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$TAG" >>releases.log
trap - EXIT
echo "== Production en service ($TAG), tâches planifiées coupées (STATPULSE_BEAT_ENABLED=false)"
echo "   sauvegarde de la démonstration gardée dans BACKUP_REMOTE/demo (étiquette fin-de-demo)"
echo "   images de la version d'avant la démonstration supprimées : retour arrière par le registre seulement"
