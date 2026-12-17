"""Download citizen (CWOP/APRSWXNET) and other public mesonet reports for
Metro Manila from the NOAA MADIS public archive.

MADIS keeps every hour of its unrestricted surface mesonet data, worldwide,
at madis-data.ncep.noaa.gov/madisPublic1 (no login). Each hourly file is about
29 MB gzipped (440 MB unpacked), so by default only the four synoptic hours
used by the evaluation (00, 06, 12, 18 UTC) of the March-May hot seasons are
read. Each file is streamed to a temporary file, cut to the Metro Manila box,
and deleted.

Output, in the same layout as scorecard/fetch_stations.py:
    <out>/obs_hourly.parquet  station_id, time, t2m, td2m (deg C) + provider, qc
    <out>/stations.csv        station_id, LAT, LON, ELEV, provider, n_obs

Quality control: MADIS "DD" flags; V (verified), S (screened), C (coarse
pass) and G (subjective good) are kept; Q (questioned), X (failed) and
B (subjective bad) are dropped; Z (no QC yet) is kept but counted.

Usage:
    python obs/fetch_madis.py --seasons 2024 2025 2026 --out data/stations_madis
    python obs/fetch_madis.py --dates 2025-04-15 --hours 6 --out /tmp/madis_test
"""

from __future__ import annotations

import argparse
import gzip
import logging
import shutil
import sys
import tempfile
import time as _time
from pathlib import Path

import numpy as np
import pandas as pd
import requests

BASE = "https://madis-data.ncep.noaa.gov/madisPublic1/data/archive"
URL = BASE + "/{t:%Y/%m/%d}/LDAD/mesonet/netCDF/{t:%Y%m%d_%H}00.gz"
BOX = dict(lat_min=14.30, lat_max=14.90, lon_min=120.80, lon_max=121.20)
GOOD_QC = {"V", "S", "C", "G", "Z"}
HEADERS = {"User-Agent": "heat-poc/0.1 (open-data research)"}

log = logging.getLogger("fetch_madis")


def _chars(var) -> np.ndarray:
    import netCDF4

    var.set_auto_chartostring(False)
    raw = np.ma.filled(var[:], b"")
    if raw.ndim == 1:  # one character per record (e.g. MADIS "DD" flags)
        return np.array([x.decode("latin1") if isinstance(x, bytes) else str(x) for x in raw]).astype(str)
    out = netCDF4.chartostring(raw, encoding="latin1")
    return np.char.strip(np.asarray(out).astype(str))


def _num(nc, name: str, idx: np.ndarray) -> np.ndarray:
    if name not in nc.variables:
        return np.full(idx.size, np.nan)
    v = nc.variables[name][:]
    return np.ma.filled(np.ma.asarray(v, dtype=float), np.nan)[idx]


def read_box(path: Path) -> pd.DataFrame:
    """Read one unpacked MADIS mesonet netCDF file, keep reports inside BOX."""
    import netCDF4

    with netCDF4.Dataset(path) as nc:
        nc.set_auto_mask(True)
        lat = np.ma.filled(np.ma.asarray(nc.variables["latitude"][:], dtype=float), np.nan)
        lon = np.ma.filled(np.ma.asarray(nc.variables["longitude"][:], dtype=float), np.nan)
        idx = np.where((lat >= BOX["lat_min"]) & (lat <= BOX["lat_max"])
                       & (lon >= BOX["lon_min"]) & (lon <= BOX["lon_max"]))[0]
        if idx.size == 0:
            return pd.DataFrame()
        sid = _chars(nc.variables["stationId"])[idx]
        prov = _chars(nc.variables["dataProvider"])[idx] if "dataProvider" in nc.variables else np.full(idx.size, "")
        tobs = _num(nc, "observationTime", idx)
        df = pd.DataFrame({
            "madis_id": sid,
            "provider": prov,
            "time": pd.to_datetime(tobs, unit="s", utc=True),
            "LAT": lat[idx],
            "LON": lon[idx],
            "ELEV": _num(nc, "elevation", idx),
            "t_k": _num(nc, "temperature", idx),
            "td_k": _num(nc, "dewpoint", idx),
            "rh": _num(nc, "relHumidity", idx),
        })
        for v in ("temperature", "dewpoint"):
            dd = f"{v}DD"
            df[f"{v}_qc"] = _chars(nc.variables[dd])[idx] if dd in nc.variables else ""
    return df


def tidy(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    out = df.copy()
    out["station_id"] = "MADIS:" + out.provider.str.replace(" ", "_") + ":" + out.madis_id
    out["t2m"] = out.t_k - 273.15
    out["td2m"] = out.td_k - 273.15
    out.loc[~out.temperature_qc.isin(GOOD_QC), "t2m"] = np.nan
    out.loc[~out.dewpoint_qc.isin(GOOD_QC), "td2m"] = np.nan
    # Same physical limits as fetch_stations.py.
    out.loc[~out.t2m.between(15, 45), "t2m"] = np.nan
    out.loc[~out.td2m.between(5, 35), "td2m"] = np.nan
    out.loc[out.td2m > out.t2m + 0.5, "td2m"] = np.nan
    return out


def fetch_hour(t: pd.Timestamp, session: requests.Session, tmp: Path, retries: int = 3) -> pd.DataFrame:
    url = URL.format(t=t)
    for attempt in range(retries):
        try:
            with session.get(url, stream=True, timeout=300) as r:
                if r.status_code == 404:
                    log.info("%s: no file", url)
                    return pd.DataFrame()
                r.raise_for_status()
                gz = tmp / "hour.gz"
                with open(gz, "wb") as f:
                    for chunk in r.iter_content(1 << 20):
                        f.write(chunk)
            nc = tmp / "hour.nc"
            with gzip.open(gz, "rb") as src, open(nc, "wb") as dst:
                shutil.copyfileobj(src, dst, 1 << 20)
            gz.unlink()
            df = read_box(nc)
            nc.unlink()
            return df
        except (requests.RequestException, OSError) as e:
            log.warning("%s attempt %d: %s", url, attempt + 1, e)
            _time.sleep(10 * (attempt + 1))
    log.error("%s: giving up", url)
    return pd.DataFrame()


def hours_for(args) -> list[pd.Timestamp]:
    if args.dates:
        days = pd.to_datetime(args.dates, utc=True)
    else:
        days = pd.DatetimeIndex([], tz="UTC")
        for y in args.seasons:
            days = days.append(pd.date_range(f"{y}-03-01", f"{y}-05-31", freq="D", tz="UTC"))
    days = days[days <= pd.Timestamp.now(tz="UTC") - pd.Timedelta(hours=3)]
    return [d + pd.Timedelta(hours=h) for d in days for h in args.hours]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--seasons", nargs="+", type=int, default=[2024, 2025, 2026])
    ap.add_argument("--dates", nargs="+", help="explicit days (YYYY-MM-DD) instead of seasons")
    ap.add_argument("--hours", nargs="+", type=int, default=[0, 6, 12, 18])
    ap.add_argument("--out", type=Path, default=Path("data/stations_madis"))
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    args.out.mkdir(parents=True, exist_ok=True)

    # Resume: one small parquet per hour under parts/.
    parts = args.out / "parts"
    parts.mkdir(exist_ok=True)
    session = requests.Session()
    session.headers.update(HEADERS)
    todo = hours_for(args)
    log.info("%d hourly files to read", len(todo))
    with tempfile.TemporaryDirectory() as td:
        for i, t in enumerate(todo, 1):
            part = parts / f"{t:%Y%m%d_%H}.parquet"
            if part.exists():
                continue
            df = fetch_hour(t, session, Path(td))
            df.to_parquet(part, index=False)
            log.info("[%d/%d] %s: %d reports in box, providers %s", i, len(todo), t,
                     len(df), df.provider.value_counts().to_dict() if len(df) else {})

    frames = [pd.read_parquet(p) for p in sorted(parts.glob("*.parquet"))]
    frames = [f for f in frames if len(f)]
    if not frames:
        log.error("no reports in box")
        return 1
    obs = tidy(pd.concat(frames, ignore_index=True))
    for v in ("temperature_qc", "dewpoint_qc"):
        log.info("%s flags: %s", v, obs[v].value_counts().to_dict())
    obs = obs.drop_duplicates(["station_id", "time"]).sort_values(["station_id", "time"])
    obs[["station_id", "time", "t2m", "td2m", "rh", "provider", "temperature_qc", "dewpoint_qc"]].to_parquet(
        args.out / "obs_hourly.parquet", index=False)
    st = (obs.groupby("station_id")
             .agg(LAT=("LAT", "median"), LON=("LON", "median"), ELEV=("ELEV", "median"),
                  provider=("provider", "first"), n_obs=("t2m", "count"),
                  first=("time", "min"), last=("time", "max"))
             .reset_index())
    st.to_csv(args.out / "stations.csv", index=False)
    log.info("stations:\n%s", st.to_string(index=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
