"""Import Linz Netz daily 15-minute consumption reports from an IMAP mailbox into Postgres.

Every INTERVAL_MINUTES: search the mailbox for report mails, parse the CSV attachments,
upsert them into `readings`, and send an ntfy alert for each new day that crosses a limit.
The mailbox is opened read-only and never changed.
"""

import csv
import datetime as dt
import email
import imaplib
import io
import logging
import os
import pathlib
import time
import urllib.request
from zoneinfo import ZoneInfo

import psycopg

TZ = ZoneInfo("Europe/Vienna")
STEP = dt.timedelta(minutes=15)
HEARTBEAT = pathlib.Path("/tmp/heartbeat")

SCHEMA = """
CREATE TABLE IF NOT EXISTS readings (
    ts  timestamptz PRIMARY KEY,
    kwh numeric(8,3) NOT NULL
);
-- One row per local day; used by the dashboard and the alerts.
CREATE OR REPLACE VIEW daily AS
SELECT (ts AT TIME ZONE 'Europe/Vienna')::date AS day,
       sum(kwh) AS kwh,
       min(kwh) FILTER (WHERE extract(hour FROM ts AT TIME ZONE 'Europe/Vienna') BETWEEN 1 AND 4) * 4000 AS base_w,
       max(kwh) * 4 AS peak_kw,
       count(*) AS intervals
FROM readings
GROUP BY 1;
-- Alert limits, written on startup so the dashboard can draw them.
CREATE TABLE IF NOT EXISTS limits (
    name  text PRIMARY KEY,
    value numeric NOT NULL
);
"""

log = logging.getLogger("ingest")


def env(name, default=None):
    value = os.environ.get(name, default)
    if value is None:
        raise SystemExit(f"missing environment variable {name}")
    return value


def parse(text):
    """Parse one report CSV into [(utc timestamp, kWh), ...].

    Rows are consecutive 15-minute intervals starting at local midnight. Counting from
    midnight in UTC handles DST days (92 or 100 rows) without interpreting local times.
    """
    rows = list(csv.DictReader(io.StringIO(text.lstrip("﻿")), delimiter=";"))
    if not rows:
        return []
    day = dt.datetime.strptime(rows[0]["Datum von"][:10], "%d.%m.%Y")
    start = day.replace(tzinfo=TZ).astimezone(dt.timezone.utc)
    return [
        (start + i * STEP, float(row["Energiemenge in kWh"].replace(",", ".")))
        for i, row in enumerate(rows)
        if row["Energiemenge in kWh"]
    ]


def check(day, kwh, base_w, peak_kw, limits):
    """Return alert messages for one day of data."""
    alerts = []
    if kwh > limits["daily_kwh"]:
        alerts.append(f"{day}: daily consumption {kwh:.1f} kWh (limit {limits['daily_kwh']:g} kWh)")
    if base_w is not None and base_w > limits["baseload_w"]:
        alerts.append(f"{day}: night base load {base_w:.0f} W (limit {limits['baseload_w']:g} W)")
    if peak_kw > limits["spike_kw"]:
        alerts.append(f"{day}: 15-min peak {peak_kw:.1f} kW (limit {limits['spike_kw']:g} kW)")
    return alerts


def fetch(since):
    """Yield (filename, csv text) for every report CSV received since the given date."""
    with imaplib.IMAP4_SSL(env("IMAP_HOST", "imap.gmail.com")) as imap:
        imap.login(env("IMAP_USER"), env("IMAP_PASSWORD"))
        imap.select(env("IMAP_FOLDER", "INBOX"), readonly=True)
        sender = env("IMAP_SENDER", "vdi@linznetz.at")
        _, data = imap.search(None, "FROM", sender, "SINCE", since.strftime("%d-%b-%Y"))
        for num in data[0].split():
            _, msg = imap.fetch(num, "(BODY.PEEK[])")
            for part in email.message_from_bytes(msg[0][1]).walk():
                name = part.get_filename() or ""
                if name.lower().endswith(".csv"):
                    yield name, part.get_payload(decode=True).decode("utf-8")


def notify(message):
    url = os.environ.get("NTFY_URL")
    if not url:
        log.info("alert (ntfy not configured): %s", message)
        return
    req = urllib.request.Request(
        f"{url.rstrip('/')}/{env('NTFY_TOPIC', 'power')}",
        data=message.encode(),
        headers={"Title": "Power consumption alert", "Priority": "4", "Tags": "zap"},
    )
    if token := os.environ.get("NTFY_TOKEN"):
        req.add_header("Authorization", f"Bearer {token}")
    urllib.request.urlopen(req, timeout=10)
    log.info("alert sent: %s", message)


def run(conn, limits):
    empty = conn.execute("SELECT NOT EXISTS (SELECT 1 FROM readings)").fetchone()[0]
    today = dt.date.today()
    since = dt.date(2000, 1, 1) if empty else today - dt.timedelta(days=14)

    new_days = set()
    for name, text in fetch(since):
        rows = parse(text)
        if len(rows) not in (92, 96, 100):
            log.warning("%s: unexpected %d intervals", name, len(rows))
        if not rows:
            continue
        day = rows[0][0].astimezone(TZ).date()
        if not conn.execute("SELECT 1 FROM readings WHERE ts = %s", (rows[0][0],)).fetchone():
            new_days.add(day)
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO readings (ts, kwh) VALUES (%s, %s) "
                "ON CONFLICT (ts) DO UPDATE SET kwh = EXCLUDED.kwh",
                rows,
            )
        conn.commit()

    latest = conn.execute("SELECT max(day) FROM daily").fetchone()[0]
    log.info("imported %d new days, latest %s", len(new_days), latest)

    # Only alert on recent days, so the first backfill does not send years of alerts.
    for day in sorted(d for d in new_days if d >= today - dt.timedelta(days=7)):
        row = conn.execute(
            "SELECT kwh, base_w, peak_kw FROM daily WHERE day = %s", (day,)
        ).fetchone()
        for message in check(day, *row, limits):
            notify(message)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    interval = int(env("INTERVAL_MINUTES", "60")) * 60
    limits = {
        "daily_kwh": float(env("ALERT_DAILY_KWH", "12")),
        "baseload_w": float(env("ALERT_BASELOAD_W", "150")),
        "spike_kw": float(env("ALERT_SPIKE_KW", "4.5")),
    }
    while True:
        try:
            # Connection settings come from the standard PGHOST/PGUSER/PGPASSWORD/PGDATABASE.
            with psycopg.connect() as conn:
                conn.execute(SCHEMA)
                with conn.cursor() as cur:
                    cur.executemany(
                        "INSERT INTO limits VALUES (%s, %s) "
                        "ON CONFLICT (name) DO UPDATE SET value = EXCLUDED.value",
                        list(limits.items()),
                    )
                conn.commit()
                run(conn, limits)
            HEARTBEAT.touch()
        except Exception:
            log.exception("run failed")
        time.sleep(interval)


if __name__ == "__main__":
    main()
