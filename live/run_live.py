"""Stage 4: live heat index analysis and day 1-3 forecast maps for Metro Manila.

1. Take the latest archived forecast run from the stage 0 archive and
   interpolate it to the 1 km grid. Default: IFS ENS mean of 51 members, the
   best background in iteration 3; AIFS Single is the fallback.
2. Correct it with the background model trained on all past hot seasons
   (time correction, plus the land-cover place term for IFS ENS, held inside
   the range seen at the stations so it never extrapolates), giving 1 km T,
   Td and heat index.
3. Fetch the latest METAR reports from NAIA (RPLL) and Sangley Point (RPLS)
   from aviationweather.gov, add the citizen (CWOP) reports saved hourly by
   obs/archive_obs.py, and run optimal interpolation at the latest synoptic
   hour: the analysis map. Citizen reports are corrected by their offset from
   the official stations (fitted in analysis/evaluate_extra.py, saved in
   analysis/results/citizen_offsets.json) and get a larger observation error.
4. Carry the analysis increment into the forecast with a weight that decays
   with lead time (simple cycling).
Writes a NetCDF file and a PNG of the analysis and the day 1-3 14:00 PHT maps.

Usage:
    python live/run_live.py --data data --out data/live
"""

from __future__ import annotations

import argparse
import datetime as dt
import logging
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import requests
import xarray as xr

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scorecard"))
from heatda.heat import PAGASA_LEVELS, heat_index_from_td  # noqa: E402
from heatda.model import BackgroundModel, add_time_features, oi_weights  # noqa: E402
from heatda.static import MAP_BOX, at_points  # noqa: E402

log = logging.getLogger("run_live")
METAR_URL = "https://aviationweather.gov/api/data/metar"
LIVE_STATIONS = {"RPLL": (14.5086, 121.0196), "RPLS": (14.4947, 120.9114)}
OI = dict(length_km=20.0, ratio=0.25)  # L 20-40 km, r 0.25 best in held-out tests (Dec 2026)
CYCLE_TAU_H = 12.0  # fallback decay exp(-gap / tau) if no fitted weights
# Since Dec 2026 the increment is carried forward with weights fitted on past
# seasons (best cycling rule in the stage 5 test: day-2 MAE 1.43 vs 1.48).
CYCLE_GAPS = list(range(0, 73, 6))
# Danger alert line tuned for CSI on held-out seasons (iteration 3, Dec 2026):
# IFS ENS mean + land cover + OI alerts best at ~40.75 C, below PAGASA's 42 C,
# because the analysis still runs slightly cool on the hottest afternoons.
ALERT_C = {"ifs-ens": 40.75}
# Citizen error ratio and bias correction: best in the held-out test (job 231,
# Dec 2026) was half the neighbour offset with ratio 0.5 for IFS ENS + land
# cover (MAE 1.21 vs 1.40 without citizens); for AIFS raw reports were best.
CITIZEN_RATIO = 0.5
CITIZEN_MODE = {"ifs-ens": "nb50", "aifs-single": "raw"}
CITIZEN_OFFSETS = ROOT / "analysis" / "results" / "citizen_offsets.json"
MODEL_NAME = {"aifs-single": "aifs-single", "ifs-ens": "ifs-ens-mean",
              "ifs-0p25": "ifs-ens-control", "ifs-0p1": "ifs-ens-control"}


def latest_run(archive: Path, product: str) -> xr.Dataset:
    """Latest archived run; for an ensemble, the member mean (members kept in .attrs)."""
    files = sorted((archive / product).rglob("*.nc"))
    if not files:
        raise FileNotFoundError(f"no archived runs under {archive / product}")
    stamp = max(f.name.split("_")[1][:10] for f in files)
    parts = [xr.open_dataset(f) for f in files if f.name.split("_")[1][:10] == stamp]
    parts = [p[[v for v in ("t2m", "d2m") if v in p]] for p in parts]
    if any("number" in p.dims for p in parts):
        # control (number 0, scalar) and perturbed members are separate files
        fixed = [p.expand_dims("number") if "number" not in p.dims and "number" in p.coords else p for p in parts]
        members = xr.merge([xr.concat([p[v] for p in fixed if v in p], "number") for v in ("t2m", "d2m")],
                           compat="override")
        n = members.sizes["number"]
        if n < 40:
            raise ValueError(f"{product} {stamp}: only {n} members archived")
        ds = members.mean("number")
        ds.attrs["members"] = n
        log.info("using %s run %s, mean of %d members", product, stamp, n)
    else:
        ds = xr.merge(parts, compat="override")
        log.info("using %s run %s", product, stamp)
    ds.attrs["run"] = stamp
    return ds


def model_for(product: str, data: Path, place: str = "none") -> BackgroundModel:
    name = MODEL_NAME[product]
    cache = data / "models" / f"{name}_place-{place}_v3.joblib"
    if cache.exists():
        return joblib.load(cache)
    from evaluate import load  # analysis/evaluate.py
    df, _ = load(data)
    m = BackgroundModel(use_place=False if place == "none" else place).fit(df[df.model == name])
    cache.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(m, cache)
    log.info("trained and cached %s", cache)
    return m


def cycle_factors(product: str, data: Path) -> dict:
    """Share of the analysis increment kept `gap` hours later, per variable.

    Fitted on past seasons at the stations: for analysis leads a = 0..24 h and
    later leads t, regress the background error at t on the innovation at a,
    per gap t - a; then divide by the gap-0 weight so the factor is 1 at the
    analysis time. Clipped to [0, 1]. Cached as JSON.
    """
    import json
    name = MODEL_NAME[product]
    cache = data / "models" / f"{name}_cycle_v1.json"
    if cache.exists():
        return {k: {int(g): w for g, w in v.items()} for k, v in json.loads(cache.read_text()).items()}
    from evaluate import load  # analysis/evaluate.py
    df, _ = load(data)
    d = df[df.model == name]
    p = BackgroundModel(use_place=False).fit(d).predict(d)
    for v in ("t2m", "td2m"):
        p[f"{v}_err"] = p[f"{v}_obs"] - p[f"{v}_bg"]
    out = {}
    for v in ("t2m", "td2m"):
        pairs = []
        for a in (0, 6, 12, 18, 24):
            d0 = p[p.lead_h == a][["init_time", "station_id", f"{v}_err"]].rename(columns={f"{v}_err": "d0"})
            q = p[p.lead_h >= a].merge(d0, on=["init_time", "station_id"])
            pairs.append(q.assign(gap=q.lead_h - a)[["gap", f"{v}_err", "d0"]])
        q = pd.concat(pairs).dropna()
        w = q.groupby("gap").apply(lambda x: (x[f"{v}_err"] * x.d0).sum() / max((x.d0 ** 2).sum(), 1e-9))
        w0 = max(float(w.get(0, 1.0)), 1e-6)
        out[v] = {int(g): float(np.clip(w.get(g, 0.0) / w0, 0, 1)) for g in CYCLE_GAPS}
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(out, indent=1))
    log.info("fitted cycling factors %s", {k: [round(x, 2) for x in v.values()] for k, v in out.items()})
    return out


def fetch_metars() -> pd.DataFrame:
    r = requests.get(METAR_URL, params={"ids": ",".join(LIVE_STATIONS), "format": "json", "hours": 12},
                     timeout=60, headers={"User-Agent": "heat-poc/0.1"})
    r.raise_for_status()
    rows = []
    for m in r.json():
        if m.get("temp") is None or m.get("dewp") is None:
            continue
        t = pd.to_datetime(m["obsTime"], unit="s", utc=True)
        rows.append(dict(station=m["icaoId"], time=t, t2m=float(m["temp"]), td2m=float(m["dewp"])))
    return pd.DataFrame(rows)


def madis_id(cwop_id: str) -> str:
    """CWOP:FW0027 -> MADIS:APRSWXNET:F0027 (MADIS drops the W of the call sign)."""
    call = cwop_id.split(":", 1)[-1]
    if len(call) > 2 and call[1] == "W":
        call = call[0] + call[2:]
    return f"MADIS:APRSWXNET:{call}"


def load_citizens(folder: Path | None, since: pd.Timestamp) -> pd.DataFrame:
    """Recent citizen reports (obs/archive_obs.py output) with the MADIS id."""
    if folder is None or not folder.exists():
        return pd.DataFrame()
    files = sorted(folder.glob("cwop_*.parquet"))[-2:]
    if not files:
        return pd.DataFrame()
    df = pd.concat([pd.read_parquet(f) for f in files], ignore_index=True)
    df["time"] = pd.to_datetime(df["time"], utc=True)
    df = df[(df.time >= since) & df.t2m.between(15, 45)].copy()
    df.loc[~df.td2m.between(5, 35) | (df.td2m > df.t2m + 0.5), "td2m"] = np.nan
    df["station"] = df.station_id.map(madis_id)
    return df


def citizen_offsets(path: Path, product: str) -> dict:
    import json
    if not path.exists():
        return {}
    return json.loads(path.read_text()).get(MODEL_NAME[product], {})


def correct_citizens(near: pd.DataFrame, offsets: dict, mode: str) -> pd.DataFrame:
    """Apply the neighbour offset (mode nb: all of it, nb50: half, raw: none).
    In nb/nb50 a station or variable without a fitted offset is not used."""
    near = near.copy()
    share = {"raw": 0.0, "nb": 1.0, "nb50": 0.5}[mode]
    for v in ("t2m", "td2m"):
        off = np.array([offsets.get(f"{s}|{v}|{int(h)}", np.nan) for s, h in zip(near.station, near.hour)])
        if share == 0:
            continue
        near[v] = near[v].to_numpy() - share * off
    return near


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", type=Path, default=Path("data"))
    ap.add_argument("--product", default="ifs-ens", choices=list(MODEL_NAME))
    ap.add_argument("--out", type=Path, default=Path("data/live"))
    ap.add_argument("--citizens", type=Path, default=None,
                    help="folder of obs/archive_obs.py output (cwop_*.parquet); default <data>/obs_live")
    ap.add_argument("--citizen-mode", default=None, choices=["raw", "nb", "nb50", "off"],
                    help="citizen bias correction against the official stations (default: best per product)")
    ap.add_argument("--place", default="none", choices=["none", "lst", "lst_prior", "covariates"],
                    help="place correction for the background (see analysis/results)")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    sys.path.insert(0, str(ROOT / "analysis"))
    if args.citizen_mode is None:
        args.citizen_mode = CITIZEN_MODE.get(args.product, "nb50")
    args.out.mkdir(parents=True, exist_ok=True)

    fc = latest_run(args.data / "ecmwf" / "ph", args.product)
    static = xr.open_dataset(args.data / "static" / "covariates.nc")
    grid = static.sel(latitude=slice(MAP_BOX["lat_max"], MAP_BOX["lat_min"]),
                      longitude=slice(MAP_BOX["lon_min"], MAP_BOX["lon_max"]))
    lat2d, lon2d = np.meshgrid(grid.latitude.values, grid.longitude.values, indexing="ij")
    init = pd.Timestamp(fc.time.values).tz_localize("UTC")

    # Observation points: official METAR stations, then citizen stations.
    cit = pd.DataFrame()
    if args.citizen_mode != "off":
        cit = load_citizens(args.citizens or args.data / "obs_live", init - pd.Timedelta(hours=1))
    cit_pos = (cit.groupby("station")[["lat", "lon"]].median() if len(cit)
               else pd.DataFrame(columns=["lat", "lon"]))
    obs_pos = {**LIVE_STATIONS, **{s: (r.lat, r.lon) for s, r in cit_pos.iterrows()}}
    log.info("citizen stations with recent reports: %s (mode %s)", list(cit_pos.index), args.citizen_mode)
    pts_lat = np.concatenate([lat2d.ravel(), [v[0] for v in obs_pos.values()]])
    pts_lon = np.concatenate([lon2d.ravel(), [v[1] for v in obs_pos.values()]])
    n_grid = lat2d.size
    offsets = citizen_offsets(CITIZEN_OFFSETS, args.product)

    fcs = fc.sortby("latitude").interp(latitude=xr.DataArray(pts_lat, dims="p"),
                                       longitude=xr.DataArray(pts_lon, dims="p"))
    steps = pd.to_timedelta(fc.step.values)
    cov = pd.DataFrame(at_points(static, pts_lat, pts_lon))
    frames = []
    for i, step in enumerate(steps):
        f = cov.copy()
        f["t2m"] = fcs.t2m.isel(step=i).values - 273.15
        f["td2m"] = fcs.d2m.isel(step=i).values - 273.15
        f["valid_time"] = init + step
        f["lead_h"] = int(step / pd.Timedelta(hours=1))
        f["p"] = np.arange(len(pts_lat))
        frames.append(f)
    df = add_time_features(pd.concat(frames, ignore_index=True))
    model = model_for(args.product, args.data, args.place)
    pred = model.predict(df, clip=True)

    # Analysis at the latest valid time with live reports within 30 minutes.
    metars = fetch_metars()
    log.info("METARs:\n%s", metars.to_string(index=False) if len(metars) else "none")
    an_time, inc_t, inc_td = None, np.zeros(n_grid), np.zeros(n_grid)
    now = pd.Timestamp.now(tz="UTC")
    for vt in sorted(pred.valid_time.unique(), reverse=True):
        if vt > now + pd.Timedelta(minutes=30):
            continue
        frames = []
        for src, ratio in ((metars, OI["ratio"]), (cit, CITIZEN_RATIO)):
            if len(src) == 0:
                continue
            n = src[(src.time - vt).abs() <= pd.Timedelta(minutes=30)].copy()
            if len(n) == 0:
                continue
            # the report closest to the hour, per station
            n["gap"] = (n.time - vt).abs()
            n = n.sort_values("gap").drop_duplicates("station")
            n["ratio"], n["hour"] = ratio, vt.hour
            if src is cit:
                n = correct_citizens(n, offsets, args.citizen_mode)
            frames.append(n[["station", "t2m", "td2m", "ratio"]])
        if not frames:
            continue
        near = pd.concat(frames, ignore_index=True)
        bg = pred[(pred.valid_time == vt)].set_index("p")
        inc = {}
        for v in ("t2m", "td2m"):
            ok = near[near[v].notna()]
            if ok.empty:
                inc[v] = np.zeros(n_grid)
                continue
            idx = [n_grid + list(obs_pos).index(s) for s in ok.station]
            d = ok[v].to_numpy() - bg.loc[idx, f"{v}_bg"].to_numpy()
            w = oi_weights(lat2d.ravel(), lon2d.ravel(), [obs_pos[s][0] for s in ok.station],
                           [obs_pos[s][1] for s in ok.station], OI["length_km"], ok.ratio.to_numpy())
            inc[v] = w @ d
            log.info("analysis at %s, %s innovations: %s", vt, v,
                     dict(zip(ok.station, np.round(d, 2))))
        an_time, inc_t, inc_td = vt, inc["t2m"], inc["td2m"]
        break

    try:
        factors = cycle_factors(args.product, args.data)
    except Exception as exc:  # keep the map going with the old rule
        log.warning("no fitted cycling factors (%s); using exp decay", exc)
        factors = None
    times = sorted(pred.valid_time.unique())
    shape = (len(times),) + lat2d.shape
    out = {k: np.full(shape, np.nan, "float32") for k in ["hi_background", "hi_forecast", "t2m", "td2m"]}
    for i, vt in enumerate(times):
        g = pred[(pred.valid_time == vt) & (pred.p < n_grid)].sort_values("p")
        w_t = w_td = 0.0
        if an_time is not None and vt >= an_time:
            gap = (vt - an_time) / pd.Timedelta(hours=1)
            if factors is None:
                w_t = w_td = float(np.exp(-gap / CYCLE_TAU_H))
            else:
                g6 = int(round(gap / 6) * 6)
                w_t, w_td = factors["t2m"].get(g6, 0.0), factors["td2m"].get(g6, 0.0)
        t = g.t2m_bg.to_numpy() + w_t * inc_t
        td = np.minimum(g.td2m_bg.to_numpy() + w_td * inc_td, t)
        out["hi_background"][i] = g.hi_bg.to_numpy().reshape(lat2d.shape)
        out["hi_forecast"][i] = heat_index_from_td(t, td).reshape(lat2d.shape)
        out["t2m"][i], out["td2m"][i] = t.reshape(lat2d.shape), td.reshape(lat2d.shape)
    ds = xr.Dataset({k: (("valid_time", "latitude", "longitude"), v) for k, v in out.items()},
                    coords={"valid_time": pd.DatetimeIndex(times).tz_convert(None),
                            "latitude": grid.latitude.values, "longitude": grid.longitude.values},
                    attrs={"run": fc.attrs["run"], "product": args.product, "place": args.place,
                           "alert_c": ALERT_C.get(args.product, 42.0),
                           "analysis_time": str(an_time) if an_time is not None else "none",
                           "citizen_mode": args.citizen_mode,
                           "note": "Experimental. Not an official warning. PAGASA issues heat advisories."})
    ds["land"] = (("latitude", "longitude"), (grid.water_frac.values < 0.5))
    ds.attrs["citizen_stations"] = ",".join(cit_pos.index)
    if len(cit_pos):
        ds.attrs["citizen_lat"] = cit_pos.lat.to_numpy(float)
        ds.attrs["citizen_lon"] = cit_pos.lon.to_numpy(float)
    made = pd.Timestamp.now(tz="UTC").strftime("%Y%m%dT%H%MZ")
    stem = f"heat_{args.product}_{fc.attrs['run']}_made{made}"
    ds.to_netcdf(args.out / f"{stem}.nc")
    plot(ds, args.out / f"{stem}.png")
    log.info("wrote %s.nc and .png", args.out / stem)
    return 0


def plot(ds: xr.Dataset, path: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    levels = [lv for lv, _ in PAGASA_LEVELS]
    afternoons = [t for t in pd.DatetimeIndex(ds.valid_time.values) if t.hour == 6][:3]
    panels = [("Analysis / first step", ds.valid_time.values[0])] if ds.attrs["analysis_time"] == "none" else \
        [("Analysis " + ds.attrs["analysis_time"][:16] + " UTC", pd.Timestamp(ds.attrs["analysis_time"]).tz_convert(None))]
    panels += [(f"{t:%a %d %b} 14:00 PHT", t) for t in afternoons]
    fig, axes = plt.subplots(1, len(panels), figsize=(4 * len(panels), 5), constrained_layout=True)
    for ax, (title, t) in zip(np.atleast_1d(axes), panels):
        field = ds.hi_forecast.sel(valid_time=t).where(ds.land)
        im = ax.pcolormesh(ds.longitude, ds.latitude, field, cmap="YlOrRd", vmin=27, vmax=52)
        cs = ax.contour(ds.longitude, ds.latitude, field, levels=levels, colors="k", linewidths=0.8)
        ax.clabel(cs, fmt="%d", fontsize=7)
        if ds.attrs["alert_c"] < 42.0 and np.nanmax(field) >= ds.attrs["alert_c"]:
            ax.contour(ds.longitude, ds.latitude, field, levels=[ds.attrs["alert_c"]],
                       colors="purple", linewidths=1.2, linestyles="--")
        for name, (la, lo) in LIVE_STATIONS.items():
            ax.plot(lo, la, "k^", ms=5)
        ax.plot(np.atleast_1d(ds.attrs.get("citizen_lon", [])), np.atleast_1d(ds.attrs.get("citizen_lat", [])),
                "ko", ms=3, mfc="none")
        ax.set_title(title, fontsize=10)
        ax.set_aspect(1 / np.cos(np.deg2rad(14.6)))
    label = "Heat index (C); lines at PAGASA levels 27/33/42/52"
    if ds.attrs["alert_c"] < 42.0:
        label += f"; purple dashed = likely Danger (tuned {ds.attrs['alert_c']:g} C)"
    fig.colorbar(im, ax=axes, label=label, shrink=0.8)
    fig.suptitle(f"Experimental Metro Manila heat index, {ds.attrs['product']} run {ds.attrs['run']} (not an official warning)",
                 fontsize=10)
    fig.savefig(path, dpi=120)
    plt.close(fig)


if __name__ == "__main__":
    sys.exit(main())
