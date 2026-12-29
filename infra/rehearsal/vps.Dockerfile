# syntax=docker/dockerfile:1
# « VPS » de la répétition locale (docs/exploitation/repetition.md) : Ubuntu 24.04 avec systemd,
# SSH et sudo, comme l'image de base d'un VPS, mais SANS Docker ni durcissement :
# infra/server/bootstrap.sh s'en charge, exactement comme sur le vrai serveur.
# Construit par infra/compose.rehearsal.yml ; jamais utilisé hors de la répétition.
FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update -q \
    && apt-get install -y -q --no-install-recommends \
        systemd systemd-sysv dbus openssh-server sudo ca-certificates curl gnupg \
        iproute2 iptables kmod less \
    && rm -rf /var/lib/apt/lists/* \
    # l'image ubuntu interdit à apt de démarrer les services qu'il installe : un VPS, non
    && rm -f /usr/sbin/policy-rc.d \
    # identité de la machine et clés d'hôte SSH tirées au premier démarrage, comme sur une
    # image de VPS neuve (jamais les mêmes d'un VPS de répétition à l'autre)
    && : >/etc/machine-id \
    && rm -f /etc/ssh/ssh_host_* \
    && printf '%s\n' '[Unit]' 'Description=Clés d hôte SSH (premier démarrage)' \
        'Before=ssh.service ssh.socket' 'ConditionPathExists=!/etc/ssh/ssh_host_ed25519_key' \
        '[Service]' 'Type=oneshot' 'ExecStart=/usr/bin/ssh-keygen -A' \
        '[Install]' 'WantedBy=multi-user.target' \
        >/etc/systemd/system/statpulse-ssh-hostkeys.service \
    && systemctl enable statpulse-ssh-hostkeys.service

STOPSIGNAL SIGRTMIN+3
CMD ["/sbin/init"]
