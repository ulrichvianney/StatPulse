#!/usr/bin/env bash
# Met en service une version déjà construite par la CI (docs/adr/0015) :
#   1. vérifie le Caddyfile et tire les images de la version (registre) ;
#   2. sauvegarde la base hors serveur (obligatoire dès la deuxième version) ;
#   3. applique les migrations Alembic (sauf retour vers une version antérieure) et marque la
#      base pour le mode du serveur (statpulse server claim, docs/adr/0020) ;
#   4. redémarre les services sur la nouvelle version et recharge Caddy ;
#   5. vérifie la santé (conteneurs, puis /health public en HTTPS).
# Au moindre échec, les fichiers de la version précédente (compose.prod.yml, Caddyfile) sont
# remis en place et, si les conteneurs ont été touchés, ils reviennent à cette version. La
# base garde ses migrations : elles doivent rester compatibles avec la version précédente
# (expand/contract).
# Un seul déploiement à la fois ; une session SSH coupée ne l'interrompt pas (journal complet
# dans deploy-logs/, résumé dans releases.log).
#
# Mode du serveur (docs/adr/0020) : STATPULSE_SERVER_MODE du .env, choisi explicitement, demo
# (démonstration sur la base <POSTGRES_DB>_demo) ou production (base POSTGRES_DB). Un serveur en
# production ne repasse jamais en démonstration ; la démonstration ne passe en production que par
# server/switch-to-production.sh, qui appelle ce script avec --from-demo.
#
# Usage : deploy.sh v1.2.3          (CI, ou retour arrière manuel : deploy.sh v1.2.2)
set -Eeuo pipefail
trap '' HUP # avant tout : hérité par tee et par les commandes lancées
TAG="${1:-}"
FROM_DEMO=""
case "${2:-}" in
  "") ;;
  --from-demo) FROM_DEMO=1 ;;
  *) echo "usage : deploy.sh vX.Y.Z [--from-demo]" >&2; exit 2 ;;
esac
ROOT="${STATPULSE_ROOT:-/opt/statpulse}"
cd "$ROOT"
# shellcheck source=lib.sh
. "$ROOT/server/lib.sh"

if ! [[ "$TAG" =~ ^v[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?$ ]]; then
  echo "usage : deploy.sh vX.Y.Z (version invalide : '$TAG')" >&2
  exit 2
fi

deploy_lock "$ROOT" || { echo "un déploiement est déjà en cours" >&2; exit 1; }

# journal complet : tee -p continue d'écrire le fichier si la session SSH disparaît
mkdir -p deploy-logs releases
exec > >(tee -p -a "deploy-logs/$(date -u +%Y%m%dT%H%M%SZ)-$TAG.log") 2>&1
# shellcheck disable=SC2012
ls -1t deploy-logs/*.log 2>/dev/null | tail -n +21 | xargs -r rm -f || true

PREVIOUS="" OWNER_FROM_FILE="" PREVIOUS_MODE="" PREVIOUS_DB=""
if [[ -f release.env ]]; then
  PREVIOUS="$(load_env release.env && printf '%s' "${IMAGE_TAG:-}")" || exit 1
  OWNER_FROM_FILE="$(load_env release.env && printf '%s' "${IMAGE_OWNER:-}")" || exit 1
  PREVIOUS_MODE="$(load_env release.env && printf '%s' "${SERVER_MODE:-}")" || exit 1
  PREVIOUS_DB="$(load_env release.env && printf '%s' "${STATPULSE_DATABASE:-}")" || exit 1
fi
# version en service d'avant le mode du serveur (docs/adr/0020) : c'était la production
if [[ -n "$PREVIOUS" && -z "$PREVIOUS_MODE" ]]; then PREVIOUS_MODE=production; fi
export IMAGE_OWNER="${IMAGE_OWNER:-$OWNER_FROM_FILE}"
export REGISTRY="${REGISTRY:-ghcr.io}"
MODE="$(load_env .env && printf '%s' "${STATPULSE_SERVER_MODE:-}")" || exit 1
BASE_DB="$(load_env .env && printf '%s' "${POSTGRES_DB:-}")" || exit 1

compose() { docker compose --env-file .env -f compose.prod.yml "$@"; }
write_release() { # $1 version, $2 mode, $3 base : server/compose.sh (journaux, sauvegarde) les suit
  printf 'IMAGE_TAG=%s\nIMAGE_OWNER=%s\nREGISTRY=%s\nSERVER_MODE=%s\nSTATPULSE_DATABASE=%s\n' \
    "$1" "$IMAGE_OWNER" "$REGISTRY" "$2" "$3" >release.env.tmp
  mv release.env.tmp release.env
}
caddy_reload() { # le Caddyfile est monté par son dossier : la nouvelle version est visible
  local _
  for _ in 1 2 3 4 5 6 7 8 9 10; do # Caddy tout juste relancé : API d'administration pas prête
    compose exec -T caddy caddy reload --config /etc/caddy/Caddyfile --adapter caddyfile && return 0
    sleep 3
  done
  return 1
}
now() { date -u +%Y-%m-%dT%H:%M:%SZ; }

stage="files" # files : seuls les fichiers ont changé ; containers : conteneurs relancés
rollback() {
  local status=$?
  trap - EXIT
  set +e # le retour arrière va jusqu'au bout, même si une étape échoue
  ((status != 0)) || exit 0
  echo "!! Échec du déploiement de $TAG" >&2
  local running="$TAG (en échec)"
  if [[ "$stage" == "files" ]]; then running="${PREVIOUS:-aucune}"; fi
  if [[ -n "$PREVIOUS" && "$PREVIOUS" != "$TAG" ]]; then
    if [[ -d "releases/$PREVIOUS" ]]; then
      cp "releases/$PREVIOUS/compose.prod.yml" compose.prod.yml
      cp "releases/$PREVIOUS/Caddyfile" caddy/Caddyfile
      echo "!! Fichiers de $PREVIOUS remis en place" >&2
    else
      echo "!! Fichiers de $PREVIOUS introuvables (releases/) : ceux de $TAG restent" >&2
    fi
    if [[ "$stage" == "containers" ]]; then
      echo "!! Retour des conteneurs à $PREVIOUS (la base garde ses migrations)" >&2
      export IMAGE_TAG="$PREVIOUS" STATPULSE_DATABASE="${PREVIOUS_DB:-$STATPULSE_DATABASE}"
      write_release "$PREVIOUS" "${PREVIOUS_MODE:-$MODE}" "$STATPULSE_DATABASE"
      if compose up -d --remove-orphans && caddy_reload; then
        running="$PREVIOUS"
      else
        echo "!! Retour arrière incomplet : intervenir à la main (server/compose.sh ps)" >&2
      fi
    fi
  fi
  printf '%s ÉCHEC %s (en service : %s)\n' "$(now)" "$TAG" "$running" >>releases.log
  exit "$status"
}
trap rollback EXIT # dès ici, un échec remet compose.prod.yml et le Caddyfile de la version précédente

if [[ -z "$IMAGE_OWNER" ]]; then
  echo "IMAGE_OWNER inconnu (propriétaire du dépôt GitHub, en minuscules)" >&2
  exit 2
fi

case "$MODE" in
  demo | production) ;;
  *)
    echo "STATPULSE_SERVER_MODE (.env) : « demo » ou « production », à choisir explicitement (docs/exploitation/production.md)" >&2
    exit 2
    ;;
esac
[[ "$BASE_DB" =~ ^[a-z_][a-z0-9_]{0,39}$ ]] || { echo "POSTGRES_DB (.env) invalide : '$BASE_DB'" >&2; exit 2; }
DATABASE="$BASE_DB"
if [[ "$MODE" == demo ]]; then DATABASE="${BASE_DB}_demo"; fi
if [[ -n "$FROM_DEMO" ]]; then
  # bascule (switch-to-production.sh) : même version, base de production neuve
  token=""
  if [[ -f .switch-token ]]; then token="$(cat .switch-token)"; fi
  if [[ "$PREVIOUS_MODE" != demo || "$MODE" != production || "$PREVIOUS" != "$TAG" ||
    -z "$token" || "${STATPULSE_SWITCH_TOKEN:-}" != "$token" ]]; then
    echo "--from-demo : réservé à server/switch-to-production.sh (démonstration en service en $TAG)" >&2
    exit 2
  fi
elif [[ -n "$PREVIOUS_MODE" && "$PREVIOUS_MODE" != "$MODE" ]]; then
  if [[ "$PREVIOUS_MODE" == production ]]; then
    echo "serveur en production : il ne repasse jamais en démonstration (STATPULSE_SERVER_MODE=production dans .env)" >&2
  else
    echo "serveur en démonstration : la production démarre par server/switch-to-production.sh (sauvegarde puis suppression de la base de démonstration), pas par un déploiement" >&2
  fi
  exit 2
fi
export STATPULSE_DATABASE="$DATABASE"

echo "== Version demandée : $TAG (en service : ${PREVIOUS:-aucune}), mode $MODE, base $DATABASE"
export IMAGE_TAG="$TAG"

echo "== Caddyfile"
compose run --rm --no-deps -T caddy caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile

echo "== Images"
if ! compose pull --quiet; then
  # registre injoignable ou paquets privés sans connexion : images déjà présentes ?
  for name in api worker web; do
    docker image inspect "$REGISTRY/$IMAGE_OWNER/statpulse-$name:$TAG" >/dev/null 2>&1 || {
      echo "image statpulse-$name:$TAG introuvable (ni sur le registre, ni en local)" >&2
      exit 1
    }
  done
  echo "registre injoignable : images locales de $TAG utilisées"
fi

# PostgreSQL démarré s'il est arrêté, jamais recréé (--no-recreate) : sa nouvelle définition
# (image, options) ne s'applique qu'à la mise en service, que couvre le retour arrière ; les
# migrations le trouvent prêt (run --no-deps, qui ne touche pas à ses dépendances)
compose up -d --no-recreate --wait --wait-timeout 180 postgres
if [[ "$MODE" == demo ]]; then
  # base dédiée à la démonstration, à côté de la base de production (vide tant qu'elle sert)
  compose exec -T -e DB="$DATABASE" postgres sh -c '
    if psql -U "$POSTGRES_USER" -d "$DB" -Atc "SELECT 1" >/dev/null 2>&1; then
      echo "base de démonstration $DB présente"
    else
      createdb -U "$POSTGRES_USER" "$DB" && echo "base de démonstration $DB créée"
    fi'
fi
if [[ -n "$FROM_DEMO" ]]; then
  echo "== Sauvegarde avant migration : aucune (bascule : base de production neuve, démonstration sauvegardée par switch-to-production.sh)"
elif [[ -n "$PREVIOUS" ]]; then
  # une version a déjà tourné : pas de migration sans sauvegarde fraîche hors serveur
  echo "== Sauvegarde avant migration"
  server/backup.sh "pre-$TAG" || {
    echo "!! Sauvegarde impossible : déploiement annulé (vérifier backup.env)" >&2
    exit 1
  }
else
  echo "== Sauvegarde avant migration : aucune (première version, base vide)"
fi

older() { # vrai si la version $1 est antérieure à $2 (X.Y.Z comparés, suffixes -rc… ignorés)
  local a="${1%%-*}" b="${2%%-*}"
  [[ "$a" != "$b" && "$(printf '%s\n' "$a" "$b" | sort -V | head -n 1)" == "$a" ]]
}
if [[ -n "$PREVIOUS" ]] && older "$TAG" "$PREVIOUS"; then
  # retour arrière : l'ancienne version ne connaît pas les migrations plus récentes ; la base
  # reste au schéma de $PREVIOUS, compatible avec elle (migrations expand/contract)
  echo "== Migrations : aucune (retour arrière de $PREVIOUS vers $TAG)"
else
  echo "== Migrations"
  compose run --rm --no-deps migrate
  # rôle de la base : écrit au premier déploiement, refusé si la base est celle de l'autre mode
  # (l'API et le worker le vérifient au démarrage ; une version plus ancienne l'ignore)
  echo "== Rôle de la base : $MODE"
  compose run --rm --no-deps migrate statpulse server claim --role "$MODE"
fi

echo "== Mise en service"
stage="containers"
write_release "$TAG" "$MODE" "$DATABASE"
compose up -d --remove-orphans
caddy_reload

healthy() { # vrai quand api, worker et web sont « healthy »
  local name id state
  for name in api worker web; do
    id="$(compose ps -q "$name")"
    [[ -n "$id" ]] || return 1
    state="$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$id")"
    [[ "$state" == "healthy" ]] || return 1
  done
}

ok=""
for _ in $(seq 1 36); do # jusqu'à 6 minutes (le contrôle du worker passe toutes les 60 s)
  if healthy; then ok=1; break; fi
  sleep 10
done

API_DOMAIN="$(compose exec -T caddy printenv API_DOMAIN 2>/dev/null || true)"
if [[ -n "$ok" && -n "$API_DOMAIN" ]]; then
  for _ in $(seq 1 12); do # certificat HTTPS éventuellement en cours d'émission
    if curl -fsS -m 10 "https://$API_DOMAIN/health" >/dev/null; then ok=2; break; fi
    sleep 10
  done
fi

if [[ "$ok" != "2" ]]; then
  echo "!! Santé KO pour $TAG" >&2
  compose ps >&2 || true
  exit 1 # retour arrière : rollback
fi

# fichiers de cette version, pour un retour arrière ultérieur (10 dernières versions)
mkdir -p "releases/$TAG"
cp compose.prod.yml "releases/$TAG/compose.prod.yml"
cp caddy/Caddyfile "releases/$TAG/Caddyfile"
# shellcheck disable=SC2012
ls -1dt releases/v*/ 2>/dev/null | tail -n +11 | xargs -r rm -rf || true
printf '%s %s (précédente : %s)\n' "$(now)" "$TAG" "${PREVIOUS:-aucune}" >>releases.log
trap - EXIT

# Disque : on garde les images de cette version et de la précédente (retour arrière possible
# même sans registre), les autres versions sont supprimées.
keep="$TAG|${PREVIOUS:-$TAG}"
docker image ls --format '{{.Repository}}:{{.Tag}}' --filter "reference=$REGISTRY/$IMAGE_OWNER/statpulse-*" \
  | grep -Ev ":(${keep//./\\.})$" | xargs -r docker image rm >/dev/null 2>&1 || true
docker image prune -f >/dev/null || true
echo "== $TAG en service"
