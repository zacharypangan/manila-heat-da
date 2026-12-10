"""Archive ECMWF open-data forecasts over a Philippines box.

The ECMWF open-data portal keeps only the last ~12 runs (2-3 days), so this
script saves the runs we need every day, cropped to a small box so the
archive stays small (about 7.4 MB a day, ~2.7 GB a year, measured Dec 2026).

Each product is downloaded as global GRIB2 (only the requested fields, via
the index files), cropped to the box, written as NetCDF, and the global
GRIB2 file is deleted.

Usage:
    python archive_ecmwf.py --out ../data/ecmwf            # latest runs
    python archive_ecmwf.py --out ../data/ecmwf --date -1  # yesterday's runs
    python archive_ecmwf.py --dry-run                      # print the plan only

Data licence: CC BY 4.0, ECMWF open data. Attribute ECMWF when publishing.
"""

from __future__ import annotations

import argparse
import datetime as dt
import logging
import sys
import tempfile
from pathlib import Path

import cfgrib
import xarray as xr
from ecmwf.opendata import Client

# Whole Philippines (PAR land areas plus margin). Metro Manila is a subset.
# Output goes under <out>/<REGION>/ so archives from different boxes never mix
# (Dec 2026 runs before this change used a 13.5-15.5N, 120-122E box, saved
# directly under <out>/<product>/).
REGION = "ph"
LAT_N, LAT_S = 21.5, 4.5
LON_W, LON_E = 116.0, 127.0

# Surface parameters for heat index and its drivers. Missing ones are skipped.
SFC_PARAMS = ["2t", "2d", "10u", "10v", "msl", "tp", "tcc"]
ENS_PARAMS = ["2t", "2d"]

# Each product: model, resolution, run hours (UTC), steps, product type(s), params.
PRODUCTS = [
    dict(name="ifs-0p25", model="ifs", resol="0p25", runs=[0, 12],
         steps=list(range(0, 73, 3)), types=["fc"], params=SFC_PARAMS),
    dict(name="ifs-0p1", model="ifs", resol="0p1", runs=[0],
         steps=list(range(0, 73, 3)), types=["fc"], params=SFC_PARAMS),
    dict(name="aifs-single", model="aifs-single", resol="0p25", runs=[0, 12],
         steps=list(range(0, 73, 6)), types=["fc"], params=SFC_PARAMS),
    dict(name="aifs-ens", model="aifs-ens", resol="0p25", runs=[0],
         steps=list(range(0, 73, 6)), types=["cf", "pf"], params=ENS_PARAMS),
]

log = logging.getLogger("archive_ecmwf")


def crop(ds: xr.Dataset) -> xr.Dataset:
    """Crop a global lat/lon dataset to the box (handles either lat order)."""
    lat = ds["latitude"]
    lat_slice = slice(LAT_N, LAT_S) if lat[0] > lat[-1] else slice(LAT_S, LAT_N)
    return ds.sel(latitude=lat_slice, longitude=slice(LON_W, LON_E))


def grib_to_netcdf(grib: Path, out_nc: Path) -> list[Path]:
    """Open every hypercube in a GRIB file, crop it, write one NetCDF each."""
    written = []
    datasets = cfgrib.open_datasets(str(grib), backend_kwargs={"indexpath": ""})
    for i, ds in enumerate(datasets):
        small = crop(ds).load()
        target = out_nc if len(datasets) == 1 else out_nc.with_name(f"{out_nc.stem}_part{i}.nc")
        encoding = {v: {"zlib": True, "complevel": 4} for v in small.data_vars}
        small.to_netcdf(target, encoding=encoding)
        written.append(target)
    return written


def archive_one(client: Client, prod: dict, run_date: dt.date, hour: int,
                out_root: Path, dry_run: bool) -> bool:
    stamp = f"{run_date:%Y%m%d}{hour:02d}"
    out_dir = out_root / REGION / prod["name"] / f"{run_date:%Y}" / f"{run_date:%m}"
    out_nc = out_dir / f"{prod['name']}_{stamp}.nc"
    if out_nc.exists() or list(out_dir.glob(f"{out_nc.stem}_part*.nc")):
        log.info("skip %s %s (already archived)", prod["name"], stamp)
        return True
    if dry_run:
        log.info("would fetch %s %s -> %s", prod["name"], stamp, out_nc)
        return True

    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        grib = Path(tmp) / "global.grib2"
        request = dict(date=run_date.strftime("%Y%m%d"), time=hour,
                       step=prod["steps"], type=prod["types"], param=prod["params"],
                       target=str(grib))
        if prod["resol"] == "0p1":
            request["levtype"] = "sfc"
        try:
            client.retrieve(**request)
        except Exception as exc:  # retry param by param, some may not exist for this model
            log.warning("%s %s full request failed (%s); retrying per parameter",
                        prod["name"], stamp, exc)
            ok_any = False
            with open(grib, "wb") as sink:
                for param in prod["params"]:
                    part = Path(tmp) / f"{param}.grib2"
                    try:
                        client.retrieve(**{**request, "param": param, "target": str(part)})
                    except Exception as exc2:
                        log.warning("  %s missing: %s", param, exc2)
                        continue
                    sink.write(part.read_bytes())
                    ok_any = True
            if not ok_any:
                log.error("%s %s: nothing retrieved", prod["name"], stamp)
                return False
        files = grib_to_netcdf(grib, out_nc)
    size_kb = sum(f.stat().st_size for f in files) / 1024
    log.info("saved %s %s: %d file(s), %.0f KB", prod["name"], stamp, len(files), size_kb)
    return True


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=Path(__file__).resolve().parent.parent / "data" / "ecmwf")
    ap.add_argument("--date", type=int, default=None,
                    help="0 = today, -1 = yesterday (UTC). Default: today and yesterday, so a missed day is caught up.")
    ap.add_argument("--source", default="ecmwf", help="ecmwf, aws, google or azure")
    ap.add_argument("--only", nargs="*", help="product names to run, e.g. ifs-0p25 aifs-single")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    today = dt.datetime.now(dt.timezone.utc).date()
    offsets = [args.date] if args.date is not None else [-1, 0]
    now = dt.datetime.now(dt.timezone.utc)

    failures = 0
    for prod in PRODUCTS:
        if args.only and prod["name"] not in args.only:
            continue
        client = Client(source=args.source, model=prod["model"], resol=prod["resol"])
        for off in offsets:
            run_date = today + dt.timedelta(days=off)
            for hour in prod["runs"]:
                run_time = dt.datetime.combine(run_date, dt.time(hour), dt.timezone.utc)
                if now - run_time < dt.timedelta(hours=9):  # not published yet
                    continue
                if not archive_one(client, prod, run_date, hour, args.out, args.dry_run):
                    failures += 1
    log.info("done, %d failure(s)", failures)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
