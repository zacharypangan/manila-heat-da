"""Track every scored storm in every model's forecasts and verify against
the best track.

Reads  <data>/besttrack.parquet, <data>/storms.csv, <data>/fields/<model>/*.nc
Writes <data>/tracks.parquet (all model tracks) and, in --out,
       errors.csv (one row per storm, start time, model, lead),
       summary.csv, skill_vs_ifs.csv, per_storm.csv, figures, README.md.

Usage:
    python typhoon/score.py --data data/typhoon --out typhoon/results
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import xarray as xr

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from typhoon.besttrack import KT, is_active  # noqa: E402
from typhoon.tracker import haversine, track  # noqa: E402

MODELS = ["ifs", "aifs", "graphcast", "pangu", "fourcastnet", "aurora"]
LABEL = {
    "ifs": "ECMWF IFS (physics)",
    "aifs": "ECMWF AIFS",
    "graphcast": "GraphCast",
    "pangu": "Pangu-Weather",
    "fourcastnet": "FourCastNet v2",
    "aurora": "Aurora",
}
# ECMWF's own tracks (typhoon/ecmwf_tracks.py): ensemble means, and the
# deterministic tracks from ECMWF's tracker as a check on ours.
EXTRA = ["ifs_ens_mean", "aifs_ens_mean", "ifs_ecmwf", "aifs_ecmwf"]
LABEL.update({
    "ifs_ens_mean": "IFS ENS mean (51)",
    "aifs_ens_mean": "AIFS ENS mean",
    "ifs_ecmwf": "IFS, ECMWF tracker",
    "aifs_ecmwf": "AIFS, ECMWF tracker",
})
ENS = ["ifs", "aifs", "ifs_ens_mean", "aifs_ens_mean"]
LEADS = [24, 48, 72, 96, 120]
log = logging.getLogger("score")


def run_tracker(bt: pd.DataFrame, fields: Path) -> pd.DataFrame:
    out = []
    bt6 = bt.set_index("time")
    for model in MODELS:
        files = sorted((fields / model).glob("*.nc"))
        log.info("%s: %d forecasts", model, len(files))
        for f in files:
            t0 = pd.Timestamp(f.stem[:8] + "T" + f.stem[8:10])
            active = bt[(bt.time == t0) & is_active(bt)]
            if active.empty:
                continue
            ds = xr.open_dataset(f).load()
            for _, s in active.iterrows():
                prev = bt[(bt.sid == s.sid) & (bt.time == t0 - pd.Timedelta(hours=6))]
                motion = (0.0, 0.0) if prev.empty else (s.lat - prev.lat.iloc[0], s.lon - prev.lon.iloc[0])
                tr = track(ds, s.lat, s.lon, motion)
                if tr.empty:
                    continue
                tr.insert(0, "model", model)
                tr.insert(0, "init", t0)
                tr.insert(0, "sid", s.sid)
                out.append(tr)
    return pd.concat(out, ignore_index=True)


def obs_at(bt: pd.DataFrame, sid: str, t: pd.Timestamp) -> dict | None:
    g = bt[bt.sid == sid]
    exact = g[g.time == t]
    if exact.empty:
        return None
    r = exact.iloc[0]
    if not is_active(exact).iloc[0]:
        return None
    nxt = g[g.time == t + pd.Timedelta(hours=6)]
    prv = g[g.time == t - pd.Timedelta(hours=6)]
    a, b = (prv.iloc[0] if len(prv) else r), (nxt.iloc[0] if len(nxt) else r)
    return dict(lat=r.lat, lon=r.lon, vmax=r.vmax_ms, pmin=r.pmin_hpa, dlat=b.lat - a.lat, dlon=b.lon - a.lon, in_par=r.in_par)


def verify(bt: pd.DataFrame, tracks: pd.DataFrame) -> pd.DataFrame:
    """One row per (storm, start, model, lead) where the observed storm is
    active; forecast columns are NaN where the model lost the storm."""
    rows = []
    starts = tracks[["sid", "init"]].drop_duplicates()
    tk = tracks.set_index(["sid", "init", "model", "lead"])
    have = set(tracks[["sid", "init", "model"]].drop_duplicates().itertuples(index=False, name=None))
    for sid, t0 in starts.itertuples(index=False):
        for lead in range(6, 241, 6):
            o = obs_at(bt, sid, t0 + pd.Timedelta(hours=lead))
            if o is None:
                continue
            for model in MODELS + EXTRA:
                if (sid, t0, model) not in have:
                    continue
                row = dict(sid=sid, init=t0, model=model, lead=lead, obs_lat=o["lat"], obs_lon=o["lon"],
                           obs_vmax=o["vmax"], obs_pmin=o["pmin"], obs_in_par=o["in_par"])
                key = (sid, t0, model, lead)
                if key in tk.index:
                    f = tk.loc[key]
                    dpe = float(haversine(o["lat"], o["lon"], f.lat, f.lon))
                    # Along/cross-track split, using the best-track motion direction.
                    coslat = np.cos(np.radians(o["lat"]))
                    mv = np.array([o["dlon"] * coslat, o["dlat"]])
                    err = np.array([(f.lon - o["lon"]) * coslat, f.lat - o["lat"]]) * 111.2
                    if np.hypot(*mv) > 0:
                        u = mv / np.hypot(*mv)
                        along, cross = float(err @ u), float(u[0] * err[1] - u[1] * err[0])
                    else:
                        along = cross = np.nan
                    row.update(fc_lat=f.lat, fc_lon=f.lon, fc_pmin=f.pmin, fc_vmax=f.vmax, dpe_km=dpe,
                               along_km=along, cross_km=cross, dp_hpa=f.pmin - o["pmin"], dv_ms=f.vmax - o["vmax"])
                rows.append(row)
    return pd.DataFrame(rows)


def homogeneous(err: pd.DataFrame, models: list[str]) -> pd.DataFrame:
    ok = err.dropna(subset=["dpe_km"]).groupby(["sid", "init", "lead"]).model.apply(set)
    keys = ok[ok.apply(lambda s: set(models) <= s)].index
    e = err.set_index(["sid", "init", "lead"])
    return e.loc[e.index.isin(keys)].reset_index()


def boot_diff(a: pd.DataFrame, col: str, model: str, ref: str = "ifs", n: int = 2000, seed: int = 0):
    """Mean(model) - mean(ref) and a 95% interval, resampling whole forecast
    start times (errors within one forecast, and across storms on one day, are correlated)."""
    p = a.pivot_table(index=["sid", "init"], columns="model", values=col)
    if model not in p or ref not in p:
        return np.nan, np.nan, np.nan
    d = (p[model] - p[ref]).dropna()
    if d.empty:
        return np.nan, np.nan, np.nan
    by_init = d.groupby(level="init")
    sums, counts = by_init.sum().values, by_init.count().values
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(sums), (n, len(sums)))
    bs = sums[idx].sum(1) / counts[idx].sum(1)
    return float(d.mean()), float(np.percentile(bs, 2.5)), float(np.percentile(bs, 97.5))


def table(err: pd.DataFrame, models: list[str], leads: list[int]) -> tuple[pd.DataFrame, pd.DataFrame]:
    hom = homogeneous(err, models)
    rows = []
    for lead in leads:
        h = hom[hom.lead == lead]
        a = err[err.lead == lead]
        for m in models:
            hm, am = h[h.model == m], a[a.model == m]
            rows.append(dict(
                lead=lead, model=m, n_hom=len(hm),
                track_km=hm.dpe_km.mean(), along_km=hm.along_km.mean(), cross_km=hm.cross_km.mean(),
                pmin_bias=hm.dp_hpa.mean(), pmin_mae=hm.dp_hpa.abs().mean(),
                vmax_bias=hm.dv_ms.mean(), vmax_mae=hm.dv_ms.abs().mean(),
                kept_pct=100 * am.dpe_km.notna().mean() if len(am) else np.nan, n_all=len(am),
            ))
    return pd.DataFrame(rows), hom


def summarise(err: pd.DataFrame, out: Path) -> dict:
    res = {}
    summ, hom = table(err, MODELS, LEADS + [168, 240])
    summ.to_csv(out / "summary.csv", index=False, float_format="%.2f")
    if err.model.isin(EXTRA).any():
        ens, ens_hom = table(err, ENS, LEADS + [168])
        ens.to_csv(out / "summary_ensembles.csv", index=False, float_format="%.2f")
        res["ens"] = ens
        for m in ("ifs_ens_mean", "aifs_ens_mean", "aifs"):
            if m in ens_hom.model.values:
                for lead in LEADS:
                    h = ens_hom[ens_hom.lead == lead]
                    d, lo, hi = boot_diff(h.assign(v=h.dpe_km), "v", m)
                    res.setdefault("ens_skill", []).append(dict(lead=lead, model=m, metric="track error",
                                                                diff_vs_ifs=d, ci_lo=lo, ci_hi=hi))
        pd.DataFrame(res.get("ens_skill", [])).to_csv(out / "skill_ensembles_vs_ifs.csv", index=False, float_format="%.2f")
        # Tracker check: our track vs ECMWF's own tracker on the same run.
        chk = []
        for ours, theirs in (("ifs", "ifs_ecmwf"), ("aifs", "aifs_ecmwf")):
            p = err[err.model.isin([ours, theirs])].pivot_table(index=["sid", "init", "lead"], columns="model",
                                                                    values=["fc_lat", "fc_lon", "fc_pmin"])
            p = p.dropna()
            if len(p):
                sep = haversine(p["fc_lat"][ours], p["fc_lon"][ours], p["fc_lat"][theirs], p["fc_lon"][theirs])
                chk.append(dict(model=ours, n=len(p), median_sep_km=float(np.median(sep)),
                                p90_sep_km=float(np.percentile(sep, 90)),
                                pmin_diff_hpa=float((p["fc_pmin"][ours] - p["fc_pmin"][theirs]).mean())))
        res["tracker_check"] = pd.DataFrame(chk)
        res["tracker_check"].to_csv(out / "tracker_check.csv", index=False, float_format="%.2f")
    sk = []
    for m in MODELS[1:]:
        pair = homogeneous(err, ["ifs", m])  # each model vs IFS on every case both have
        for lead in LEADS:
            h = pair[pair.lead == lead]
            for col in ("dpe_km", "dp_hpa"):
                x = h.assign(v=h[col].abs()) if col == "dp_hpa" else h.assign(v=h[col])
                d, lo, hi = boot_diff(x, "v", m)
                ifs_mean = x[x.model == "ifs"].v.mean()
                sk.append(dict(lead=lead, model=m, metric="track error" if col == "dpe_km" else "|pressure error|",
                               n=int((x.model == m).sum()), ifs=ifs_mean, model_value=ifs_mean + d,
                               diff_vs_ifs=d, ci_lo=lo, ci_hi=hi))
    skill = pd.DataFrame(sk)
    skill.to_csv(out / "skill_vs_ifs.csv", index=False, float_format="%.2f")
    res["summary"], res["skill"], res["hom"] = summ, skill, hom
    return res


def figures(summ: pd.DataFrame, out: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    s = summ[summ.lead <= 120]
    fig, axes = plt.subplots(1, 3, figsize=(13, 4))
    for m in MODELS:
        g = s[s.model == m]
        style = dict(lw=2.5, color="k") if m == "ifs" else dict(lw=1.5)
        axes[0].plot(g.lead, g.track_km, marker="o", label=LABEL[m], **style)
        axes[1].plot(g.lead, g.pmin_bias, marker="o", **style)
        axes[2].plot(g.lead, g.vmax_bias, marker="o", **style)
    axes[0].set(title="Track error (km)", xlabel="lead (h)")
    axes[1].set(title="Centre pressure bias (hPa, + = too weak)", xlabel="lead (h)")
    axes[2].set(title="Max wind bias (m/s, - = too weak)", xlabel="lead (h)")
    for ax in axes:
        ax.set_xticks(LEADS)
        ax.grid(alpha=0.3)
    axes[1].axhline(0, color="grey", lw=0.8)
    axes[2].axhline(0, color="grey", lw=0.8)
    axes[0].legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(out / "track_intensity.png", dpi=120)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", type=Path, default=Path("data/typhoon"))
    ap.add_argument("--out", type=Path, default=Path("typhoon/results"))
    ap.add_argument("--retrack", action="store_true", help="re-run the tracker even if tracks.parquet exists")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    args.out.mkdir(parents=True, exist_ok=True)
    bt = pd.read_parquet(args.data / "besttrack.parquet")
    tp = args.data / "tracks.parquet"
    if args.retrack or not tp.exists():
        tracks = run_tracker(bt, args.data / "fields")
        tracks.to_parquet(tp, index=False)
    tracks = pd.read_parquet(tp)
    ep = args.data / "ecmwf_tracks.parquet"
    if ep.exists():
        tracks = pd.concat([tracks, pd.read_parquet(ep).drop(columns="members")], ignore_index=True)
    err = verify(bt, tracks)
    err.to_csv(args.out / "errors.csv.gz", index=False, float_format="%.2f")
    res = summarise(err, args.out)
    figures(res["summary"], args.out)
    storms = pd.read_csv(args.data / "storms.csv")
    hom = res["hom"]
    per = (hom[hom.lead == 72].groupby(["sid", "model"]).dpe_km.mean().unstack().round(0)
           .join(storms.set_index("sid")[["name", "peak_vmax_ms", "min_pmin_hpa"]]))
    per.to_csv(args.out / "per_storm_72h_track_km.csv")
    pd.set_option("display.width", 200)
    log.info("summary:\n%s", res["summary"].round(1).to_string(index=False))
    log.info("vs IFS:\n%s", res["skill"].round(1).to_string(index=False))
    log.info("per storm, 72 h track error:\n%s", per.to_string())
    for k in ("ens", "tracker_check"):
        if k in res:
            log.info("%s:\n%s", k, res[k].round(1).to_string(index=False))
    if "ens_skill" in res:
        log.info("ensembles vs IFS:\n%s", pd.DataFrame(res["ens_skill"]).round(1).to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
