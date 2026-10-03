#!/usr/bin/env bash
# Préparation du VPS (Ubuntu/Debian), idempotente, à lancer en root depuis le PC :
#   ssh root@IP "CLIPY_USER=clipy SSH_PUBKEY='$(cat ~/.ssh/clipy_vps.pub)' bash -s" < scripts/vps-setup.sh
# Utilisateur dédié (clé SSH, sudo, docker), SSH par clé seulement, pare-feu 22/80/443, fail2ban (5 échecs en
# 10 min), mises à jour de sécurité automatiques, Docker et rotation de ses journaux, dossier /srv/clipy.
set -euo pipefail
USER_NAME="${CLIPY_USER:-clipy}"
PUBKEY="${SSH_PUBKEY:-}"
[ "$(id -u)" -eq 0 ] || { echo "à lancer en root" >&2; exit 1; }
export DEBIAN_FRONTEND=noninteractive

echo "→ paquets"
apt-get update -q
apt-get upgrade -yq
apt-get install -yq ca-certificates curl gnupg ufw fail2ban unattended-upgrades

echo "→ utilisateur $USER_NAME"
id "$USER_NAME" >/dev/null 2>&1 || adduser --disabled-password --gecos "" "$USER_NAME"
install -d -m 700 -o "$USER_NAME" -g "$USER_NAME" "/home/$USER_NAME/.ssh"
KEYS="/home/$USER_NAME/.ssh/authorized_keys"
touch "$KEYS"
if [ -n "$PUBKEY" ] && ! grep -qxF "$PUBKEY" "$KEYS"; then echo "$PUBKEY" >> "$KEYS"; fi
chown "$USER_NAME:$USER_NAME" "$KEYS"
chmod 600 "$KEYS"
[ -s "$KEYS" ] || { echo "aucune clé SSH pour $USER_NAME (SSH_PUBKEY) : arrêt avant de couper l'accès par mot de passe" >&2; exit 1; }
echo "$USER_NAME ALL=(ALL) NOPASSWD:ALL" > "/etc/sudoers.d/90-$USER_NAME"
chmod 440 "/etc/sudoers.d/90-$USER_NAME"

echo "→ SSH : clé seulement, root refusé"
cat > /etc/ssh/sshd_config.d/10-clipy.conf <<CONF
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin no
PubkeyAuthentication yes
AllowUsers $USER_NAME
CONF
sshd -t
systemctl reload ssh 2>/dev/null || systemctl reload sshd

echo "→ pare-feu"
ufw default deny incoming
ufw default allow outgoing
ufw allow 22/tcp
ufw allow 80/tcp
ufw allow 443/tcp
ufw allow 443/udp
ufw --force enable

echo "→ fail2ban (SSH : 5 échecs en 10 min → 1 h de bannissement)"
cat > /etc/fail2ban/jail.d/sshd.local <<'CONF'
[sshd]
enabled = true
backend = systemd
maxretry = 5
findtime = 10m
bantime = 1h
CONF
systemctl enable --now fail2ban
systemctl restart fail2ban

echo "→ mises à jour de sécurité automatiques"
cat > /etc/apt/apt.conf.d/20auto-upgrades <<'CONF'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
CONF
systemctl enable --now unattended-upgrades

echo "→ Docker"
if ! command -v docker >/dev/null; then
  . /etc/os-release
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL "https://download.docker.com/linux/$ID/gpg" -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/$ID $VERSION_CODENAME stable" \
    > /etc/apt/sources.list.d/docker.list
  apt-get update -q
  apt-get install -yq docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
fi
mkdir -p /etc/docker
cat > /etc/docker/daemon.json <<'CONF'
{"log-driver": "json-file", "log-opts": {"max-size": "20m", "max-file": "5"}}
CONF
systemctl restart docker
usermod -aG docker "$USER_NAME"

echo "→ dossier de l'application"
install -d -m 750 -o "$USER_NAME" -g "$USER_NAME" /srv/clipy

echo "Prêt. Tester dans un AUTRE terminal avant de fermer celui-ci : ssh $USER_NAME@<IP> 'docker version'"
