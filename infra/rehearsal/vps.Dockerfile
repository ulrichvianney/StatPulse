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
    # identité de la machine tirée au premier démarrage, comme une image de VPS neuve
    && : >/etc/machine-id

STOPSIGNAL SIGRTMIN+3
CMD ["/sbin/init"]
