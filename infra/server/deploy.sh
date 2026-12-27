#!/usr/bin/env bash
# Met en service une version déjà construite par la CI (docs/adr/0015) :
#   1. tire les images de la version (registre) ;
#   2. sauvegarde la base hors serveur (dès qu'elle tourne : obligatoire) ;
#   3. applique les migrations Alembic (sauf retour vers une version antérieure) ;
#   4. redémarre les services sur la nouvelle version ;
#   5. vérifie la santé (conteneurs, puis /health public en HTTPS).
# Si la santé échoue, les conteneurs reviennent à la version précédente (la base, elle, garde
# ses migrations : elles doivent rester compatibles avec la version précédente).
#
# Usage : deploy.sh v1.2.3          (CI, ou retour arrière manuel : deploy.sh v1.2.2)
set -Eeuo pipefail
TAG="${1:-}"
ROOT="${STATPULSE_ROOT:-/opt/statpulse}"
cd "$ROOT"

if ! [[ "$TAG" =~ ^v[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?$ ]]; then
  echo "usage : deploy.sh vX.Y.Z (version invalide : '$TAG')" >&2
  exit 2
fi

env_value() { # lit une variable de .env sans l'exécuter (un .env n'est pas un script shell)
  sed -n "s/^$1=//p" .env | tail -n 1 | sed -e 's/^"\(.*\)"$/\1/' -e "s/^'\(.*\)'$/\1/"
}

PREVIOUS=""
if [[ -f release.env ]]; then
  PREVIOUS="$(sed -n 's/^IMAGE_TAG=//p' release.env | tail -n 1)"
  OWNER_FROM_FILE="$(sed -n 's/^IMAGE_OWNER=//p' release.env | tail -n 1)"
fi
export IMAGE_OWNER="${IMAGE_OWNER:-${OWNER_FROM_FILE:-}}"
export REGISTRY="${REGISTRY:-ghcr.io}"
if [[ -z "$IMAGE_OWNER" ]]; then
  echo "IMAGE_OWNER inconnu (propriétaire du dépôt GitHub, en minuscules)" >&2
  exit 2
fi

compose() { docker compose --env-file .env -f compose.prod.yml "$@"; }

echo "== Version demandée : $TAG (en service : ${PREVIOUS:-aucune})"
export IMAGE_TAG="$TAG"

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

if [[ -z "$(compose ps -q --status running postgres)" ]]; then
  echo "== Sauvegarde avant migration : aucune base en service (premier déploiement)"
else
  # obligatoire dès que la base tourne : pas de migration sans sauvegarde fraîche hors serveur
  echo "== Sauvegarde avant migration"
  server/backup.sh "pre-$TAG" || {
    echo "!! Sauvegarde impossible : déploiement annulé (vérifier backup.env)" >&2
    exit 1
  }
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
  compose run --rm migrate
fi

echo "== Mise en service"
compose up -d --remove-orphans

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

API_DOMAIN="$(env_value API_DOMAIN)"
if [[ -n "$ok" && -n "$API_DOMAIN" ]]; then
  for _ in $(seq 1 12); do # certificat HTTPS éventuellement en cours d'émission
    if curl -fsS -m 10 "https://$API_DOMAIN/health" >/dev/null; then ok=2; break; fi
    sleep 10
  done
fi

if [[ "$ok" != "2" ]]; then
  echo "!! Santé KO pour $TAG" >&2
  compose ps >&2 || true
  if [[ -n "$PREVIOUS" && "$PREVIOUS" != "$TAG" ]]; then
    echo "!! Retour des conteneurs à $PREVIOUS (la base garde ses migrations)" >&2
    export IMAGE_TAG="$PREVIOUS"
    compose up -d --remove-orphans
  fi
  exit 1
fi

printf 'IMAGE_TAG=%s\nIMAGE_OWNER=%s\nREGISTRY=%s\n' "$TAG" "$IMAGE_OWNER" "$REGISTRY" > release.env.tmp
mv release.env.tmp release.env
printf '%s %s (précédente : %s)\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$TAG" "${PREVIOUS:-aucune}" >> releases.log

# Disque : on garde les images de cette version et de la précédente (retour arrière possible
# même sans registre), les autres versions sont supprimées.
keep="$TAG|${PREVIOUS:-$TAG}"
docker image ls --format '{{.Repository}}:{{.Tag}}' --filter "reference=$REGISTRY/$IMAGE_OWNER/statpulse-*" \
  | grep -Ev ":(${keep//./\\.})$" | xargs -r docker image rm >/dev/null 2>&1 || true
docker image prune -f >/dev/null
echo "== $TAG en service"
