#!/usr/bin/env bash
# Deploy (or redeploy) Paint Match to an Ubuntu EC2 server.
#
#   deploy/aws/deploy.sh <server-public-ip> <path-to-key.pem>
#
# Packages this folder, uploads it, and runs server-setup.sh on the server.
# Safe to run again after code changes: the server's .env (secrets) is kept.
set -euo pipefail

HOST="${1:?usage: deploy.sh <server-ip> <key.pem>}"
KEY="${2:?usage: deploy.sh <server-ip> <key.pem>}"
SSH_USER="${SSH_USER:-ubuntu}"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
OPTS=(-i "$KEY" -o StrictHostKeyChecking=accept-new -o ConnectTimeout=15)

chmod 400 "$KEY" 2>/dev/null || true

echo "==> Packaging the project"
TARBALL="$(mktemp -t paint-match).tar.gz"
COPYFILE_DISABLE=1 tar -C "$ROOT" \
  --exclude='.env' --exclude='.git' --exclude='__pycache__' --exclude='*.pyc' \
  --exclude='*.db' --exclude='.pytest_cache' --exclude='*.docx' --exclude='.DS_Store' \
  -czf "$TARBALL" .
echo "    $(du -h "$TARBALL" | cut -f1) archive"

echo "==> Uploading to $HOST"
scp "${OPTS[@]}" -q "$TARBALL" "$SSH_USER@$HOST:/tmp/paint-match.tar.gz"
rm -f "$TARBALL"

echo "==> Setting up the server (the first run takes about 5 minutes)"
ssh "${OPTS[@]}" "$SSH_USER@$HOST" \
  'mkdir -p ~/paint-match && tar -xzf /tmp/paint-match.tar.gz -C ~/paint-match && rm /tmp/paint-match.tar.gz && bash ~/paint-match/deploy/aws/server-setup.sh'

echo
echo "Done! Open http://$HOST"
echo "To see the admin password:  ssh -i $KEY $SSH_USER@$HOST grep ADMIN_PASSWORD paint-match/.env"
