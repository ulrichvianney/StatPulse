#!/usr/bin/env bash
# Commande imposée de la clé SSH de la CI (docs/adr/0015). Installée par bootstrap.sh dans
# /usr/local/sbin/statpulse-ssh-gate (propriété de root : la CI ne peut pas la modifier) et
# déclarée dans authorized_keys : command="/usr/local/sbin/statpulse-ssh-gate",restrict ...
# Actions permises, rien d'autre (pas de shell) :
#   put <fichier> <sha256>  contenu sur l'entrée standard ; liste blanche, 512 Ko au plus,
#                           gardé seulement si son empreinte SHA-256 est celle annoncée (un
#                           transfert coupé ne laisse jamais de fichier tronqué). Déposé dans
#                           incoming/ : rien ne change sur le serveur avant `deploy`
#   login <compte>          connexion au registre ghcr.io, jeton sur l'entrée standard
#   deploy <tag> <owner>    met en place les fichiers déposés, puis server/deploy.sh <tag>
#                           (owner : propriétaire des images), qui remet compose.prod.yml et
#                           le Caddyfile de la version précédente en cas d'échec
#   logout                  oubli du jeton du registre
# put et deploy prennent le verrou des déploiements : refusés pendant un déploiement.
set -euo pipefail
ROOT="/opt/statpulse"
read -r action arg third extra <<<"${SSH_ORIGINAL_COMMAND:-}" || true
refuse() { echo "refusé : $*" >&2; exit 1; }
[[ -z "${extra:-}" ]] || refuse "trop d'arguments"

# fichiers acceptés et leurs droits
declare -A MODES=(
  [compose.prod.yml]=644 [caddy/Caddyfile]=644 [server/lib.sh]=644
  [server/deploy.sh]=755 [server/backup.sh]=755 [server/restore.sh]=755 [server/compose.sh]=755
  [server/switch-to-production.sh]=755
)
lock() { # verrou de server/deploy.sh (même fichier)
  exec 9>"$ROOT/.deploy.lock"
  flock -n 9 || refuse "un déploiement est en cours"
}

case "${action:-}" in
  put)
    [[ -n "${arg:-}" && -n "${MODES[$arg]:-}" ]] || refuse "fichier ${arg:-?}"
    [[ "${third:-}" =~ ^[0-9a-f]{64}$ ]] || refuse "empreinte SHA-256 attendue"
    lock
    mkdir -p "$ROOT/incoming/$(dirname "$arg")"
    tmp="$(mktemp "$ROOT/incoming/.upload.XXXXXX")"
    trap 'rm -f "$tmp"' EXIT
    head -c 524289 >"$tmp"
    if (($(stat -c %s "$tmp") > 524288)); then
      refuse "fichier trop gros"
    fi
    [[ "$(sha256sum "$tmp" | cut -d' ' -f1)" == "$third" ]] || refuse "empreinte différente (transfert incomplet ?)"
    chmod "${MODES[$arg]}" "$tmp"
    mv -f "$tmp" "$ROOT/incoming/$arg"
    ;;
  login)
    [[ "${arg:-}" =~ ^[A-Za-z0-9-]{1,39}$ && -z "${third:-}" ]] || refuse "compte"
    docker login ghcr.io -u "$arg" --password-stdin >/dev/null
    ;;
  logout)
    docker logout ghcr.io >/dev/null
    ;;
  deploy)
    # vérifiés avant toute mise en place (deploy.sh refuserait trop tard : fichiers changés)
    [[ "${arg:-}" =~ ^v[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?$ ]] || refuse "version"
    [[ "${third:-}" =~ ^[a-z0-9-]{1,39}$ ]] || refuse "propriétaire des images"
    lock
    for f in "${!MODES[@]}"; do
      if [[ -f "$ROOT/incoming/$f" ]]; then
        mkdir -p "$(dirname "$ROOT/$f")"
        mv -f "$ROOT/incoming/$f" "$ROOT/$f"
      fi
    done
    # deploy.sh hérite du descripteur 9 et garde le verrou sans le relâcher (deploy_lock)
    IMAGE_OWNER="$third" exec "$ROOT/server/deploy.sh" "$arg"
    ;;
  *)
    refuse "commande"
    ;;
esac
