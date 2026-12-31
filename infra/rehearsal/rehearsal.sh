#!/usr/bin/env bash
# Répétition générale locale (phase 6 bis, docs/exploitation/repetition.md). Rien n'est déployé
# ni acheté : la pile tourne sur ce poste, dans infra/compose.rehearsal.yml.
#   - un « VPS » Ubuntu 24.04 préparé par infra/server/bootstrap.sh, tel quel ;
#   - la pile de production (compose.prod.yml, scripts de infra/server) mise en service par les
#     étapes SSH du workflow de déploiement, avec la clé de CI et la commande imposée ;
#   - des remplaçants locaux pour API-Sports, GitHub, la surveillance, le SMTP et le S3.
#
# Depuis la racine du dépôt (Git Bash sous Windows, ou Linux), Docker démarré :
#   infra/rehearsal/rehearsal.sh up                  remplaçants et VPS démarrés
#   infra/rehearsal/rehearsal.sh bootstrap           bootstrap.sh dans le VPS, .env et backup.env
#   infra/rehearsal/rehearsal.sh images vX.Y.Z       images construites comme en CI, chargées
#   infra/rehearsal/rehearsal.sh deploy vX.Y.Z       déploiement par SSH, comme la CI
#   infra/rehearsal/rehearsal.sh vps <commande>      commande dans /opt/statpulse, compte deploy
#   infra/rehearsal/rehearsal.sh root <commande>     commande en root dans le VPS
#   infra/rehearsal/rehearsal.sh clock <heure> [v]   heure de production pilotée (simulateur aussi),
#                                                    vitesse 1 à 60 ; clock real : heure réelle
#   infra/rehearsal/rehearsal.sh status | down | reset --yes
#
# Secrets, clés SSH et age (privées) : STATPULSE_REHEARSAL_HOME (défaut ~/.statpulse-rehearsal),
# hors du dépôt. Les secrets de l'application sont tirés DANS le VPS, comme sur le serveur.
# Réponses réelles du plan gratuit pour le simulateur : MOCK_API_SPORTS_SOURCE_DIR=<dossier hors
# du dépôt> au moment de `up` (sinon : fixtures synthétiques).
# Mode du serveur écrit dans le .env du VPS par `bootstrap` : STATPULSE_REHEARSAL_SERVER_MODE=demo
# pour répéter la démonstration puis la bascule (défaut : production).
set -Eeuo pipefail
export MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL='*' # Git Bash : chemins des conteneurs tels quels

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd -P)"
HOME_R="${STATPULSE_REHEARSAL_HOME:-$HOME/.statpulse-rehearsal}"
OWNER=statpulse-rehearsal # propriétaire des images (ghcr.io/<owner>/statpulse-*)
SITE_DOMAIN=statpulse.localhost
API_DOMAIN=api.statpulse.localhost
TAG_RE='^v[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?$'

die() { printf '!! %s\n' "$*" >&2; exit 1; }
# chemin lisible par le client Docker (sous Windows : C:/..., sans conversion de Git Bash)
host_path() { if command -v cygpath >/dev/null; then cygpath -m "$1"; else printf '%s' "$1"; fi; }
step() { printf '\n== %s\n' "$*"; }
rand() { od -An -N"${1:-32}" -tx1 /dev/urandom | tr -d ' \n'; }
inside_repo() { # vrai si le dossier $1 (existant) est dans le dépôt
  local real
  real="$(cd "$1" && pwd -P)"
  [[ "$real/" == "$REPO/"* ]]
}

mkdir -p "$HOME_R/keys"
chmod 700 "$HOME_R" "$HOME_R/keys" 2>/dev/null || true
inside_repo "$HOME_R" && die "STATPULSE_REHEARSAL_HOME est dans le dépôt : secrets interdits ici"
STACK_ENV="$HOME_R/stack.env"

compose() {
  docker compose --env-file "$(host_path "$STACK_ENV")" \
    -f "$(host_path "$REPO/infra/compose.rehearsal.yml")" "$@"
}
tty_flag() { [[ -t 0 && -t 1 ]] && printf -- '-it' || printf -- '-T'; }
as_root() { compose exec -T vps "$@"; }
as_deploy() { compose exec -T -u deploy -w /opt/statpulse vps "$@"; }
AGE_IMAGE=statpulse-rehearsal-age:dev
age_tool() { # age dans un conteneur jetable, sans réseau, hors du VPS
  if ! docker image inspect "$AGE_IMAGE" >/dev/null 2>&1; then
    printf 'FROM alpine:3.21\nRUN apk add --no-cache age\nUSER 65532\n' |
      docker build -q -t "$AGE_IMAGE" - >/dev/null
  fi
  docker run --rm -i --network none "$AGE_IMAGE" "$@"
}

wait_vps() {
  local state _
  for _ in $(seq 1 60); do
    state="$(as_root systemctl is-system-running 2>/dev/null || true)"
    state="${state//$'\r'/}"
    if [[ "$state" == running || "$state" == degraded ]]; then
      [[ "$state" == running ]] || as_root systemctl --failed --no-legend || true
      return 0
    fi
    sleep 2
  done
  die "le VPS ne démarre pas (état : ${state:-inconnu})"
}

# ------------------------------------------------------------------------------------------ up
cmd_up() {
  if [[ ! -f "$STACK_ENV" ]]; then
    local password
    password="$(rand 24)"
    (umask 077 && printf 'MINIO_ROOT_USER=statpulse-rehearsal\nMINIO_ROOT_PASSWORD=%s\n' "$password" >"$STACK_ENV")
  fi
  if [[ -n "${MOCK_API_SPORTS_SOURCE_DIR:-}" ]]; then
    [[ -d "$MOCK_API_SPORTS_SOURCE_DIR" ]] || die "MOCK_API_SPORTS_SOURCE_DIR introuvable"
    # chemin absolu : Compose résoudrait un chemin relatif depuis infra/, pas depuis ici
    MOCK_API_SPORTS_SOURCE_DIR="$(cd "$MOCK_API_SPORTS_SOURCE_DIR" && pwd -P)"
    inside_repo "$MOCK_API_SPORTS_SOURCE_DIR" && die "données du fournisseur interdites dans le dépôt"
    MOCK_API_SPORTS_SOURCE_DIR="$(host_path "$MOCK_API_SPORTS_SOURCE_DIR")"
    export MOCK_API_SPORTS_SOURCE_DIR MOCK_API_SPORTS_SOURCE=/source
    echo "simulateur : réponses lues dans MOCK_API_SPORTS_SOURCE_DIR (lecture seule)"
  else
    export MOCK_API_SPORTS_SOURCE=""
    echo "simulateur : fixtures synthétiques (MOCK_API_SPORTS_SOURCE_DIR non défini)"
  fi
  step "Remplaçants et VPS"
  compose up -d --build --wait
  wait_vps
  sync_sim_clock
  compose ps --format 'table {{.Service}}\t{{.Status}}'
}

# ----------------------------------------------------------------------------------- bootstrap
cmd_bootstrap() {
  wait_vps
  local k
  for k in admin ci; do
    [[ -f "$HOME_R/keys/$k" ]] || ssh-keygen -q -t ed25519 -N '' -C "statpulse-rehearsal-$k" -f "$HOME_R/keys/$k"
  done

  step "infra/server copié dans le VPS (comme scp sur le serveur)"
  tar -C "$REPO/infra/server" -cf - . |
    as_root sh -c 'rm -rf /root/infra-server && mkdir -m 700 /root/infra-server && tar -C /root/infra-server -xf -'

  step "bootstrap.sh (root)"
  compose exec -T -e ADMIN_SSH_KEY="$(cat "$HOME_R/keys/admin.pub")" \
    -e CI_SSH_KEY="$(cat "$HOME_R/keys/ci.pub")" -e SWAP_SIZE=0 -e AUTO_REBOOT=false \
    vps bash /root/infra-server/bootstrap.sh

  # empreinte de la clé d'hôte lue sur la machine elle-même (DEPLOY_KNOWN_HOSTS de la CI)
  local hostkey
  hostkey="$(as_root cat /etc/ssh/ssh_host_ed25519_key.pub | tr -d '\r')"
  [[ "$hostkey" == "ssh-ed25519 "* ]] || die "clé d'hôte SSH du VPS illisible"
  printf '[127.0.0.1]:2222 %s\n' "$hostkey" >"$HOME_R/known_hosts"

  step "Autorité de certification locale de Caddy (https://*.localhost)"
  # Caddy émet lui-même les certificats des domaines .localhost (autorité « local ») ; sa racine
  # est créée ici, avant le premier démarrage, pour que le VPS lui fasse confiance (contrôle
  # https://$API_DOMAIN/health de deploy.sh). Rien de tel en production (Let's Encrypt).
  as_root bash -s <<'SH'
set -euo pipefail
vol=statpulse_caddy_data
docker volume inspect "$vol" >/dev/null 2>&1 ||
  docker volume create --label com.docker.compose.project=statpulse \
    --label com.docker.compose.volume=caddy_data "$vol" >/dev/null
dir="$(docker volume inspect -f '{{.Mountpoint}}' "$vol")/caddy/pki/authorities/local"
if [[ ! -s "$dir/root.crt" ]]; then
  mkdir -p "$dir"
  openssl ecparam -name prime256v1 -genkey -noout -out "$dir/root.key" 2>/dev/null
  chmod 600 "$dir/root.key"
  openssl req -x509 -new -key "$dir/root.key" -sha256 -days 3650 \
    -subj "/CN=StatPulse repetition locale" \
    -addext "basicConstraints=critical,CA:TRUE" -addext "keyUsage=critical,keyCertSign,cRLSign" \
    -out "$dir/root.crt"
fi
install -m 644 "$dir/root.crt" /usr/local/share/ca-certificates/statpulse-rehearsal.crt
update-ca-certificates >/dev/null
openssl x509 -in "$dir/root.crt" -noout -subject -enddate
SH
  as_root cat /usr/local/share/ca-certificates/statpulse-rehearsal.crt | tr -d '\r' >"$HOME_R/caddy-root.crt"

  step "Clés age (privées sur ce poste, publiques sur le serveur)"
  # tirées dans un conteneur jetable, jamais sur le « serveur » (comme sur le poste de l'exploitant)
  local recipients="" public key
  for k in age age-secours; do
    key="$HOME_R/keys/$k.key"
    if [[ ! -s "$key" ]]; then
      (umask 077 && age_tool age-keygen | tr -d '\r' >"$key.tmp")
      grep -q '^AGE-SECRET-KEY-' "$key.tmp" || { rm -f "$key.tmp"; die "age-keygen a échoué"; }
      mv "$key.tmp" "$key"
    fi
    public="$(age_tool age-keygen -y <"$key" | tr -d '\r')"
    [[ "$public" == age1* ]] || die "clé publique age illisible ($k)"
    recipients="${recipients:+$recipients }$public"
  done

  step ".env et backup.env de répétition (valeurs aléatoires tirées dans le VPS)"
  # shellcheck disable=SC1090
  . "$STACK_ENV"
  local server_mode="${STATPULSE_REHEARSAL_SERVER_MODE:-production}"
  [[ "$server_mode" == demo || "$server_mode" == production ]] ||
    die "STATPULSE_REHEARSAL_SERVER_MODE : demo ou production"
  echo "mode du serveur : $server_mode (STATPULSE_REHEARSAL_SERVER_MODE)"
  compose exec -T -e RECIPIENTS="$recipients" -e S3_KEY="$MINIO_ROOT_USER" \
    -e S3_SECRET="$MINIO_ROOT_PASSWORD" -e SERVER_MODE="$server_mode" vps bash -s <<'SH'
set -euo pipefail
cd /opt/statpulse
rand() { openssl rand -hex 32; }
merge() { # merge FICHIER : NOM=valeur lus sur l'entrée standard, remplacés ou ajoutés
  local file=$1 tmp
  tmp="$(mktemp)"
  awk 'NR == FNR && !index($0, "=") { next }
       NR == FNR { i = index($0, "="); v[substr($0, 1, i - 1)] = substr($0, i + 1); next }
       { i = index($0, "="); k = i ? substr($0, 1, i - 1) : "" }
       k in v { print k "=" v[k]; delete v[k]; next }
       { print }
       END { for (k in v) print k "=" v[k] }' /dev/stdin "$file" >"$tmp"
  install -m 600 -o deploy -g deploy "$tmp" "$file"
  rm -f "$tmp"
}
if grep -q '^JWT_SECRET=.' .env; then
  echo ".env déjà rempli : gardé"
else
  merge .env <<ENV
STATPULSE_SERVER_MODE=$SERVER_MODE
SITE_DOMAIN=statpulse.localhost
API_DOMAIN=api.statpulse.localhost
ACME_EMAIL=ops@statpulse.localhost
POSTGRES_PASSWORD=$(rand)
JWT_SECRET=$(rand)
API_SPORTS_KEY=$(openssl rand -hex 16)
API_SPORTS_PLAN=pro
STATPULSE_REHEARSAL=true
API_SPORTS_BASE_URL=http://10.89.0.30:8080
API_SPORTS_MEDIA_URL=http://10.89.0.30:8080
REVENUECAT_WEBHOOK_SECRET=$(rand)
LEDGER_PUBLISH_REPO=statpulse-rehearsal/ledger-hashes
LEDGER_PUBLISH_BRANCH=main
LEDGER_PUBLISH_TOKEN=$(rand)
LEDGER_PUBLISH_API_URL=http://10.89.0.31:8090
LAUNCH_COUNTRIES=CI,SN,CM
ADMIN_SECRET_KEY=$(rand)
ADMIN_RELAY_SECRET=$(rand)
SMTP_HOST=10.89.0.20
SMTP_PORT=1025
SMTP_STARTTLS=false
EMAIL_FROM=StatPulse <no-reply@statpulse.localhost>
SUPPORT_EMAIL=support@statpulse.localhost
EMAIL_HASH_KEY=$(rand)
ALERT_EMAIL_TO=alertes@statpulse.localhost
MONITOR_HEARTBEAT_URL=http://10.89.0.32:8091/ping/worker
ENV
  echo ".env rempli"
fi
if grep -q '^BACKUP_AGE_RECIPIENTS=.' backup.env; then
  echo "backup.env déjà rempli : gardé"
else
  merge backup.env <<ENV
BACKUP_AGE_RECIPIENTS=$RECIPIENTS
BACKUP_HEARTBEAT_URL=http://10.89.0.32:8091/ping/backup
RCLONE_CONFIG_OFFSITE_PROVIDER=Minio
RCLONE_CONFIG_OFFSITE_ENDPOINT=http://10.89.0.21:9000
RCLONE_CONFIG_OFFSITE_REGION=us-east-1
RCLONE_CONFIG_OFFSITE_ACCESS_KEY_ID=$S3_KEY
RCLONE_CONFIG_OFFSITE_SECRET_ACCESS_KEY=$S3_SECRET
ENV
  echo "backup.env rempli"
fi
SH

  step "Bucket des sauvegardes (créé à la main, comme chez le fournisseur S3)"
  # NO_CHECK_BUCKET=true (backup.env) empêche rclone de créer le bucket : levé pour cette commande
  as_deploy bash -c '. server/lib.sh && load_env backup.env &&
    RCLONE_CONFIG_OFFSITE_NO_CHECK_BUCKET=false rclone mkdir -q offsite:statpulse-backups &&
    rclone lsd -q offsite:'
  echo
  echo "VPS prêt. Suite : $0 images vX.Y.Z, puis $0 deploy vX.Y.Z"
}

# -------------------------------------------------------------------------------------- images
check_tag() { [[ "${1:-}" =~ $TAG_RE ]] || die "version attendue : vX.Y.Z ou vX.Y.Z-suffixe"; }

cmd_images() {
  local tag=${1:-} name revision
  check_tag "$tag"
  revision="$(git -C "$(host_path "$REPO")" rev-parse HEAD)"
  [[ -z "$(git -C "$(host_path "$REPO")" status --porcelain)" ]] ||
    echo "!! modifications non commitées : l'image ne correspond pas exactement à $revision" >&2
  for name in api worker web; do
    step "statpulse-$name:$tag (comme le job images du workflow de déploiement)"
    docker build -f "$(host_path "$REPO/infra/Dockerfile.$name")" \
      --build-arg "SITE_URL=https://$SITE_DOMAIN" \
      --label "org.opencontainers.image.revision=$revision" \
      --label "org.opencontainers.image.version=$tag" \
      -t "ghcr.io/$OWNER/statpulse-$name:$tag" "$(host_path "$REPO")"
  done
  step "Images chargées dans le Docker du VPS"
  docker save "ghcr.io/$OWNER/statpulse-api:$tag" "ghcr.io/$OWNER/statpulse-worker:$tag" \
    "ghcr.io/$OWNER/statpulse-web:$tag" | as_root docker load
}

# -------------------------------------------------------------------------------------- deploy
ssh_ci() { # clé de CI : la commande imposée (statpulse-ssh-gate) répond, jamais un shell
  ssh -F /dev/null -p 2222 -i "$HOME_R/keys/ci" -o IdentitiesOnly=yes \
    -o StrictHostKeyChecking=yes -o "UserKnownHostsFile=\"$HOME_R/known_hosts\"" \
    -o BatchMode=yes -o ServerAliveInterval=30 -o LogLevel=ERROR deploy@127.0.0.1 "$@"
}

cmd_deploy() { # étapes du job deploy de .github/workflows/deploy.yml
  local tag=${1:-} f
  check_tag "$tag"
  [[ -f "$HOME_R/known_hosts" ]] || die "VPS non préparé : $0 bootstrap"
  as_root docker image inspect "ghcr.io/$OWNER/statpulse-api:$tag" >/dev/null 2>&1 ||
    die "images $tag absentes du VPS : $0 images $tag"
  step "Accès du serveur au registre : sauté (registre injoignable ici, images déjà chargées)"
  step "Fichiers du serveur (liste blanche de la commande imposée)"
  upload() { ssh_ci put "$2" "$(sha256sum <"$1" | cut -d' ' -f1)" <"$1"; }
  upload "$REPO/infra/compose.prod.yml" compose.prod.yml
  upload "$REPO/infra/Caddyfile" caddy/Caddyfile
  for f in lib.sh deploy.sh backup.sh restore.sh compose.sh switch-to-production.sh; do
    upload "$REPO/infra/server/$f" "server/$f"
  done
  echo "8 fichiers déposés dans incoming/"
  step "Mise en service $tag"
  ssh_ci deploy "$tag" "$OWNER"
}

# --------------------------------------------------------------------------------------- horloge
# L'heure pilotée vit à deux endroits : STATPULSE_REHEARSAL_CLOCK dans le .env du VPS (durable)
# et l'horloge du simulateur (en mémoire : `down`/`up` la remet à l'heure réelle, `up` la
# réaligne alors sur le VPS). Aucune des deux ne recule : le journal ne recule pas, et les
# données déjà ingérées doivent rester antérieures à tout pronostic (point-in-time).
epoch() { date -u -d "$1" +%s 2>/dev/null || die "heure illisible : $1 (ex. 2027-01-09T17:00:00Z)"; }
iso() { date -u -d "@$1" +%Y-%m-%dT%H:%M:%SZ; }

vps_deployed() { as_root test -f /opt/statpulse/release.env 2>/dev/null; }
vps_server_mode() { # mode du serveur en service (release.env) ; vide : version d'avant ADR 0020
  as_deploy sed -n 's/^SERVER_MODE=//p' release.env | tr -d '\r'
}
vps_clock_line() { # ligne STATPULSE_REHEARSAL_CLOCK du VPS (vide : heure réelle)
  as_deploy sed -n 's/^STATPULSE_REHEARSAL_CLOCK=//p' .env | tr -d '\r'
}
piloted_epoch() { # « sim,réel[,vitesse] » -> heure pilotée actuelle, en secondes
  local sim real speed s r
  IFS=, read -r sim real speed <<<"$1"
  s="$(epoch "$sim")" || return 1
  r="$(epoch "$real")" || return 1
  awk -v s="$s" -v r="$r" -v v="${speed:-1}" -v n="$(date -u +%s)" 'BEGIN { printf "%d\n", s + (n - r) * v }'
}
sim_clock_epoch() { # heure du simulateur, en secondes
  local now
  now="$(curl -fsS -m 5 http://127.0.0.1:8088/__mock/state | sed -n 's/.*"now": *"\([^"]*\)".*/\1/p')" ||
    die "simulateur injoignable (http://127.0.0.1:8088)"
  [[ -n "$now" ]] || die "simulateur : heure illisible dans /__mock/state"
  epoch "$now"
}
set_sim_clock() { # $1 : corps JSON ; sortie jetée par le shell (un curl Windows recevrait « /dev/null » tel quel)
  curl -fsS -m 5 -H 'Content-Type: application/json' --data-raw "$1" \
    http://127.0.0.1:8088/__mock/clock >/dev/null
}
sync_sim_clock() { # après `up` : simulateur réaligné sur l'heure pilotée du VPS
  vps_deployed || return 0
  local line now speed
  line="$(vps_clock_line)"
  [[ -n "$line" ]] || return 0
  now="$(piloted_epoch "$line")"
  speed="${line##*,}"
  [[ "$line" == *,*,* ]] || speed=1
  set_sim_clock "{\"now\": \"$(iso "$now")\", \"speed\": $speed}" ||
    die "simulateur non réaligné sur l'heure pilotée du VPS (relancer : rehearsal.sh up)"
  echo "simulateur réaligné sur l'heure pilotée du VPS : $(iso "$now") (vitesse $speed)"
}

cmd_clock() {
  local sim=${1:-} speed=${2:-1} line="" body real floor vps sim_now now
  [[ -n "$sim" ]] || die "usage : clock <heure simulée ISO, UTC> [vitesse 1 à 60] | clock real"
  vps_deployed || die "VPS non déployé : rehearsal.sh deploy <tag> d'abord"
  [[ "$(vps_server_mode)" != demo ]] ||
    die "serveur en démonstration : elle a sa propre horloge (server/compose.sh exec api statpulse demo start|advance)"
  if [[ "$sim" != real ]]; then
    if ! [[ "$speed" =~ ^[0-9]+([.][0-9]+)?$ ]] || ! awk -v v="$speed" 'BEGIN { exit !(v >= 1 && v <= 60) }'; then
      die "vitesse entre 1 et 60 (au moins 1 : l'heure pilotée ne repasse pas derrière l'heure réelle ; au plus 60 : Beat relit l'heure chaque seconde)"
    fi
    speed="$(awk -v v="$speed" 'BEGIN { print v + 0 }')" # 007 -> 7 : nombre JSON valide
    sim="$(epoch "$sim")"
    # premier contrôle, avant d'arrêter quoi que ce soit (un refus ne coûte pas de redémarrage) ;
    # il est refait après l'arrêt, sur le plancher exact
    local pre
    pre="$(sim_clock_epoch)"
    line="$(vps_clock_line)"
    if [[ -n "$line" ]]; then
      vps="$(piloted_epoch "$line")" || die "heure pilotée du VPS illisible : $line"
      if ((vps > pre)); then pre="$vps"; fi
    fi
    ((sim >= pre)) || die "l'heure pilotée ne recule pas (actuelle : $(iso "$pre"))"
  fi
  # api et worker arrêtés avant de relever le plancher : l'ancien worker n'avance plus à
  # l'ancienne vitesse pendant le changement (sinon, baisser la vitesse ferait reculer l'heure)
  as_deploy server/compose.sh stop api worker
  refuse() { # api et worker relancés tels quels, puis refus
    as_deploy server/compose.sh up -d --no-deps api worker >/dev/null 2>&1 || true
    die "$@"
  }
  # instant réel d'ancrage relevé ensuite : l'heure simulée ne lui est jamais antérieure
  real="$(date -u +%s)"
  # plancher : la plus avancée des deux horloges pilotées, et au moins l'heure réelle
  floor="$real"
  line="$(vps_clock_line)" || refuse "STATPULSE_REHEARSAL_CLOCK illisible dans le .env du VPS"
  if [[ -n "$line" ]]; then
    vps="$(piloted_epoch "$line")" || refuse "heure pilotée du VPS illisible : $line"
    if ((vps > floor)); then floor="$vps"; fi
  fi
  sim_now="$(sim_clock_epoch)" || refuse "simulateur injoignable (http://127.0.0.1:8088)"
  if ((sim_now > floor)); then floor="$sim_now"; fi
  line=""
  if [[ "$sim" == real ]]; then
    ((floor <= real + 60)) ||
      refuse "l'heure pilotée ($(iso "$floor")) est en avance : revenir à l'heure réelle la ferait reculer (rehearsal.sh reset --yes pour repartir de zéro)"
  else
    ((sim >= floor)) || refuse "l'heure pilotée ne recule pas (actuelle : $(iso "$floor"))"
    line="$(iso "$sim"),$(iso "$real"),$speed"
  fi
  # VPS d'abord (durable) : si le simulateur échoue ensuite, `up` ou un nouveau `clock` le
  # réaligne, sans que l'heure de l'application ait reculé
  # shellcheck disable=SC2016  # $1 développé dans le VPS
  as_deploy bash -c 'sed -i "/^STATPULSE_REHEARSAL_CLOCK=/d" .env &&
    if [[ -s .env && -n "$(tail -c 1 .env)" ]]; then echo >>.env; fi &&
    if [[ -n "$1" ]]; then printf "STATPULSE_REHEARSAL_CLOCK=%s\n" "$1" >>.env; fi' _ "$line" ||
    die ".env du VPS non écrit, api et worker arrêtés : vérifier STATPULSE_REHEARSAL_CLOCK (rehearsal.sh vps grep CLOCK .env) puis relancer clock"
  # api et worker recréés (variables changées) et attendus sains ; Caddy, PostgreSQL et Redis
  # ne bougent pas
  as_deploy server/compose.sh up -d --no-deps --wait api worker ||
    die "api ou worker non sains après le changement d'heure (server/compose.sh logs api worker)"
  # heure du simulateur calculée au moment de l'envoi, depuis la ligne du VPS : l'attente
  # ci-dessus (une minute et plus) ne le met pas en retard sur l'application
  if [[ -n "$line" ]]; then
    now="$(piloted_epoch "$line")"
    body="{\"now\": \"$(iso "$now")\", \"speed\": $speed}"
  else
    body='{"now": null, "speed": 1}'
  fi
  set_sim_clock "$body" ||
    die "VPS réglé (${line:-heure réelle}) mais pas le simulateur : relancer rehearsal.sh up pour le réaligner"
  echo "heure pilotée : ${line:-heure réelle}"
}

# --------------------------------------------------------------------------------------- autres
cmd_status() {
  compose ps --format 'table {{.Service}}\t{{.Status}}\t{{.Ports}}'
  if as_root test -f /opt/statpulse/release.env 2>/dev/null; then
    echo
    as_deploy server/compose.sh ps --format 'table {{.Service}}\t{{.Image}}\t{{.Status}}'
  fi
  cat <<EOF

Site        https://$SITE_DOMAIN          (autorité locale : $HOME_R/caddy-root.crt)
API         https://$API_DOMAIN/health
E-mails     http://127.0.0.1:8025          (Mailpit)
S3          http://127.0.0.1:9001          (console MinIO, identifiants dans $STACK_ENV)
Simulateur  http://127.0.0.1:8088/__mock/state
Hashes      http://127.0.0.1:8090/__standin/log?repo=$OWNER/ledger-hashes
Surveillance http://127.0.0.1:8091/checks
EOF
}

main() {
  local cmd=${1:-}
  shift || true
  command -v docker >/dev/null || die "docker introuvable (Docker Desktop démarré ?)"
  case "$cmd" in
    up) cmd_up ;;
    bootstrap) cmd_bootstrap ;;
    images) cmd_images "$@" ;;
    deploy) cmd_deploy "$@" ;;
    vps) compose exec "$(tty_flag)" -u deploy -w /opt/statpulse vps "$@" ;;
    root) compose exec "$(tty_flag)" vps "$@" ;;
    clock) cmd_clock "$@" ;;
    status) cmd_status ;;
    down) compose stop ;;
    reset)
      [[ "${1:-}" == --yes ]] || die "reset efface le VPS, les sauvegardes et les hashes publiés : reset --yes"
      compose down -v --remove-orphans
      rm -f "$HOME_R/known_hosts" "$HOME_R/caddy-root.crt"
      echo "pile effacée (clés et stack.env gardés dans $HOME_R)"
      ;;
    *) sed -n '2,25p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; [[ -z "$cmd" ]] || exit 2 ;;
  esac
}
main "$@"
