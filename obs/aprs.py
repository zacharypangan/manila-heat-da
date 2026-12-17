"""Parse APRS weather packets (CWOP citizen stations) into SI units.

A CWOP packet looks like
    FW9028>APN000,TCPXX*,qAX,CWOP-5:@141832z1426.42N/12102.39E_105/002g006t080r000p000P000b10130h83L000eMB55
The timestamp (DDHHMMz, UTC) carries no month or year, so the caller gives a
reference time (when the packet was fetched) and the latest matching day on or
before it is used.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

import numpy as np

_HEAD = re.compile(r"^(?P<call>[A-Z0-9-]+)>[^:]*:(?P<body>.*)$")
_TS_POS = re.compile(
    r"^[@/](?P<d>\d{2})(?P<h>\d{2})(?P<m>\d{2})z"
    r"(?P<lat>\d{4}\.\d{2})(?P<ns>[NS]).(?P<lon>\d{5}\.\d{2})(?P<ew>[EW])_"
)
_FIELDS = re.compile(r"(?P<k>[cgtrpPhbsL])(?P<v>-?\d{1,5}|\.{2,5}|\s{2,5})")


def _deg(v: str, deg_digits: int) -> float:
    return int(v[:deg_digits]) + float(v[deg_digits:]) / 60.0


def _resolve_day(day: int, hour: int, minute: int, ref: datetime) -> datetime | None:
    for back in range(0, 3):
        month_start = (ref.replace(day=1) - timedelta(days=28 * back)).replace(day=1)
        try:
            t = month_start.replace(day=day, hour=hour, minute=minute, second=0, microsecond=0)
        except ValueError:
            continue
        if t <= ref + timedelta(minutes=10):
            return t
    return None


def dewpoint_c(t_c: float, rh: float) -> float:
    """Magnus dew point (deg C) from temperature (deg C) and relative humidity (%)."""
    if not np.isfinite(t_c) or not np.isfinite(rh) or rh <= 0:
        return float("nan")
    a, b = 17.625, 243.04
    g = np.log(rh / 100.0) + a * t_c / (b + t_c)
    return float(b * g / (a - g))


def parse(line: str, ref: datetime) -> dict | None:
    """One APRS line -> {station_id, time, lat, lon, t2m, rh, td2m, pres_hpa}, or None."""
    m = _HEAD.match(line.strip())
    if not m:
        return None
    body = m["body"]
    p = _TS_POS.match(body)
    if not p:
        return None
    ref = ref.astimezone(timezone.utc)
    time = _resolve_day(int(p["d"]), int(p["h"]), int(p["m"]), ref)
    if time is None:
        return None
    lat = _deg(p["lat"], 2) * (1 if p["ns"] == "N" else -1)
    lon = _deg(p["lon"], 3) * (1 if p["ew"] == "E" else -1)
    rest = body[p.end():]
    # Wind direction/speed "ddd/sss" comes first; skip it.
    rest = rest[7:] if re.match(r"^[\d.]{3}/[\d.]{3}", rest) else rest
    vals: dict[str, float] = {}
    for f in _FIELDS.finditer(rest):
        k, v = f["k"], f["v"]
        if k in vals:
            continue
        try:
            vals[k] = float(int(v))
        except ValueError:
            vals[k] = float("nan")
    t_f = vals.get("t", float("nan"))
    t_c = (t_f - 32.0) * 5.0 / 9.0 if np.isfinite(t_f) else float("nan")
    rh = vals.get("h", float("nan"))
    if rh == 0:
        rh = 100.0  # APRS sends h00 for 100 %
    b = vals.get("b", float("nan"))
    return {
        "station_id": f"CWOP:{m['call']}",
        "time": time,
        "lat": round(lat, 5),
        "lon": round(lon, 5),
        "t2m": round(t_c, 2) if np.isfinite(t_c) else float("nan"),
        "rh": rh,
        "td2m": round(dewpoint_c(t_c, rh), 2),
        "pres_hpa": b / 10.0 if np.isfinite(b) else float("nan"),
    }
