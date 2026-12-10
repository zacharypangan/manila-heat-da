"""Extract past IFS ENS and AIFS Single forecasts at Metro Manila stations.

Reads the dynamical.org Zarr archives of ECMWF open data (CC BY 4.0):
  - ecmwf-ifs-ens-forecast-15-day-0-25-degree: 00 UTC runs from Oct 2020,
    51 members (member 0 = control), 3-hourly to 144 h
  - ecmwf-aifs-single-forecast: 6-hourly runs from Apr 2024, 6-hourly steps
Only 00 UTC runs in the March-May hot season, leads 0-72 h, are kept, and
values are bilinearly interpolated to each station.

Usage:
    python scorecard/fetch_forecasts.py --stations data/stations/stations.csv \
        --seasons 2021 2022 2023 2024 2025 2026 --out data/forecasts
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import xarray as xr



DATASETS = {
    "ifs-ens": "ecmwf-ifs-ens-forecast-15-day-0-25-degree",
    "aifs-single": "ecmwf-aifs-single-forecast",
}
VARS = {"temperature_2m": "t2m", "dew_point_temperature_2m": "td2m"}
MAX_LEAD_H = 72
SUBSET = dict(lat=(13.9, 15.3), lon=(120.4, 121.6))

log = logging.getLogger("fetch_forecasts")


def season_inits(ds: xr.Dataset, year: int) -> np.ndarray:
    t = pd.DatetimeIndex(ds.init_time.values)
    keep = (t.year == year) & (t.month.isin([3, 4, 5])) & (t.hour == 0)
    return ds.init_time.values[keep]


def to_table(da_t: xr.DataArray, da_td: xr.DataArray, model: str, stations: pd.DataFrame) -> pd.DataFrame:
    df = xr.Dataset({"t2m": da_t, "td2m": da_td}).to_dataframe().reset_index()
    df["station_id"] = stations.station_id.to_numpy()[df["station"].to_numpy()]
    df["lead_h"] = (pd.to_timedelta(df["lead_time"]) / pd.Timedelta(hours=1)).round().astype(int)
    df["valid_time"] = pd.to_datetime(df["init_time"]) + pd.to_timedelta(df["lead_h"], unit="h")
    df["model"] = model
    cols = ["model", "init_time", "lead_h", "valid_time", "station_id", "t2m", "td2m"]
    if "ensemble_member" in df.columns:
        cols.insert(1, "ensemble_member")
    return df[cols]


def process(name: str, ds_id: str, years: list[int], stations: pd.DataFrame, out: Path) -> None:
    import dynamical_catalog  # dynamical-catalog>=0.8.0

    ds = dynamical_catalog.open(ds_id, chunks=None)
    log.info("%s: dims %s, vars %s", name, dict(ds.sizes), list(ds.data_vars)[:20])
    ds = ds[list(VARS)]
    lat_desc = bool(ds.latitude[0] > ds.latitude[-1])
    lat_sl = slice(SUBSET["lat"][1], SUBSET["lat"][0]) if lat_desc else slice(*SUBSET["lat"])
    ds = ds.sel(latitude=lat_sl, longitude=slice(*SUBSET["lon"]))
    ds = ds.sel(lead_time=ds.lead_time <= np.timedelta64(MAX_LEAD_H, "h"))
    lat = xr.DataArray(stations.LAT.to_numpy(float), dims="station")
    lon = xr.DataArray(stations.LON.to_numpy(float), dims="station")

    for year in years:
        target = out / f"{name}_{year}.parquet"
        if target.exists():
            log.info("skip %s (exists)", target)
            continue
        inits = season_inits(ds, year)
        if len(inits) == 0:
            log.info("%s %d: no runs in archive", name, year)
            continue
        log.info("%s %d: %d runs, loading...", name, year, len(inits))
        sub = ds.sel(init_time=inits).load().sortby("latitude")
        pts = sub.interp(latitude=lat, longitude=lon)
        t, td = pts["temperature_2m"], pts["dew_point_temperature_2m"]
        if "ensemble_member" in pts.dims:
            to_table(t, td, name + "-members", stations).to_parquet(out / f"{name}-members_{year}.parquet", index=False)
            parts = [
                to_table(t.sel(ensemble_member=0), td.sel(ensemble_member=0), "ifs-ens-control", stations),
                to_table(t.mean("ensemble_member"), td.mean("ensemble_member"), "ifs-ens-mean", stations),
            ]
            table = pd.concat([p.drop(columns="ensemble_member", errors="ignore") for p in parts])
        else:
            table = to_table(t, td, name, stations)
        table.to_parquet(target, index=False)
        log.info("wrote %s: %d rows", target, len(table))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--stations", type=Path, default=Path("data/stations/stations.csv"))
    ap.add_argument("--seasons", nargs="+", type=int, default=[2021, 2022, 2023, 2024, 2025, 2026])
    ap.add_argument("--only", nargs="*", choices=list(DATASETS))
    ap.add_argument("--out", type=Path, default=Path("data/forecasts"))
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    args.out.mkdir(parents=True, exist_ok=True)
    stations = pd.read_csv(args.stations)
    for name, ds_id in DATASETS.items():
        if args.only and name not in args.only:
            continue
        process(name, ds_id, args.seasons, stations, args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
