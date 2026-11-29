#!/usr/bin/env bash
# Runs ON the EC2 server (Ubuntu 24.04). Called by deploy.sh.
set -euo pipefail
cd ~/paint-match

if ! command -v docker >/dev/null 2>&1; then
  echo "--> Installing Docker"
  sudo apt-get update -y -q
  sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -q docker.io docker-compose-v2 < /dev/null
  sudo systemctl enable --now docker
fi

if [ ! -f /swapfile ]; then
  echo "--> Adding 2 GB swap"
  sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile
  sudo mkswap /swapfile >/dev/null && sudo swapon /swapfile
  echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab >/dev/null
fi

if [ ! -f .env ]; then
  echo "--> Generating .env with random secrets"
  umask 077
  cat > .env <<ENV
POSTGRES_PASSWORD=$(openssl rand -hex 16)
JWT_SECRET=$(openssl rand -hex 32)
ADMIN_USERNAME=admin
ADMIN_PASSWORD=$(openssl rand -base64 18 | tr -dc 'A-Za-z0-9' | head -c 16)
WEB_PORT=80
ENV
fi

echo "--> Building and starting containers"
sudo docker compose up -d --build --remove-orphans
sudo docker image prune -f >/dev/null
sudo docker compose ps --format 'table {{.Service}}\t{{.Status}}'
