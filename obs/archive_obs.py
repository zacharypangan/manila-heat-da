"""Forward archive of live open station reports that keep no public history.

Two sources, both public web pages:
  - CWOP citizen weather stations in Metro Manila, as raw APRS packets from
    findU (findu.com keeps about 10 days, so running every few hours loses
    nothing). Older history is in MADIS: see obs/fetch_madis.py.
  - PAGASA's "Latest Automated Weather Stations" table
    (bagong.pagasa.dost.gov.ph/automated-weather-station), which shows only the
    latest 10-minute report of each AWS, in whole deg C and %. Run hourly to
    build a record. Science Garden (Quezon City) is the only Metro Manila AWS
    on it; ring stations outside Metro Manila are kept too.

Each source appends to <out>/<source>_<YYYYMM>.parquet, de-duplicated on
(station_id, time).

Usage:
    python obs/archive_obs.py --out data/obs_live
"""

from __future__ import annotations

import argparse
import io
import logging
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from obs import aprs  # noqa: E402

FINDU_RAW = "http://www.findu.com/cgi-bin/rawwx.cgi"
FINDU_NEAR = "http://www.findu.com/cgi-bin/wxnear.cgi"
PAGASA_AWS = "https://bagong.pagasa.dost.gov.ph/automated-weather-station"
CENTER = (14.58, 121.02)
RADIUS_KM = 30
# Seen live 15 Dec 2026 (FW*) or in MADIS 2025-26; the nearby-list lookup adds new ones.
KNOWN_CWOP = ["FW0027", "FW9028", "EW0758", "GW6113", "GW3645"]
HEADERS = {"User-Agent": "heat-poc/0.1 (open-data research)"}
PHT = "Asia/Manila"

log = logging.getLogger("archive_obs")


def cwop_calls(session: requests.Session) -> list[str]:
    calls = set(KNOWN_CWOP)
    try:
        r = session.get(FINDU_NEAR, params={"lat": CENTER[0], "lon": CENTER[1], "radius": RADIUS_KM,
                                            "hours": 48, "units": "metric"}, timeout=60)
        r.raise_for_status()
        for call, dist in re.findall(r"call=([A-Z0-9-]+)[^>]*>[^<]*</a>\s*</td>\s*<td[^>]*>\s*([\d.]+)", r.text):
            if float(dist) <= RADIUS_KM:
                calls.add(call)
    except requests.RequestException as e:
        log.warning("findU nearby list failed: %s", e)
    return sorted(calls)


def parse_findu_raw(html: str, ref: datetime) -> pd.DataFrame:
    text = re.sub(r"<br\s*/?>", "\n", html).replace("&gt;", ">").replace("&lt;", "<")
    rows = [aprs.parse(line, ref) for line in text.splitlines() if ">" in line and ":" in line]
    return pd.DataFrame([r for r in rows if r])


def fetch_cwop(session: requests.Session) -> pd.DataFrame:
    now = datetime.now(timezone.utc)
    frames = []
    for call in cwop_calls(session):
        try:
            r = session.get(FINDU_RAW, params={"call": call, "start": 240, "length": 240}, timeout=120)
            r.raise_for_status()
        except requests.RequestException as e:
            log.warning("%s: %s", call, e)
            continue
        df = parse_findu_raw(r.text, now)
        log.info("CWOP %s: %d reports", call, len(df))
        frames.append(df)
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def _num(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s.astype(str).str.extract(r"(-?[\d.]+)")[0], errors="coerce")


def parse_pagasa_aws(html: str) -> pd.DataFrame:
    tables = pd.read_html(io.StringIO(html))
    t = next(x for x in tables if any("Site" in str(c) for c in x.columns))
    t.columns = [str(c).strip() for c in t.columns]
    time = pd.to_datetime(t["Last Updated"].astype(str).str.replace(",", "", regex=False),
                          format="%B %d %Y %I:%M %p", errors="coerce")
    out = pd.DataFrame({
        "station_id": "PAGASA_AWS:" + t["Site ID"].astype(str),
        "name": t["Site Name"].astype(str),
        "time": time.dt.tz_localize(PHT).dt.tz_convert("UTC"),
        "t2m": _num(t["Temperature"]),
        "rh": _num(t["Humidity"]),
        "pres_hpa": _num(t["Pressure"]),
    })
    out["td2m"] = [aprs.dewpoint_c(a, b) for a, b in zip(out.t2m, out.rh)]
    out = out.dropna(subset=["time"])
    # Drop stale reports (the page keeps a station's last report for weeks).
    now = pd.Timestamp.now(tz="UTC")
    return out[(out.time <= now + pd.Timedelta(minutes=30)) & (out.time >= now - pd.Timedelta(hours=3))]


def fetch_pagasa(session: requests.Session) -> pd.DataFrame:
    r = session.get(PAGASA_AWS, timeout=120)
    r.raise_for_status()
    df = parse_pagasa_aws(r.text)
    log.info("PAGASA AWS: %d fresh reports, Science Garden: %s", len(df),
             df[df.station_id == "PAGASA_AWS:98"][["time", "t2m", "rh"]].to_dict("records"))
    return df


def append(df: pd.DataFrame, out: Path, source: str) -> None:
    if df.empty:
        return
    for month, part in df.groupby(df.time.dt.strftime("%Y%m")):
        path = out / f"{source}_{month}.parquet"
        if path.exists():
            part = pd.concat([pd.read_parquet(path), part], ignore_index=True)
        part = part.drop_duplicates(["station_id", "time"], keep="last").sort_values(["station_id", "time"])
        part.to_parquet(path, index=False)
        log.info("%s: %d rows", path, len(part))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=Path("data/obs_live"))
    ap.add_argument("--sources", nargs="+", default=["cwop", "pagasa_aws"])
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    args.out.mkdir(parents=True, exist_ok=True)
    session = requests.Session()
    session.headers.update(HEADERS)
    status = 0
    for name, fn in {"cwop": fetch_cwop, "pagasa_aws": fetch_pagasa}.items():
        if name not in args.sources:
            continue
        try:
            append(fn(session), args.out, name)
        except Exception as e:  # keep the other source going
            log.exception("%s failed: %s", name, e)
            status = 1
    return status


if __name__ == "__main__":
    sys.exit(main())
