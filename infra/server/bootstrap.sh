#!/usr/bin/env bash
# Préparation et durcissement du serveur de production (Ubuntu 24.04), docs/adr/0015.
# Idempotent : se relance sans risque (après une mise à jour du script, ou pour changer une clé).
#
# À lancer en root, depuis le dossier infra/server copié sur le serveur :
#   sudo ADMIN_SSH_KEY="ssh-ed25519 AAAA... moi@pc" \
#        CI_SSH_KEY="ssh-ed25519 AAAA... statpulse-ci" \
#        bash bootstrap.sh
# Après le premier passage, root ne se connecte plus en SSH : relancer depuis le compte de
# déploiement (sudo bash bootstrap.sh), les clés déjà installées restent.
#
# Variables :
#   ADMIN_SSH_KEY   clé PUBLIQUE de l'administrateur (shell complet) ; obligatoire au premier
#                   passage (ensuite facultative si elle est déjà installée)
#   CI_SSH_KEY      clé PUBLIQUE de la CI (GitHub Actions), limitée à la commande imposée
#                   /usr/local/sbin/statpulse-ssh-gate (déploiement seulement) ; facultative
#   DEPLOY_USER     utilisateur non root (défaut : deploy)
#   AUTO_REBOOT     redémarrage automatique après une mise à jour de sécurité qui l'exige
#                   (défaut : true), à AUTO_REBOOT_TIME (défaut : 05:30 UTC)
#   SWAP_SIZE       fichier d'échange créé s'il n'y en a aucun (défaut : 2G ; 0 = aucun)
#
# Ce que fait le script : mises à jour, fuseau UTC, Docker, utilisateur de déploiement (clé SSH
# uniquement, sudo avec mot de passe), SSH sans mot de passe ni root, pare-feu UFW (22, 80, 443),
# fail2ban, mises à jour de sécurité automatiques, /opt/statpulse (.env et backup.env en 600),
# sauvegarde nocturne (timer systemd). Il ne lit ni n'écrit aucun secret applicatif.
set -Eeuo pipefail

DEPLOY_USER="${DEPLOY_USER:-deploy}"
ADMIN_SSH_KEY="${ADMIN_SSH_KEY:-}"
CI_SSH_KEY="${CI_SSH_KEY:-}"
AUTO_REBOOT="${AUTO_REBOOT:-true}"
AUTO_REBOOT_TIME="${AUTO_REBOOT_TIME:-05:30}"
SWAP_SIZE="${SWAP_SIZE:-2G}"
ROOT=/opt/statpulse
GATE=/usr/local/sbin/statpulse-ssh-gate
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export DEBIAN_FRONTEND=noninteractive

step() { printf '\n== %s\n' "$*"; }
warn() { printf '!! %s\n' "$*" >&2; }
die() { printf '!! %s\n' "$*" >&2; exit 1; }

[[ $EUID -eq 0 ]] || die "à lancer en root (sudo bash bootstrap.sh)"
for f in lib.sh deploy.sh backup.sh restore.sh compose.sh switch-to-production.sh ssh-gate.sh env.production.example backup.env.example; do
  [[ -f "$HERE/$f" ]] || die "fichier manquant à côté du script : $f (copier tout infra/server)"
done
[[ "$DEPLOY_USER" =~ ^[a-z][a-z0-9_-]{0,31}$ ]] || die "DEPLOY_USER invalide"
# shellcheck disable=SC1091
. /etc/os-release
[[ "${ID:-}" == "ubuntu" && "${VERSION_ID:-}" == "24.04" ]] || warn "prévu pour Ubuntu 24.04 (trouvé : ${PRETTY_NAME:-inconnu})"

valid_key() { # clé publique OpenSSH sur une seule ligne
  [[ "$1" != *$'\n'* ]] && ssh-keygen -l -f /dev/stdin <<<"$1" >/dev/null 2>&1
}
[[ -z "$ADMIN_SSH_KEY" ]] || valid_key "$ADMIN_SSH_KEY" || die "ADMIN_SSH_KEY n'est pas une clé publique SSH valide"
[[ -z "$CI_SSH_KEY" ]] || valid_key "$CI_SSH_KEY" || die "CI_SSH_KEY n'est pas une clé publique SSH valide"

# --------------------------------------------------------------------------- système
step "Mises à jour et paquets"
apt-get update -q
apt-get -y -q -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold upgrade
apt-get -y -q install ca-certificates curl gnupg ufw fail2ban python3-systemd \
  unattended-upgrades apt-listchanges age rclone

step "Fuseau horaire UTC"
timedatectl set-timezone UTC

step "Docker"
if ! docker compose version >/dev/null 2>&1; then
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu ${VERSION_CODENAME} stable" \
    >/etc/apt/sources.list.d/docker.list
  apt-get update -q
  apt-get -y -q install docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
fi
# journaux des conteneurs bornés (le disque ne se remplit pas) ; conteneurs gardés en vie
# pendant une mise à jour du démon
daemon_json='{
  "log-driver": "json-file",
  "log-opts": { "max-size": "10m", "max-file": "5" },
  "live-restore": true
}'
if [[ ! -f /etc/docker/daemon.json ]]; then
  printf '%s\n' "$daemon_json" >/etc/docker/daemon.json
  systemctl restart docker
elif [[ "$(cat /etc/docker/daemon.json)" != "$daemon_json" ]]; then
  # fichier d'un autre (fournisseur, réglage à la main) : jamais écrasé
  warn "/etc/docker/daemon.json existe déjà, différent : laissé tel quel (vérifier la rotation des journaux)"
fi
systemctl enable --now docker >/dev/null

# --------------------------------------------------------------------------- utilisateur
step "Utilisateur $DEPLOY_USER"
if ! id "$DEPLOY_USER" >/dev/null 2>&1; then
  useradd --create-home --user-group --shell /bin/bash "$DEPLOY_USER" # mot de passe verrouillé
fi
usermod -aG docker,sudo "$DEPLOY_USER"
home="$(getent passwd "$DEPLOY_USER" | cut -d: -f6)"
install -d -m 700 -o "$DEPLOY_USER" -g "$DEPLOY_USER" "$home/.ssh"
keys="$home/.ssh/authorized_keys"
touch "$keys"
if [[ -n "$ADMIN_SSH_KEY" ]] && ! grep -qxF "$ADMIN_SSH_KEY" "$keys"; then
  printf '%s\n' "$ADMIN_SSH_KEY" >>"$keys"
fi
if [[ -n "$CI_SSH_KEY" ]]; then
  # une seule clé de CI : la précédente est remplacée
  grep -v "^command=\"$GATE\"" "$keys" >"$keys.tmp" || true
  printf 'command="%s",restrict %s\n' "$GATE" "$CI_SSH_KEY" >>"$keys.tmp"
  mv "$keys.tmp" "$keys"
fi
chown "$DEPLOY_USER:$DEPLOY_USER" "$keys"
chmod 600 "$keys"
# clés d'administration : lignes de clé sans option (la clé de CI commence par command=)
admin_keys="$(grep -cE '^(ssh-(ed25519|rsa)|ecdsa-sha2-|sk-)' "$keys" || true)"
if [[ "$(passwd -S "$DEPLOY_USER" | awk '{print $2}')" != "P" ]]; then
  if [[ -t 0 ]]; then
    echo "Mot de passe de $DEPLOY_USER (pour sudo uniquement : la connexion SSH reste par clé) :"
    passwd "$DEPLOY_USER"
  else
    warn "pas de mot de passe pour $DEPLOY_USER : sudo impossible (relancer dans un terminal, ou : passwd $DEPLOY_USER)"
  fi
fi

# --------------------------------------------------------------------------- /opt/statpulse
step "Dossier $ROOT"
install -d -m 750 -o "$DEPLOY_USER" -g "$DEPLOY_USER" "$ROOT" "$ROOT/server" "$ROOT/caddy"
install -m 644 -o "$DEPLOY_USER" -g "$DEPLOY_USER" "$HERE/lib.sh" "$ROOT/server/lib.sh"
for f in deploy.sh backup.sh restore.sh compose.sh switch-to-production.sh; do
  install -m 755 -o "$DEPLOY_USER" -g "$DEPLOY_USER" "$HERE/$f" "$ROOT/server/$f"
done
# commande imposée de la clé de CI : hors du dossier modifiable par la CI, propriété de root
install -m 755 -o root -g root "$HERE/ssh-gate.sh" "$GATE"
for pair in ".env:env.production.example" "backup.env:backup.env.example"; do
  target="$ROOT/${pair%%:*}"
  if [[ ! -f "$target" ]]; then
    install -m 600 -o "$DEPLOY_USER" -g "$DEPLOY_USER" "$HERE/${pair#*:}" "$target"
    echo "créé : $target (à compléter, voir docs/exploitation/production.md)"
  fi
  chown "$DEPLOY_USER:$DEPLOY_USER" "$target"
  chmod 600 "$target"
done

# --------------------------------------------------------------------------- SSH
step "SSH : clé uniquement, pas de connexion root"
if [[ "$admin_keys" -ge 1 ]]; then
  cat >/etc/ssh/sshd_config.d/01-statpulse.conf <<EOF
# bootstrap.sh (StatPulse) : lu avant les autres fichiers (la première valeur l'emporte)
PermitRootLogin no
PasswordAuthentication no
KbdInteractiveAuthentication no
PubkeyAuthentication yes
AuthenticationMethods publickey
AllowUsers $DEPLOY_USER
MaxAuthTries 4
LoginGraceTime 30
X11Forwarding no
EOF
  install -d -m 755 /run/sshd # absent tant que ssh.socket n'a pas démarré le service
  sshd -t
  systemctl restart ssh
else
  warn "aucune clé d'administration pour $DEPLOY_USER : SSH laissé tel quel (relancer avec ADMIN_SSH_KEY)"
fi

# --------------------------------------------------------------------------- pare-feu
step "Pare-feu UFW : 22, 80, 443"
ufw default deny incoming >/dev/null
ufw default allow outgoing >/dev/null
ufw allow 22/tcp >/dev/null
ufw allow 80/tcp >/dev/null
ufw allow 443/tcp >/dev/null
ufw allow 443/udp >/dev/null # HTTP/3
ufw --force enable >/dev/null
ufw status verbose | sed -n '1,12p'

step "fail2ban (SSH)"
cat >/etc/fail2ban/jail.d/statpulse.local <<'EOF'
[sshd]
enabled = true
backend = systemd
maxretry = 5
findtime = 10m
bantime = 1h
EOF
systemctl enable fail2ban >/dev/null
systemctl restart fail2ban

step "Mises à jour de sécurité automatiques"
cat >/etc/apt/apt.conf.d/20auto-upgrades <<'EOF'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
APT::Periodic::AutocleanInterval "7";
EOF
cat >/etc/apt/apt.conf.d/52statpulse-unattended <<EOF
// bootstrap.sh (StatPulse) : origines de sécurité par défaut d'Ubuntu (50unattended-upgrades)
Unattended-Upgrade::Automatic-Reboot "$AUTO_REBOOT";
Unattended-Upgrade::Automatic-Reboot-Time "$AUTO_REBOOT_TIME";
Unattended-Upgrade::Remove-Unused-Dependencies "true";
EOF
systemctl enable --now unattended-upgrades >/dev/null

if [[ "$SWAP_SIZE" != "0" ]] && [[ -z "$(swapon --show --noheadings)" ]]; then
  step "Fichier d'échange ($SWAP_SIZE)"
  fallocate -l "$SWAP_SIZE" /swapfile
  chmod 600 /swapfile
  mkswap /swapfile >/dev/null
  swapon /swapfile
  grep -q '^/swapfile ' /etc/fstab || echo '/swapfile none swap sw 0 0' >>/etc/fstab
fi

# --------------------------------------------------------------------------- sauvegardes
step "Sauvegarde nocturne (00:45 UTC, après le scellement du journal)"
cat >/etc/systemd/system/statpulse-backup.service <<EOF
[Unit]
Description=Sauvegarde chiffrée de la base StatPulse (hors serveur)
Wants=network-online.target
After=network-online.target docker.service

[Service]
Type=oneshot
User=$DEPLOY_USER
ExecStart=$ROOT/server/backup.sh nightly
EOF
cat >/etc/systemd/system/statpulse-backup.timer <<'EOF'
[Unit]
Description=Sauvegarde nocturne de la base StatPulse

[Timer]
OnCalendar=*-*-* 00:45:00 UTC
RandomizedDelaySec=5m
Persistent=true

[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
systemctl enable --now statpulse-backup.timer >/dev/null

# --------------------------------------------------------------------------- bilan
step "Terminé"
cat <<EOF
Avant de fermer cette session, ouvrez un AUTRE terminal et vérifiez :
  ssh $DEPLOY_USER@<adresse du serveur>
  sudo -v
Ensuite : compléter $ROOT/.env et $ROOT/backup.env (chmod 600 conservé), puis lancer le
premier déploiement depuis GitHub (tag v*). Procédure : docs/exploitation/production.md.
EOF
