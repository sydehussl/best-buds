# Best Buds

A self-hosted plant care app. It tracks watering, fertilizing, repotting and pest control, and will show
each day which plants may need water. It is a Shiny app that runs on a Raspberry Pi.

For now it is a placeholder page that proves the setup works.

## How updates reach the Pi

1. You push to `main`.
2. GitHub builds the image on an ARM runner, tests it and publishes it to `ghcr.io`.
3. Every 15 minutes the Pi pulls the newest setup files and image. If the image changed, it restarts the app.
4. If the new version does not become healthy, the Pi goes back to the previous image and skips the bad one.

The database is in `data/` on the Pi, outside the container, so updates don't touch it.

## Set up the Pi

You need 64-bit Raspberry Pi OS. `dpkg --print-architecture` should print `arm64`.
Run everything below as your normal user, on the Pi.

**1. Install Docker**, then log out and back in:

```bash
sudo apt update && sudo apt install -y git curl
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker "$USER"
```

**2. Install the app:**

```bash
git clone https://github.com/sydehussl/best-buds.git ~/best-buds
~/best-buds/deploy/install.sh
```

The script prints the address to open. Settings such as the port and backup folder are in `~/best-buds/.env`.

**Keep it on your home network.** There is no login yet, so don't forward the port on your router.

## Everyday commands

Run these in `~/best-buds`:

| To | Run |
| --- | --- |
| Update now | `deploy/update.sh` |
| See update results | `journalctl -u best-buds-update` |
| See app logs | `docker compose logs -f` |
| Back up now | `docker compose exec app python backup.py` |
| Apply a change to `.env` | `docker compose up -d` |
| Apply a change to `deploy/systemd/` | `deploy/install.sh` |

## Backups

A backup runs every night at 3:00 into `backups/`, and the newest 14 are kept. By default that is the
same SD card as the database. To survive a card failure, set `BACKUP_DIR` in `.env` to a USB drive folder your user can write to.

To restore one:

```bash
docker compose down
rm -f data/plants.db-wal data/plants.db-shm
cp backups/plants-YYYY-MM-DD.db data/plants.db
docker compose up -d
```

## Develop

```bash
uv venv && uv pip install -r requirements.txt pytest
uv run --no-project pytest
uv run --no-project shiny run --reload app/app.py
```

After changing `requirements.in`, refresh the pinned versions:

```bash
uv pip compile requirements.in --python-version 3.13 --python-platform aarch64-manylinux_2_28 --only-binary :all: -o requirements.txt
```
