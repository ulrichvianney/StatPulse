#!/usr/bin/env bash
# Commande imposée de la clé SSH de la CI (docs/adr/0015). Installée par bootstrap.sh dans
# /usr/local/sbin/statpulse-ssh-gate (propriété de root : la CI ne peut pas la modifier) et
# déclarée dans authorized_keys : command="/usr/local/sbin/statpulse-ssh-gate",restrict ...
# Actions permises, rien d'autre (pas de shell) :
#   put <fichier> <sha256>  contenu sur l'entrée standard ; liste blanche, 512 Ko au plus,
#                           installé seulement si son empreinte SHA-256 est celle annoncée
#                           (un transfert coupé n'installe jamais un fichier tronqué)
#   login <compte>          connexion au registre ghcr.io, jeton sur l'entrée standard
#   deploy <tag> <owner>    server/deploy.sh <tag> (owner : propriétaire des images)
#   logout                  oubli du jeton du registre
set -euo pipefail
ROOT="/opt/statpulse"
read -r action arg third extra <<<"${SSH_ORIGINAL_COMMAND:-}" || true
refuse() { echo "refusé : $*" >&2; exit 1; }
[[ -z "${extra:-}" ]] || refuse "trop d'arguments"

case "${action:-}" in
  put)
    case "${arg:-}" in
      compose.prod.yml | caddy/Caddyfile | server/lib.sh) mode=644 ;;
      server/deploy.sh | server/backup.sh | server/restore.sh | server/compose.sh) mode=755 ;;
      *) refuse "fichier ${arg:-?}" ;;
    esac
    [[ "${third:-}" =~ ^[0-9a-f]{64}$ ]] || refuse "empreinte SHA-256 attendue"
    tmp="$(mktemp "$ROOT/.upload.XXXXXX")"
    trap 'rm -f "$tmp"' EXIT
    head -c 524289 >"$tmp"
    if (($(stat -c %s "$tmp") > 524288)); then
      refuse "fichier trop gros"
    fi
    [[ "$(sha256sum "$tmp" | cut -d' ' -f1)" == "$third" ]] || refuse "empreinte différente (transfert incomplet ?)"
    chmod "$mode" "$tmp"
    mv -f "$tmp" "$ROOT/$arg"
    ;;
  login)
    [[ "${arg:-}" =~ ^[A-Za-z0-9-]{1,39}$ && -z "${third:-}" ]] || refuse "compte"
    docker login ghcr.io -u "$arg" --password-stdin >/dev/null
    ;;
  logout)
    docker logout ghcr.io >/dev/null
    ;;
  deploy)
    [[ "${third:-}" =~ ^[a-z0-9-]{1,39}$ ]] || refuse "propriétaire des images"
    IMAGE_OWNER="$third" exec "$ROOT/server/deploy.sh" "${arg:-}"
    ;;
  *)
    refuse "commande"
    ;;
esac
