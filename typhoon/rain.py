"""Score 24 h rainfall near each storm for the models that forecast rain
(IFS, AIFS, GraphCast) against satellite rainfall (NOAA CMORPH, 0.25 deg,
daily 00-00 UTC, open from NCEI).

For each 00 UTC forecast start and each forecast day 1-5, the verification
area is every grid point within RADIUS_KM of the best-track positions during
that day. Scores pool all points and cases: area-mean bias, mean absolute
error, and the critical success index (CSI) for >= 50 and >= 100 mm/day.
Only cases where all rain models have a forecast are used.

Usage:
    python typhoon/rain.py --data data/typhoon --out typhoon/results
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import requests
import xarray as xr

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from typhoon.besttrack import is_active  # noqa: E402
from typhoon.tracker import haversine  # noqa: E402

RAIN_MODELS = ["ifs", "aifs", "graphcast"]
RADIUS_KM = 500.0
THRESH = (50.0, 100.0)
CMORPH = ("https://www.ncei.noaa.gov/data/cmorph-high-resolution-global-precipitation-estimates/"
          "access/daily/0.25deg/{d:%Y}/{d:%m}/CMORPH_V1.0_ADJ_0.25deg-DLY_00Z_{d:%Y%m%d}.nc")
log = logging.getLogger("rain")


def obs_day(day: pd.Timestamp, cache: Path, lat, lon) -> xr.DataArray | None:
    f = cache / f"cmorph_{day:%Y%m%d}.nc"
    if not f.exists():
        r = requests.get(CMORPH.format(d=day), timeout=300, headers={"User-Agent": "typhoon-scorecard/0.1"})
        if r.status_code != 200:
            log.warning("CMORPH %s: HTTP %s", day.date(), r.status_code)
            return None
        cache.mkdir(parents=True, exist_ok=True)
        f.write_bytes(r.content)
    ds = xr.open_dataset(f)
    var = "cmorph" if "cmorph" in ds else list(ds.data_vars)[0]
    da = ds[var].squeeze(drop=True)
    da = da.rename({k: v for k, v in {"lat": "latitude", "lon": "longitude"}.items() if k in da.dims})
    da = da.assign_coords(longitude=da.longitude % 360).sortby("latitude")
    return da.interp(latitude=lat, longitude=lon, method="nearest").load()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", type=Path, default=Path("data/typhoon"))
    ap.add_argument("--out", type=Path, default=Path("typhoon/results"))
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    bt = pd.read_parquet(args.data / "besttrack.parquet")
    act = bt[is_active(bt)]
    inits = sorted({pd.Timestamp(p.stem[:8]) for p in (args.data / "fields" / "ifs").glob("*00.nc")})
    rows = []
    for t0 in inits:
        files = {m: args.data / "fields" / m / f"{t0:%Y%m%d}00.nc" for m in RAIN_MODELS}
        if not all(f.exists() for f in files.values()):
            continue
        fc = {m: xr.open_dataset(f).tp.load() for m, f in files.items()}
        lat, lon = fc["ifs"].latitude.values, fc["ifs"].longitude.values
        LAT, LON = np.meshgrid(lat, lon, indexing="ij")
        for day in range(1, 6):
            d0, d1 = t0 + pd.Timedelta(days=day - 1), t0 + pd.Timedelta(days=day)
            pos = act[(act.time >= d0) & (act.time <= d1)]
            if pos.empty:
                continue
            mask = np.zeros(LAT.shape, bool)
            for _, p in pos.iterrows():
                mask |= haversine(p.lat, p.lon, LAT, LON) <= RADIUS_KM
            ob = obs_day(d0, args.data / "cmorph", lat, lon)
            if ob is None:
                continue
            o = ob.values[mask]
            for m in RAIN_MODELS:
                tp = fc[m]
                try:
                    f = (tp.sel(time=d1) - tp.sel(time=d0)).values[mask]
                except KeyError:
                    continue
                ok = np.isfinite(o) & np.isfinite(f)
                fo, oo = np.clip(f[ok], 0, None), o[ok]
                row = dict(init=t0, day=day, model=m, n=int(ok.sum()), fc_mean=fo.mean(), obs_mean=oo.mean(),
                           mae=np.abs(fo - oo).mean(), obs_max=oo.max() if len(oo) else np.nan, fc_max=fo.max() if len(fo) else np.nan)
                for th in THRESH:
                    row[f"hits{int(th)}"] = int(((fo >= th) & (oo >= th)).sum())
                    row[f"miss{int(th)}"] = int(((fo < th) & (oo >= th)).sum())
                    row[f"fa{int(th)}"] = int(((fo >= th) & (oo < th)).sum())
                rows.append(row)
    if not rows:
        log.error("no rainfall cases (no CMORPH days or no forecasts)")
        return 1
    cases = pd.DataFrame(rows)
    full = cases.groupby(["init", "day"]).model.nunique()
    keep = full[full == len(RAIN_MODELS)].index
    cases = cases.set_index(["init", "day"]).loc[keep].reset_index()
    cases.to_csv(args.out / "rain_cases.csv", index=False, float_format="%.2f")
    g = cases.groupby(["day", "model"])
    w = lambda c: (cases.loc[c.index, c.name] * cases.loc[c.index, "n"]).sum() / cases.loc[c.index, "n"].sum()
    summ = pd.DataFrame({
        "cases": g.size(),
        "fc_mean_mm": g.fc_mean.agg(w), "obs_mean_mm": g.obs_mean.agg(w), "mae_mm": g.mae.agg(w),
    })
    summ["bias_ratio"] = summ.fc_mean_mm / summ.obs_mean_mm
    for th in THRESH:
        t = int(th)
        s = g[[f"hits{t}", f"miss{t}", f"fa{t}"]].sum()
        summ[f"csi{t}"] = s[f"hits{t}"] / (s[f"hits{t}"] + s[f"miss{t}"] + s[f"fa{t}"])
        summ[f"freq_bias{t}"] = (s[f"hits{t}"] + s[f"fa{t}"]) / (s[f"hits{t}"] + s[f"miss{t}"])
    summ = summ.reset_index()
    summ.to_csv(args.out / "rain_summary.csv", index=False, float_format="%.3f")
    pd.set_option("display.width", 200)
    log.info("rain summary:\n%s", summ.round(2).to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
