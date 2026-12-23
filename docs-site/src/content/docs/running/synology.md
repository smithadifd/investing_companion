---
title: Self-hosting on a Synology NAS (optional)
description: Optional guide to deploying Investing Companion on a Synology NAS behind an external reverse proxy using docker-compose.local.yml.
---

This is an optional guide. Investing Companion runs on any Docker host behind a reverse proxy, and the generic path is in [Quick start](/running/quick-start/). The maintainer's own production deploy uses `scripts/deploy-recomputer.sh` on a small Linux Docker host; `scripts/deploy-synology.sh` is retired and kept for reference.

This page covers the NAS-specific path: using `docker-compose.local.yml` to run Investing Companion on a Synology NAS behind an external reverse proxy (Caddy, Nginx, or similar running on a separate machine). If you want the self-contained stack with Traefik and Let's Encrypt built in, see [Quick start](/running/quick-start/) instead.

## Prerequisites

**Hardware:** 2+ CPU cores, 4 GB RAM recommended (2 GB minimum), 10 GB free on the target volume for the app, database, and data growth.

**Synology software:** Container Manager (DSM 7.2+) or the legacy Docker package. Either works. SSH access is optional but makes the deploy steps faster.

**On your NAS:** Docker Engine 20.10 or newer. Check with `docker --version` over SSH.

**An external reverse proxy** that can route traffic to the NAS by IP and port. The app itself does not terminate TLS — your proxy handles that.

## Which compose file to use

`docker-compose.local.yml` is the right file for NAS deployment. It strips out Traefik and exposes two ports directly:

- `8000` — the FastAPI backend
- `3000` — the Next.js frontend

Your reverse proxy sits in front of both. The root `docker-compose.yml` is for local development only (includes hot-reload, dev tooling). `docker-compose.prod.yml` bundles Traefik with Let's Encrypt and is meant for a VPS with a public domain — not what you want on a LAN.

## Environment configuration

Copy `.env.example` to `.env.production` and fill in your values. The variables that matter most for a NAS deployment:

```env
# Database
POSTGRES_USER=investing
POSTGRES_PASSWORD=a-strong-random-password
POSTGRES_DB=investing_companion

# Application
SECRET_KEY=your-secret-key-here
ENVIRONMENT=production

# Leave empty unless a page on another address calls the API (see below)
CORS_ORIGINS=

# Optional
DISCORD_WEBHOOK_URL=
ALPHA_VANTAGE_API_KEY=
FINNHUB_API_KEY=
CLAUDE_API_KEY=
```

Generate `SECRET_KEY` with:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
```

`CORS_ORIGINS` can stay empty with this compose file; the API then allows no other web origin. The pages call the API on their own address, which your proxy forwards to port `8000` (see [Reverse proxy setup](#reverse-proxy-setup)), so the browser needs no permission. Set it only if a page on another address calls the API, including one that calls port `8000` directly: list that page's origin exactly, for example `https://tools.home`, and separate several with commas.

`NEXT_PUBLIC_API_URL` defaults to `/api/v1` inside the compose file (baked into the frontend build), so the frontend calls the API through a relative path. You do not need to set this unless you change the routing.

## Reverse proxy setup

The compose file does not include a proxy service. Your external proxy (Caddy, Nginx, etc.) needs two routes to the NAS IP under one address: `/api` to port `8000` for the API, and everything else to port `3000` for the frontend.

Because `NEXT_PUBLIC_API_URL` is set to `/api/v1` at build time, API requests from the browser go to the same origin as the frontend. The frontend does not forward them to the API, so a single entry pointing at `nas-ip:3000` is not enough: the pages load, but signing in fails. With Caddy:

```text
invest.home {
    tls internal

    handle /api/* {
        reverse_proxy nas-ip:8000
    }
    handle {
        reverse_proxy nas-ip:3000
    }
}
```

Keep the `/api` prefix when forwarding; the API expects it. `tls internal` makes Caddy sign the certificate itself, for a name that has no public one. The machine that runs the proxy must be able to reach both ports.

Do not expose port `5432` (PostgreSQL) or `6379` (Redis) outside the Docker network. Neither service has a port binding in `docker-compose.local.yml`.

## First deploy

SSH into your NAS or use the terminal in Container Manager.

```bash
# Set PATH if docker commands aren't found
export PATH=/usr/local/bin:/usr/syno.bin:$PATH

cd /volume3/docker/investing_companion

# Pull latest code if you cloned from git
git pull origin main

# Build and start all services
docker-compose -f docker-compose.local.yml --env-file .env.production up -d --build
```

Wait for the database healthcheck to pass, then run migrations:

```bash
docker exec investing_api alembic upgrade head
```

Seed the initial data (financial ratios, macro events calendar):

```bash
docker exec investing_api python -m scripts.seed_demo_data
```

Create your user account by navigating to the frontend URL and registering. Once your account exists, lock down registration:

```env
# In .env.production
REGISTRATION_ENABLED=false
```

Then restart the API service:

```bash
docker-compose -f docker-compose.local.yml --env-file .env.production up -d api
```

## Upgrading

The retired `scripts/deploy-synology.sh` automated this flow (local build test, push, pull on the NAS, rebuild); it is kept for reference only. For a manual upgrade:

```bash
# On the NAS
cd /volume3/docker/investing_companion
git pull origin main
docker-compose -f docker-compose.local.yml --env-file .env.production up -d --build
docker exec investing_api alembic upgrade head
```

Check logs after a restart:

```bash
docker-compose -f docker-compose.local.yml logs -f api
```

## Synology quirks

**Docker CLI path.** On DSM, `docker` and `docker-compose` may not be in `$PATH` when you SSH in. Prefix commands with the full path or export it first:

```bash
export PATH=/usr/local/bin:/usr/syno/bin:$PATH
```

**docker-compose v1 vs v2.** Synology NAS units running older DSM ship docker-compose v1 (`docker-compose` command). The `docker compose` plugin (v2, no hyphen) may not be available. Use `docker-compose` with the hyphen on the NAS. On your Mac or a newer Docker install, either works.

**Volume permissions.** Named volumes (`investing_postgres_data`, `investing_redis_data`) are managed by Docker and don't require manual `chown`. If you switch to bind mounts pointing at a Synology shared folder, you may need `chmod 777` on the host path — Synology doesn't give passwordless sudo, so you'll need to set permissions before the container starts.

**Memory limits.** If the NAS is under memory pressure, reduce the Celery worker concurrency. Edit the `command` line in `docker-compose.local.yml`:

```yaml
command: ["celery", "-A", "app.tasks.celery_app", "worker", "--loglevel=info", "--concurrency=1"]
```

The compose file does not include `deploy.resources.limits` blocks, so Docker will use whatever memory is available by default.
