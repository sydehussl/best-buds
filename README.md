# Best Buds

A self-hosted plant care app. It tracks watering, fertilizing, repotting and pest control, and will show
each day which plants may need water. It is a Shiny app that runs on a Raspberry Pi.

## How the queue works

- **Estimate:** the median of a plant's last 10 gaps between waterings. Until it has 3, the app uses the watering frequency you entered.
- **Window:** the estimate, plus or minus how much those gaps vary. Until there are 3, it is plus or minus 25%.
- **Projected date:** the last watering plus the estimate.
- **Queue:** a plant appears when its window opens and stays until you water it. Skip hides it until tomorrow.
- **Start watering:** goes through the queue one card at a time, grouped by location. Swipe right to water or left to skip.

The Log tab lists every event, with search and filters. Everything you log is kept as an event and never edited. Undo adds a new event that cancels the old one.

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

The first time you open the app, it asks you to choose a password. Do that right away, because until
then anyone on your network could choose it. You stay logged in on each device for 90 days.

**Keep it on your home network.** The app uses plain HTTP, so don't forward the port on your router.

## Everyday commands

Run these in `~/best-buds`:

| To | Run |
| --- | --- |
| Update now | `deploy/update.sh` |
| See update results | `journalctl -u best-buds-update` |
| See app logs | `docker compose logs -f` |
| Back up now | `docker compose exec app python backup.py` |
| Forget the password and choose a new one | `docker compose exec app python auth.py reset` |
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
uv venv && uv pip install -r requirements-dev.txt
uv run --no-project pytest
uv run --no-project shiny run --reload app/app.py
```

After changing `requirements.in`, refresh the pinned versions:

```bash
uv pip compile requirements.in --python-version 3.13 --python-platform aarch64-manylinux_2_28 --only-binary :all: -o requirements.txt
```
