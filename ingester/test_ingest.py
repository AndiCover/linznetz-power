import datetime as dt

from ingest import check, parse

UTC = dt.timezone.utc
OLD_HEADER = "Datum von;Datum bis;Energiemenge in kWh;Ersatzwert"
NEW_HEADER = (
    "Datum von;Datum bis;Energiemenge in kWh;Ersatzwert;"
    "Restnetzbezug in kWh (Energiegemeinschaft);Status (Energiegemeinschaft)"
)
LIMITS = {"daily_kwh": 12, "baseload_w": 150, "spike_kw": 4.5}


def report(header, day, count, extra=""):
    """Synthetic report: `count` rows of 0,100 kWh labelled with naive local times."""
    start = dt.datetime.strptime(day, "%d.%m.%Y")
    rows = [header]
    for i in range(count):
        a, b = start + i * dt.timedelta(minutes=15), start + (i + 1) * dt.timedelta(minutes=15)
        rows.append(f"{a:%d.%m.%Y %H:%M};{b:%d.%m.%Y %H:%M};0,100;{extra}")
    return "\n".join(rows) + "\n"


def test_old_header():
    rows = parse(report(OLD_HEADER, "20.02.2024", 96))
    assert len(rows) == 96
    assert rows[0] == (dt.datetime(2024, 2, 19, 23, 0, tzinfo=UTC), 0.1)  # CET = UTC+1
    assert rows[-1][0] == dt.datetime(2024, 2, 20, 22, 45, tzinfo=UTC)


def test_new_header_with_bom():
    rows = parse("﻿" + report(NEW_HEADER, "04.12.2026", 96, extra=";;NV"))
    assert len(rows) == 96
    assert rows[0][0] == dt.datetime(2026, 12, 3, 23, 0, tzinfo=UTC)


def test_spring_dst_day_has_92_intervals():
    rows = parse(report(NEW_HEADER, "29.03.2026", 92, extra=";;F"))
    assert rows[0][0] == dt.datetime(2026, 3, 28, 23, 0, tzinfo=UTC)  # CET
    assert rows[-1][0] == dt.datetime(2026, 3, 29, 21, 45, tzinfo=UTC)  # 23:45 CEST


def test_autumn_dst_day_has_100_intervals():
    rows = parse(report(OLD_HEADER, "27.10.2024", 100))
    assert rows[0][0] == dt.datetime(2024, 10, 26, 22, 0, tzinfo=UTC)  # CEST
    assert rows[-1][0] == dt.datetime(2024, 10, 27, 22, 45, tzinfo=UTC)  # 23:45 CET
    assert len({ts for ts, _ in rows}) == 100


def test_decimal_comma():
    text = OLD_HEADER + "\n04.12.2026 00:00;04.12.2026 00:15;1,234;\n"
    assert parse(text)[0][1] == 1.234


def test_check_quiet_day():
    assert check(dt.date(2026, 12, 4), 6.0, 60, 2.0, LIMITS) == []


def test_check_all_limits():
    alerts = check(dt.date(2026, 12, 4), 15.0, 200, 5.0, LIMITS)
    assert len(alerts) == 3
    assert "15.0 kWh" in alerts[0] and "200 W" in alerts[1] and "5.0 kW" in alerts[2]
