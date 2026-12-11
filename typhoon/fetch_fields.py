"""Cut western Pacific surface fields from open forecast archives.

For each model and initialisation time, saves mean sea level pressure, 10 m
wind and (where the model has it) accumulated precipitation, every 6 hours to
240 h, over 0-45 N, 100-170 E, as one small netCDF file:

    <out>/<model>/<YYYYmmddHH>.nc   variables msl (hPa), u10, v10 (m/s), tp (mm, from t0)

Sources (all anonymous, open):
  ifs, aifs        s3://ecmwf-forecasts (ECMWF open data, CC BY 4.0), GRIB2
                   byte ranges read via the .index files
  graphcast, pangu, fourcastnet, aurora
                   s3://noaa-oar-mlwp-data (NOAA/CIRA AI reforecast archive,
                   all initialised from IFS analyses), netCDF read by range

Environment: TYPHOON_MAX_LEAD (h, default 240), TYPHOON_RAIN=0 to skip rain.

Usage:
    python typhoon/fetch_fields.py --inits inits.txt --out data/typhoon/fields \
        --models ifs aifs graphcast pangu fourcastnet aurora --workers 6
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import tempfile
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import numpy as np
import pandas as pd
import requests
import xarray as xr

LAT = (0.0, 45.0)
LON = (100.0, 170.0)
STEPS = list(range(0, 241, 6))
MAX_LEAD = int(os.environ.get("TYPHOON_MAX_LEAD", "240"))
RAIN = os.environ.get("TYPHOON_RAIN", "1") == "1"  # 0: skip precipitation (saves ~25% of the download)

ECMWF = "https://ecmwf-forecasts.s3.amazonaws.com"
ECMWF_DIR = {"ifs": "ifs/0p25/oper", "aifs": "aifs-single/0p25/oper"}
MLWP = {
    "graphcast": "GRAP_v100_IFS",
    "pangu": "PANG_v100_IFS",
    "fourcastnet": "FOUR_v200_IFS",
    "aurora": "AURO_v100_IFS",
}
MODELS = list(ECMWF_DIR) + list(MLWP)

log = logging.getLogger("fetch_fields")
S = requests.Session()


def _get(url: str, headers: dict | None = None, tries: int = 4) -> requests.Response:
    for i in range(tries):
        try:
            r = S.get(url, headers=headers, timeout=120)
            if r.status_code in (200, 206, 404):
                return r
            log.warning("%s -> HTTP %s", url, r.status_code)
        except requests.RequestException as e:
            log.warning("%s -> %s", url, e)
        import time

        time.sleep(5 * (i + 1))
    raise RuntimeError(f"giving up on {url}")


def _cut(da: xr.DataArray) -> xr.DataArray:
    if "latitude" not in da.dims:
        da = da.rename({"lat": "latitude", "lon": "longitude"})
    da = da.assign_coords(longitude=(da.longitude % 360))
    lat = da.latitude.values
    sl = slice(LAT[1], LAT[0]) if lat[0] > lat[-1] else slice(*LAT)
    da = da.sel(latitude=sl, longitude=slice(*LON))
    return da.sortby("latitude")


def fetch_ecmwf(model: str, init: pd.Timestamp) -> xr.Dataset | None:
    d, h = init.strftime("%Y%m%d"), init.strftime("%H")
    base = f"{ECMWF}/{d}/{h}z/{ECMWF_DIR[model]}/{d}{h}0000"
    fields: dict[str, list] = {"msl": [], "10u": [], "10v": [], "tp": []}
    if not RAIN:
        fields.pop("tp")
    times = []
    for step in [s for s in STEPS if s <= MAX_LEAD]:
        r = _get(f"{base}-{step}h-oper-fc.index")
        if r.status_code == 404:
            if step == 0:
                return None
            break
        idx = [json.loads(line) for line in r.text.splitlines() if line.strip()]
        want = [e for e in idx if e.get("param") in fields and e.get("levtype") == "sfc"]
        got = {}
        for e in want:
            rng = f"bytes={e['_offset']}-{e['_offset'] + e['_length'] - 1}"
            msg = _get(f"{base}-{step}h-oper-fc.grib2", headers={"Range": rng}).content
            with tempfile.NamedTemporaryFile(suffix=".grib2", delete=False) as f:
                f.write(msg)
                tmp = f.name
            try:
                ds = xr.open_dataset(tmp, engine="cfgrib", backend_kwargs={"indexpath": ""})
                var = list(ds.data_vars)[0]
                vals = _cut(ds[var]).load().values
                if e["param"] == "tp" and ds[var].attrs.get("units", "m") == "m":
                    vals = vals * 1000.0  # IFS: metres; AIFS: kg m-2 = mm
                got[e["param"]] = vals
            finally:
                os.unlink(tmp)
        if "msl" not in got:
            break
        if step == 0 and "tp" not in got:
            got["tp"] = np.zeros_like(got["msl"])
        for k in fields:
            fields[k].append(got.get(k, np.full_like(got["msl"], np.nan)))
        times.append(init + pd.Timedelta(hours=step))
        if step == 0:
            lat, lon = _cut(ds[var]).latitude.values, _cut(ds[var]).longitude.values
    ds = xr.Dataset(
        {
            "msl": (("time", "latitude", "longitude"), np.array(fields["msl"]) / 100.0),
            "u10": (("time", "latitude", "longitude"), np.array(fields["10u"])),
            "v10": (("time", "latitude", "longitude"), np.array(fields["10v"])),
        } | ({"tp": (("time", "latitude", "longitude"), np.array(fields["tp"]))} if RAIN else {}),
        coords={"time": times, "latitude": lat, "longitude": lon},
    )
    return ds


def fetch_mlwp(model: str, init: pd.Timestamp) -> xr.Dataset | None:
    import s3fs

    code = MLWP[model]
    fs = s3fs.S3FileSystem(anon=True)
    key = f"noaa-oar-mlwp-data/{code}/{init:%Y}/{init:%m%d}/{code}_{init:%Y%m%d%H}_f000_f240_06.nc"
    if not fs.exists(key):
        return None
    with fs.open(key, block_size=2**22, cache_type="readahead") as f:
        src = xr.open_dataset(f, engine="h5netcdf")
        src = src.sel(time=src.time <= src.time[0] + np.timedelta64(MAX_LEAD, "h"))
        out = {}
        for v in ("msl", "u10", "v10") + (("apcp",) if RAIN else ()):
            if v in src:
                out[v] = _cut(src[v]).load()
    ds = xr.Dataset(out)
    ds = ds.where(np.abs(ds) < 1e20)  # fill values (some models have no t0 surface output)
    ds["msl"] = ds["msl"] / 100.0
    if "apcp" in ds:
        # 6-hourly accumulation (units vary between m and kg m-2); store mm since t0.
        a = ds["apcp"].fillna(0.0)
        if float(a.max()) < 5.0:  # metres
            a = a * 1000.0
        ds["tp"] = a.cumsum("time")
        ds = ds.drop_vars("apcp")
    elif RAIN:
        ds["tp"] = xr.full_like(ds["msl"], np.nan)
    return ds


def fetch_one(model: str, init: pd.Timestamp, out: Path) -> str:
    path = out / model / f"{init:%Y%m%d%H}.nc"
    if path.exists():
        return "cached"
    ds = fetch_ecmwf(model, init) if model in ECMWF_DIR else fetch_mlwp(model, init)
    if ds is None:
        return "missing"
    path.parent.mkdir(parents=True, exist_ok=True)
    ds = ds.astype("float32")
    enc = {v: {"zlib": True, "complevel": 4} for v in ds.data_vars}
    tmp = path.with_suffix(".tmp")
    ds.to_netcdf(tmp, encoding=enc, engine="h5netcdf")
    tmp.rename(path)
    return f"saved {ds.sizes['time']} steps"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--inits", type=Path, required=True, help="text file, one YYYYmmddHH per line")
    ap.add_argument("--out", type=Path, default=Path("data/typhoon/fields"))
    ap.add_argument("--models", nargs="+", default=MODELS, choices=MODELS)
    ap.add_argument("--workers", type=int, default=6, help="parallel processes")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    inits = [pd.Timestamp(line.strip()[:8] + "T" + line.strip()[8:10]) for line in args.inits.read_text().split() if line.strip()]
    jobs = [(m, t) for t in inits for m in args.models]
    log.info("%d inits x %d models = %d jobs", len(inits), len(args.models), len(jobs))
    fails = 0
    with ProcessPoolExecutor(args.workers) as ex:
        futs = {ex.submit(fetch_one, m, t, args.out): (m, t) for m, t in jobs}
        for f in as_completed(futs):
            m, t = futs[f]
            try:
                log.info("%s %s: %s", m, t, f.result())
            except Exception as e:  # keep going; a rerun retries
                fails += 1
                log.error("%s %s failed: %s", m, t, e)
    log.info("done, %d failures", fails)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
