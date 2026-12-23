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

`polymarket-dashboard.service` already uses `WorkingDirectory=/home/achille/apps/polyboard/app` and `StateDirectory=polymarket-dashboard` (so persistent SQLite/VAPID state stays outside the release directory). Convert `/home/achille/apps/polyboard/app` into a symlink pointing to an initial release:

```sh
mkdir -p /home/achille/apps/polyboard/releases
mv /home/achille/apps/polyboard/app /home/achille/apps/polyboard/releases/initial
ln -s /home/achille/apps/polyboard/releases/initial /home/achille/apps/polyboard/app
sudo systemctl restart polymarket-dashboard.service
```

### 2. Install `publish.py` and systemd units

Install `publish.py` as root so the updater never executes deployment code from a fresh Git checkout:

```sh
sudo install -d -m 0755 /usr/local/lib/polyboard-deploy
sudo install -m 0644 -o root -g root production/publish.py /usr/local/lib/polyboard-deploy/publish.py
sudo install -m 0644 production/polyboard-update.service /etc/systemd/system/polyboard-update.service
sudo install -m 0644 production/polyboard-update.timer /etc/systemd/system/polyboard-update.timer
```

### 3. Optional overrides (`/etc/polyboard/deploy.env`)

Defaults match `serv.theserver.life` (`achille:achille`, `/home/achille/apps/polyboard/app`, `polymarket-dashboard.service`, `http://127.0.0.1:4312`). Create `/etc/polyboard/deploy.env` only if you want to add a public HTTPS smoke check or enable a separate review worker service:

```sh
# Optional public HTTPS smoke check:
# POLYBOARD_PUBLIC_URL=https://polyboard.example.com
# Optional hosted review worker:
# POLYBOARD_REVIEW_SERVICE=polymarket-review.service
# POLYBOARD_REVIEW_URL=http://127.0.0.1:4313
```

### 4. Grant minimal sudoers permissions

Create `/etc/sudoers.d/polyboard-deploy` (with `visudo -f /etc/sudoers.d/polyboard-deploy`) allowing `achille` to restart only `polymarket-dashboard.service` without a password:

```sudoers
achille ALL=(root) NOPASSWD: /usr/bin/systemctl restart polymarket-dashboard.service
```

(Add `, /usr/bin/systemctl restart polymarket-review.service` if you enable the review worker.)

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
