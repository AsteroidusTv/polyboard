# Automated Deployment

The production server polls the public `main` branch every 90 seconds via `polyboard-update.timer`, following the same pull-based architecture as RecyTech Shop.

## How It Works

1. `publish.py` (installed at `/usr/local/lib/polyboard-deploy/publish.py`, owned by `root`, executed as the non-root deploy user) checks `refs/heads/main`.
2. It only deploys a commit after the `push`-triggered `.github/workflows/checks.yml` workflow and its `checks` job have succeeded for that exact SHA.
3. It checks out the commit into a clean release directory, exports only runtime files (`*.py`, `web/`, `schemas/`, `trading/`), preserves `data-review-enabled` on any HTML page that currently has it, and syntax-checks all Python modules with `py_compile`.
4. It atomically swaps the `current` symlink to the new release, restarts both `polymarket-dashboard.service` and `polymarket-review.service` (if configured), and verifies both services are active and responding on their local endpoints (and optional public HTTPS URL).
5. If verification fails, it marks the release `FAILED` and automatically rolls back the symlink and restarts the services to the previous release. The last 4 releases are retained.

## Server Setup

### 1. Prepare the release layout

Point `polymarket-dashboard.service` (and `polymarket-review.service`, if enabled) at the `current` symlink (for example `/opt/polyboard/current`), keeping persistent state (`POLYMARKET_WATCHLIST_DIR`, VAPID keys, `REVIEW_KEY_DIGEST_FILE`, `STATE_DIRECTORY`) outside the release directory:

```sh
sudo install -d -o polyboard -g polyboard /opt/polyboard/releases
# Seed initial release from the existing live directory, then point /opt/polyboard/current -> /opt/polyboard/releases/initial
```

### 2. Install `publish.py` and systemd units

Install `publish.py` as root so the updater never executes deployment code from a fresh Git checkout:

```sh
sudo install -d -m 0755 /usr/local/lib/polyboard-deploy
sudo install -m 0644 -o root -g root production/publish.py /usr/local/lib/polyboard-deploy/publish.py
sudo install -m 0644 production/polyboard-update.service /etc/systemd/system/polyboard-update.service
sudo install -m 0644 production/polyboard-update.timer /etc/systemd/system/polyboard-update.timer
```

Adjust `User=` and `Group=` in `/etc/systemd/system/polyboard-update.service` to match the non-root service account on your server.

### 3. Configure `/etc/polyboard/deploy.env`

Create `/etc/polyboard/deploy.env` to override any defaults that differ on your server:

```sh
POLYBOARD_APP_ROOT=/opt/polyboard
POLYBOARD_LIVE_DIR=/opt/polyboard/current
POLYBOARD_RELEASES_DIR=/opt/polyboard/releases
POLYBOARD_DASHBOARD_SERVICE=polymarket-dashboard.service
POLYBOARD_REVIEW_SERVICE=polymarket-review.service
POLYBOARD_DASHBOARD_URL=http://127.0.0.1:8765
POLYBOARD_REVIEW_URL=http://127.0.0.1:4313
# Optional public HTTPS smoke check:
# POLYBOARD_PUBLIC_URL=https://polyboard.example.com
```

Leave `POLYBOARD_REVIEW_SERVICE=` empty if the hosted review worker is not installed on the server.

### 4. Grant minimal sudoers permissions

Create `/etc/sudoers.d/polyboard-deploy` (with `visudo -f /etc/sudoers.d/polyboard-deploy`) allowing the deploy user to restart only the Polyboard units without a password:

```sudoers
polyboard ALL=(root) NOPASSWD: /usr/bin/systemctl restart polymarket-dashboard.service, /usr/bin/systemctl restart polymarket-review.service
```

### 5. Enable the timer

```sh
sudo systemctl daemon-reload
sudo systemctl enable --now polyboard-update.timer
```

## Operations

- View deployment logs: `journalctl -u polyboard-update.service`
- Trigger a check immediately: `sudo systemctl start polyboard-update.service`
- Pause auto-updates: `sudo systemctl disable --now polyboard-update.timer`
- Resume auto-updates: `sudo systemctl enable --now polyboard-update.timer`
- SQLite schema changes for watchlist or review sessions must remain backward-compatible with the previous release so automatic rollbacks stay safe.
