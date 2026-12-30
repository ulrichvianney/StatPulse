#!/usr/bin/env bash
# Exécution à blanc de infra/server/bootstrap.sh dans un conteneur Ubuntu 24.04 avec systemd
# (celui de la répétition, vps.Dockerfile), deux fois : la seconde ne doit rien changer
# (idempotence). Lancé par la CI (job bootstrap) ; sur le poste, dans Git Bash ou sous Linux :
#
#   infra/rehearsal/bootstrap-check.sh
#
# Contrôles : les deux passages réussissent ; le second n'affiche aucun avertissement autre
# que celui, attendu hors terminal, du mot de passe de deploy ; les fichiers que le script
# écrit (SSH, pare-feu, Docker, fail2ban, systemd, sudo, /opt/statpulse...) sont identiques
# avant et après lui, contenu, droits et propriétaires ; les services sont actifs.
# Le conteneur et ses volumes sont supprimés à la fin, même en cas d'échec.
set -Eeuo pipefail
export MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL='*' # Git Bash : chemins du conteneur tels quels

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
NAME="statpulse-bootstrap-check-$$"
IMAGE=statpulse-bootstrap-check:dev
host_path() { if command -v cygpath >/dev/null; then cygpath -m "$1"; else printf '%s' "$1"; fi; }
die() { printf '!! %s\n' "$*" >&2; exit 1; }
step() { printf '\n== %s\n' "$*"; }
in_vps() { docker exec -i "$NAME" "$@"; }

cleanup() {
  local status=$?
  docker rm -f "$NAME" >/dev/null 2>&1 || true
  docker volume rm -f "$NAME-docker" "$NAME-containerd" >/dev/null 2>&1 || true
  exit "$status"
}
trap cleanup EXIT

step "Conteneur Ubuntu 24.04 (systemd)"
docker build -q -t "$IMAGE" -f "$(host_path "$REPO/infra/rehearsal/vps.Dockerfile")" \
  "$(host_path "$REPO/infra/rehearsal")" >/dev/null
docker run -d --name "$NAME" --hostname statpulse-check --privileged --cgroupns=private \
  --tmpfs /run --tmpfs /run/lock --stop-signal SIGRTMIN+3 \
  -v "$NAME-docker:/var/lib/docker" -v "$NAME-containerd:/var/lib/containerd" "$IMAGE" >/dev/null
for _ in $(seq 1 60); do
  state="$(in_vps systemctl is-system-running 2>/dev/null || true)"
  state="${state//$'\r'/}"
  [[ "$state" == running || "$state" == degraded ]] && break
  sleep 2
done
if [[ "$state" != running && "$state" != degraded ]]; then
  docker logs "$NAME" 2>&1 | tail -n 40
  die "systemd ne démarre pas (état : ${state:-inconnu})"
fi
echo "systemd : $state"
# clés d'hôte SSH tirées au premier démarrage (vps.Dockerfile) : attendues avant de commencer,
# comme sur un VPS neuf (sinon sshd -t échoue : « no hostkeys available »)
in_vps systemctl start statpulse-ssh-hostkeys.service ||
  { in_vps journalctl -b -u statpulse-ssh-hostkeys.service --no-pager | tail -n 20; die "clés d'hôte SSH non générées"; }
in_vps test -s /etc/ssh/ssh_host_ed25519_key || die "clé d'hôte SSH ed25519 absente"

step "infra/server copié dans le conteneur"
tar -C "$(host_path "$REPO/infra/server")" -cf - . |
  in_vps sh -c 'rm -r -f /root/infra-server && mkdir -m 700 /root/infra-server && tar -C /root/infra-server -xf -'
# clés jetables, tirées dans le conteneur (rien n'est écrit sur l'hôte)
in_vps ssh-keygen -q -t ed25519 -N '' -C admin-check -f /root/admin-check
in_vps ssh-keygen -q -t ed25519 -N '' -C ci-check -f /root/ci-check

run_bootstrap() { # sortie et erreurs mêlées sur la sortie standard
  # shellcheck disable=SC2016 # développé dans le conteneur
  in_vps bash -c 'ADMIN_SSH_KEY="$(cat /root/admin-check.pub)" CI_SSH_KEY="$(cat /root/ci-check.pub)" \
    SWAP_SIZE=0 AUTO_REBOOT=false bash /root/infra-server/bootstrap.sh </dev/null 2>&1'
}
# état des fichiers que bootstrap.sh écrit : empreinte, droits et propriétaire
snapshot() {
  # shellcheck disable=SC2016 # développé dans le conteneur
  in_vps bash -c '
    paths=(/etc/ssh/sshd_config /etc/ssh/sshd_config.d /etc/ufw /etc/default/ufw /etc/docker
      /etc/fail2ban/jail.d /etc/systemd/system /etc/apt/apt.conf.d /etc/apt/sources.list.d
      /etc/apt/keyrings /etc/sudoers.d /usr/local/sbin /opt/statpulse /home/deploy/.ssh
      /etc/timezone /etc/localtime /etc/fstab /etc/passwd /etc/group /etc/shadow /etc/gshadow)
    # chemin absent : noté dans l empreinte (une faute de frappe ne passe pas en silence)
    present=()
    for p in "${paths[@]}"; do
      if [[ -e $p || -L $p ]]; then present+=("$p"); else echo "absent $p"; fi
    done
    find "${present[@]}" -xdev \( -type f -o -type l -o -type d \) -printf "%M %u:%g %p -> %l\n" | sort
    find "${present[@]}" -xdev -type f -print0 | sort -z | xargs -0 -r sha256sum
  '
}

step "Premier passage"
first="$(run_bootstrap)" || { tail -n 80 <<<"$first"; die "premier passage en échec"; }
grep -E '^(==|!!)' <<<"$first"

step "Second passage"
before="$(snapshot)"
second="$(run_bootstrap)" || { tail -n 80 <<<"$second"; die "second passage en échec"; }
after="$(snapshot)"
grep -E '^(==|!!)' <<<"$second"

step "Idempotence"
# seul avertissement admis : pas de terminal pour demander le mot de passe de deploy
unexpected="$(grep '^!!' <<<"$second" | grep -v 'pas de mot de passe pour deploy' || true)"
[[ -z "$unexpected" ]] || die "avertissement au second passage : $unexpected"
if ! diff -u <(printf '%s\n' "$before") <(printf '%s\n' "$after"); then
  die "le second passage a modifié le système (différences ci-dessus)"
fi
echo "aucun changement au second passage ($(wc -l <<<"$after") entrées comparées)"

step "Services"
for unit in ssh docker fail2ban unattended-upgrades statpulse-backup.timer; do
  in_vps systemctl is-active --quiet "$unit" || die "service inactif : $unit"
  echo "$unit : actif"
done
grep -q 'Status: active' <<<"$(in_vps ufw status)" || die "pare-feu UFW inactif"
echo "ufw : actif"
echo
echo "bootstrap.sh : deux passages, aucun changement au second"
