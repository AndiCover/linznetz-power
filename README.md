# linznetz-power

Grafana dashboard and push alerts for your electricity consumption, built from the daily
15-minute reports that **Linz Netz** emails to you.

> Unofficial community project. Not affiliated with or endorsed by Linz Netz GmbH.

```
Linz Netz ──mail──▶ your mailbox ──IMAP (read-only)──▶ ingester ──▶ Postgres ──▶ Grafana
                                                           │
                                                           └──▶ ntfy (alerts)
```

- Imports every report in the mailbox on first start, then checks hourly.
- Dashboard: last day, 30-day average, night base load, 15-minute power, daily and monthly totals.
- Alerts once per new day when consumption, night base load or a 15-minute peak crosses a limit.
- The mailbox is opened read-only. Nothing is marked as read, moved or deleted.

## Prerequisites

- Daily reports enabled in the [Linz Netz Serviceportal](https://www.linznetz.at): daily email
  with the 15-minute consumption (*Tagesbericht Viertelstundenverbrauch*) as CSV attachment.
- An IMAP login for that mailbox. For Gmail, create an
  [app password](https://myaccount.google.com/apppasswords).
- Docker with Compose.
- Optional: an [ntfy](https://ntfy.sh) server or topic for alerts.

## Quick start

```sh
git clone https://github.com/<owner>/linznetz-power.git
cd linznetz-power
cp .env.example .env    # fill in IMAP_USER, IMAP_PASSWORD, POSTGRES_PASSWORD, GRAFANA_PASSWORD
docker compose up -d --build
```

Open <http://localhost:3000> and log in as `admin` with `GRAFANA_PASSWORD`. The first import
takes a few minutes for a few years of mails; `docker compose logs -f ingester` shows progress:

```
INFO imported 1017 new days, latest 2026-12-04
```

## Configuration

All settings are environment variables (see [`.env.example`](.env.example)).

| Variable | Default | Description |
|---|---|---|
| `IMAP_HOST` | `imap.gmail.com` | IMAP server (SSL, port 993) |
| `IMAP_USER` | | Mailbox login |
| `IMAP_PASSWORD` | | Password or app password |
| `IMAP_FOLDER` | `INBOX` | Folder that holds the reports |
| `IMAP_SENDER` | `vdi@linznetz.at` | Only mails from this sender are imported |
| `POSTGRES_PASSWORD` | | Database password |
| `GRAFANA_PASSWORD` | | Grafana `admin` password |
| `NTFY_URL` | | ntfy server, e.g. `https://ntfy.sh`. Empty = alerts are only logged |
| `NTFY_TOPIC` | `power` | ntfy topic |
| `NTFY_TOKEN` | | ntfy access token, if your server requires one |
| `ALERT_DAILY_KWH` | `12` | Alert when a day's total exceeds this (kWh) |
| `ALERT_BASELOAD_W` | `150` | Alert when the lowest 15-minute average between 01:00 and 05:00 exceeds this (W) |
| `ALERT_SPIKE_KW` | `4.5` | Alert when any 15-minute average exceeds this (kW) |
| `INTERVAL_MINUTES` | `60` | How often the mailbox is checked |

The limits are drawn as dashed red lines in the dashboard, so you can pick values that fit your
household. Alerts are only sent for days up to a week old, so the first import stays quiet.

## Deploying with published images

Every push to `main` publishes two images:

- `ghcr.io/<owner>/linznetz-power-ingester`
- `ghcr.io/<owner>/linznetz-power-grafana` (Grafana with datasource and dashboard built in)

Example stack behind Traefik, with ntfy running in the same Docker network:

```yaml
services:
  linznetz-power-db:
    image: postgres:16-alpine
    container_name: linznetz-power-db
    restart: unless-stopped
    environment:
      - POSTGRES_DB=power
      - POSTGRES_USER=power
      - POSTGRES_PASSWORD=${LINZNETZ_PG_PASSWORD}
    volumes:
      - ${APPDATA}/linznetz-power/postgres:/var/lib/postgresql/data
    networks:
      - linznetz-power
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -d power -U power"]
      interval: 30s
      timeout: 5s
      retries: 5

  linznetz-power-ingester:
    image: ghcr.io/<owner>/linznetz-power-ingester:latest
    container_name: linznetz-power-ingester
    restart: unless-stopped
    environment:
      - PGHOST=linznetz-power-db
      - PGUSER=power
      - PGDATABASE=power
      - PGPASSWORD=${LINZNETZ_PG_PASSWORD}
      - IMAP_USER=${LINZNETZ_IMAP_USER}
      - IMAP_PASSWORD=${LINZNETZ_IMAP_PASSWORD}
      - NTFY_URL=http://ntfy:8080
      - NTFY_TOPIC=power
      - NTFY_TOKEN=${NTFY_TOKEN}
    networks:
      - proxy
      - linznetz-power
    depends_on:
      linznetz-power-db:
        condition: service_healthy

  linznetz-power-grafana:
    image: ghcr.io/<owner>/linznetz-power-grafana:latest
    container_name: linznetz-power-grafana
    restart: unless-stopped
    environment:
      - PGHOST=linznetz-power-db
      - PGUSER=power
      - PGDATABASE=power
      - PGPASSWORD=${LINZNETZ_PG_PASSWORD}
      - GF_SECURITY_ADMIN_PASSWORD=${LINZNETZ_GRAFANA_PASSWORD}
      - GF_SERVER_ROOT_URL=https://power.${DOMAIN}
    networks:
      - proxy
      - linznetz-power
    depends_on:
      linznetz-power-db:
        condition: service_healthy
    healthcheck:
      test: ["CMD-SHELL", "wget -q -O /dev/null http://127.0.0.1:3000/api/health"]
      interval: 30s
      timeout: 5s
      retries: 3
    labels:
      - traefik.enable=true
      - traefik.http.routers.linznetz-power.rule=Host(`power.${DOMAIN}`)
      - traefik.http.routers.linznetz-power.entrypoints=websecure
      - traefik.http.services.linznetz-power.loadbalancer.server.port=3000

networks:
  proxy:
    external: true
  linznetz-power:
    internal: true
```

## How the data is handled

- Each report holds one day of 15-minute values in kWh. Reports arrive about two days late, so
  the newest data is always from the day before yesterday.
- Timestamps are stored in UTC. Daylight-saving days (92 or 100 intervals) are handled.
- Reports are upserted, so re-imports and corrected reports never create duplicates.
- On some daylight-saving days Linz Netz has sent no CSV attachment. Those days stay empty.
- The database has one table `readings (ts, kwh)` and a view `daily` (total, base load, peak per
  day) if you want to query it yourself.

## Development

```sh
pip install -r ingester/requirements.txt pytest
pytest ingester
```

## License

[MIT](LICENSE)
