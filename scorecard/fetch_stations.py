"""Download hourly station observations for Metro Manila from NOAA GHCNh.

Finds every GHCNh station inside the Metro Manila box, downloads its yearly
parquet files, keeps time, temperature and dew point (with quality codes),
and writes one tidy parquet file.

Usage:
    python scorecard/fetch_stations.py --years 2021 2026 --out data/stations
"""

from __future__ import annotations

import argparse
import io
import logging
import sys
from pathlib import Path

import pandas as pd
import requests

BASE = "https://www.ncei.noaa.gov/oa/global-historical-climatology-network/hourly"
STATION_LIST = f"{BASE}/doc/ghcnh-station-list.csv"
YEAR_FILE = BASE + "/access/by-year/{year}/parquet/GHCNh_{sid}_{year}.parquet"

# Metro Manila plus a small margin (catches Sangley Point, Cavite).
BOX = dict(lat_min=14.30, lat_max=14.90, lon_min=120.80, lon_max=121.20)

# GHCNh quality codes: ISD-style digits (0, 1, 4, 5, 9 = passed; 2, 3, 6, 7 =
# suspect or erroneous) and GHCNh letter flags (any letter = failed a GHCNh
# check). Masked codes are counted in the log.
BAD_DIGITS = {"2", "3", "6", "7"}

log = logging.getLogger("fetch_stations")
HEADERS = {"User-Agent": "heat-poc/0.1"}


def find_stations() -> pd.DataFrame:
    r = requests.get(STATION_LIST, timeout=120, headers=HEADERS)
    r.raise_for_status()
    st = pd.read_csv(io.BytesIO(r.content), dtype=str)
    st.columns = [c.strip().upper() for c in st.columns]
    id_col = next(c for c in st.columns if c in ("GHCN_ID", "ID", "STATION", "STATION_ID"))
    st["LAT"] = pd.to_numeric(st["LATITUDE"], errors="coerce")
    st["LON"] = pd.to_numeric(st["LONGITUDE"], errors="coerce")
    inside = st[st.LAT.between(BOX["lat_min"], BOX["lat_max"]) & st.LON.between(BOX["lon_min"], BOX["lon_max"])]
    inside = inside.rename(columns={id_col: "station_id"})
    log.info("station list columns: %s", list(st.columns))
    log.info("%d stations in box:\n%s", len(inside), inside.to_string(index=False))
    return inside


def pick(df: pd.DataFrame, *names: str) -> str | None:
    lower = {c.lower(): c for c in df.columns}
    for n in names:
        if n.lower() in lower:
            return lower[n.lower()]
    return None


def tidy(raw: pd.DataFrame, sid: str) -> pd.DataFrame:
    ts = pick(raw, "DATE", "TIMESTAMP")
    if ts:
        time = pd.to_datetime(raw[ts], utc=True, errors="coerce")
    else:
        y, m, d, h = (pick(raw, k) for k in ("Year", "Month", "Day", "Hour"))
        mi = pick(raw, "Minute")
        parts = {"year": raw[y], "month": raw[m], "day": raw[d], "hour": raw[h]}
        if mi:
            parts["minute"] = raw[mi]
        time = pd.to_datetime(pd.DataFrame(parts), utc=True, errors="coerce")
    out = pd.DataFrame({"station_id": sid, "time": time})
    for var, col_names in {"t2m": ("temperature",), "td2m": ("dew_point_temperature",)}.items():
        col = pick(raw, *col_names)
        qc = pick(raw, f"{col_names[0]}_Quality_Code") if col else None
        vals = pd.to_numeric(raw[col], errors="coerce") if col else pd.Series(float("nan"), index=raw.index)
        if qc:
            code = raw[qc].astype("string").str.strip().fillna("")
            bad = code.isin(BAD_DIGITS) | code.str.fullmatch(r"[A-Za-z]+").fillna(False)
            bad &= ~code.str.lower().isin(["nan", "none"])
            counts = code[bad].value_counts().to_dict()
            if counts:
                log.info("%s %s QC flags masked: %s", sid, var, counts)
            vals = vals.mask(bad.to_numpy())
        out[var] = vals.values
    # Physical sanity limits for Metro Manila (deg C).
    out.loc[~out.t2m.between(15, 45), "t2m"] = float("nan")
    out.loc[~out.td2m.between(5, 35), "td2m"] = float("nan")
    out.loc[out.td2m > out.t2m + 0.5, "td2m"] = float("nan")
    return out.dropna(subset=["time"]).drop_duplicates(["station_id", "time"])


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--years", nargs=2, type=int, default=[2021, 2026], metavar=("FIRST", "LAST"))
    ap.add_argument("--out", type=Path, default=Path("data/stations"))
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    args.out.mkdir(parents=True, exist_ok=True)

    stations = find_stations()
    if stations.empty:
        log.error("no stations found in box")
        return 1
    stations.to_csv(args.out / "stations.csv", index=False)

    frames = []
    schema_logged = False
    for sid in stations.station_id:
        for year in range(args.years[0], args.years[1] + 1):
            url = YEAR_FILE.format(year=year, sid=sid)
            r = requests.get(url, timeout=300, headers=HEADERS)
            if r.status_code == 404:
                log.info("%s %d: no file", sid, year)
                continue
            r.raise_for_status()
            raw = pd.read_parquet(io.BytesIO(r.content))
            if not schema_logged:
                log.info("parquet columns: %s", list(raw.columns))
                schema_logged = True
            t = tidy(raw, sid)
            log.info("%s %d: %d rows, t2m valid %d, td2m valid %d",
                     sid, year, len(t), t.t2m.notna().sum(), t.td2m.notna().sum())
            frames.append(t)
    if not frames:
        log.error("no data downloaded")
        return 1
    obs = pd.concat(frames, ignore_index=True).sort_values(["station_id", "time"])
    target = args.out / "obs_hourly.parquet"
    obs.to_parquet(target, index=False)
    log.info("wrote %s: %d rows", target, len(obs))
    return 0


if __name__ == "__main__":
    sys.exit(main())
