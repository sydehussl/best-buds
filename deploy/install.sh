#!/usr/bin/env bash
# One-time setup on the Pi: writes .env, starts the app and turns on the timers.
# Run as your normal user, not root. Safe to run again.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")/.."

[[ $EUID -ne 0 ]] || { echo "Run this as your normal user, not with sudo"; exit 1; }
arch=$(dpkg --print-architecture)
[[ $arch == arm64 ]] || { echo "This needs 64-bit Raspberry Pi OS (arm64), found $arch"; exit 1; }
docker info >/dev/null || { echo "Docker is not usable by $USER. See the README."; exit 1; }

if [[ ! -f .env ]]; then
  sed -e "s|^PUID=.*|PUID=$(id -u)|" -e "s|^PGID=.*|PGID=$(id -g)|" \
      -e "s|^TZ=.*|TZ=$(timedatectl show -p Timezone --value)|" .env.example > .env
fi
# Created here because Docker would create them owned by root.
mkdir -p data backups

deploy/update.sh

for unit in deploy/systemd/*; do
  sed -e "s|@USER@|$USER|" -e "s|@DIR@|$PWD|" "$unit" | sudo tee "/etc/systemd/system/$(basename "$unit")" >/dev/null
done
sudo systemctl daemon-reload
sudo systemctl enable --now best-buds-update.timer best-buds-backup.timer

port=$(docker compose port app 8000)
echo "Done. Open http://$(hostname).local:${port##*:}"
