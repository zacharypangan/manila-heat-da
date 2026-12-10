"""Stages 2-3 evaluation: 1 km background and optimal-interpolation analysis.

The key test treats each station in turn as a place with no station:
  for each model, held-out season s and held-out station h,
    - fit the background on other seasons and other stations
    - predict the background at h ("time" = stage 2 step 1, "full" = with the
      1 km place covariates)
    - run OI from the other stations' innovations to get the analysis at h
This is how the map will behave between stations.

A second test checks cycling at known stations: the innovation at the run's
start (lead 0) is carried into the forecast with a weight per lead learned on
the training seasons.

Usage:
    python analysis/evaluate.py --data data --out analysis/results
"""

from __future__ import annotations

import argparse
import itertools
import logging
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import xarray as xr

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scorecard"))
from heatda.heat import DANGER_C, heat_index_from_td  # noqa: E402
from heatda.model import BackgroundModel, add_time_features, oi_weights  # noqa: E402
from heatda.static import at_points  # noqa: E402
from score import load_forecasts, load_obs, to_md  # noqa: E402

log = logging.getLogger("evaluate")
L_GRID = [5.0, 10.0, 20.0, 40.0]
RATIO_GRID = [0.25, 0.5, 1.0, 2.0]
DEFAULT = (20.0, 0.25)  # best in iteration 2 (L 20-40, r 0.25)


def load(data: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    obs = load_obs(data / "stations" / "obs_hourly.parquet")
    fc = load_forecasts(data / "forecasts", min_lead=0)
    df = fc.merge(obs, on=["station_id", "valid_time"], how="inner").dropna(subset=["t2m", "td2m"])
    df = add_time_features(df)
    st = pd.read_csv(data / "stations" / "stations.csv")
    st = st[st.station_id.isin(df.station_id.unique())].reset_index(drop=True)
    static = xr.open_dataset(data / "static" / "covariates.nc")
    cov = pd.DataFrame(at_points(static, st.LAT, st.LON))
    cov["station_id"] = st.station_id
    log.info("station covariates:\n%s", cov.round(2).to_string(index=False))
    df = df.merge(cov, on="station_id")
    key = ["station_id", "valid_time", "lead_h"]
    df["common"] = (df.lead_h > 0) & (df.groupby(key)["model"].transform("nunique") == df.model.nunique())
    return df, st


def oi_at_station(pred: pd.DataFrame, st: pd.DataFrame, h: str, grid: bool = True) -> pd.DataFrame:
    """Analysis at held-out station h from the other stations, for every (L, ratio)."""
    idx = ["init_time", "lead_h", "valid_time"]
    cols = ["t2m_bg", "td2m_bg", "t2m_obs", "td2m_obs"]
    wide = pred.drop_duplicates(idx + ["station_id"]).set_index(idx + ["station_id"])[cols].unstack("station_id")
    present = set(wide["t2m_bg"].columns)
    others = [s for s in st.station_id if s != h and s in present]
    if h not in present or not others:
        return pd.DataFrame()
    pos = st.set_index("station_id")
    inn_t = (wide["t2m_obs"][others] - wide["t2m_bg"][others]).to_numpy()
    inn_td = (wide["td2m_obs"][others] - wide["td2m_bg"][others]).to_numpy()
    avail = ~(np.isnan(inn_t) | np.isnan(inn_td))
    out = pd.DataFrame(index=wide.index)
    for col in ["t2m_bg", "td2m_bg", "t2m_obs", "td2m_obs"]:
        out[col] = wide[col][h].to_numpy()
    settings = itertools.product(L_GRID, RATIO_GRID) if grid else [DEFAULT]
    for L, ratio in settings:
        t = out.t2m_bg.to_numpy().copy()
        td = out.td2m_bg.to_numpy().copy()
        for pattern in np.unique(avail, axis=0):
            rows = (avail == pattern).all(axis=1)
            use = np.array(others)[pattern]
            if len(use) == 0:
                continue
            w = oi_weights([pos.LAT[h]], [pos.LON[h]], pos.LAT[use], pos.LON[use], L, ratio)[0]
            t[rows] += inn_t[rows][:, pattern] @ w
            td[rows] += inn_td[rows][:, pattern] @ w
        td = np.minimum(td, t)
        out[f"hi_an_L{L:g}_r{ratio:g}"] = heat_index_from_td(t, td)
        if (L, ratio) == DEFAULT:
            out["t2m_an"], out["td2m_an"] = t, td
    out["hi_an"] = heat_index_from_td(out.t2m_an, out.td2m_an)
    return out.reset_index().assign(station_id=h)


THRESHOLDS = np.arange(36.0, 46.01, 0.25)


def csi(o, f):
    hits = (o & f).sum()
    return hits / max(hits + (o & ~f).sum() + (~o & f).sum(), 1)


def add_tuned_alerts(res: pd.DataFrame, cols: dict) -> pd.DataFrame:
    """Danger alert threshold per (model, estimate) chosen to maximise CSI on the
    other seasons' out-of-sample estimates, then applied to the held-out season."""
    res = res.copy()
    aft = res.valid_time.dt.hour == 6
    for col in cols.values():
        alert = pd.Series(False, index=res.index)
        thr_used = pd.Series(np.nan, index=res.index)
        for (model, s), g in res[aft].groupby(["model", "season"]):
            other = res[aft & (res.model == model) & (res.season != s)].dropna(subset=[col, "hi_obs"])
            if other.empty:
                continue
            o = other.hi_obs >= DANGER_C
            best = max(THRESHOLDS, key=lambda t: csi(o, other[col] >= t))
            idx = res.index[(res.model == model) & (res.season == s)]
            alert.loc[idx] = res.loc[idx, col] >= best
            thr_used.loc[idx] = best
        res[f"{col}_alert"] = alert
        res[f"{col}_thr"] = thr_used
    return res


def summarise(res: pd.DataFrame, cols: dict, keys: list[str]) -> pd.DataFrame:
    rows = []
    for k, g in res.groupby(keys):
        k = k if isinstance(k, tuple) else (k,)
        aft = g[g.valid_time.dt.hour == 6]
        for name, col in cols.items():
            e = (aft[col] - aft.hi_obs).dropna()
            a = aft.loc[e.index]
            o, f = a.hi_obs >= DANGER_C, a[col] >= DANGER_C
            row = dict(zip(keys, k), estimate=name, n=len(e), hi_bias=e.mean(), hi_mae=e.abs().mean(),
                       pod=(o & f).sum() / max(o.sum(), 1), far=(~o & f).sum() / max(f.sum(), 1), csi=csi(o, f))
            if f"{col}_alert" in a:
                ft = a[f"{col}_alert"].astype(bool)
                row.update(tuned_thr=a[f"{col}_thr"].mean(), pod_tuned=(o & ft).sum() / max(o.sum(), 1),
                           far_tuned=(~o & ft).sum() / max(ft.sum(), 1), csi_tuned=csi(o, ft))
            rows.append(row)
    return pd.DataFrame(rows).round(2)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", type=Path, default=Path("data"))
    ap.add_argument("--out", type=Path, default=Path("analysis/results"))
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    args.out.mkdir(parents=True, exist_ok=True)
    df, st = load(args.data)

    # ---- Test 1: unobserved place (held-out season x held-out station) ----
    modes = {"time": False, "lst": "lst", "lst_prior": "lst_prior", "cov": "covariates"}
    parts = []
    keep = ["init_time", "lead_h", "valid_time"]
    for model, d in df.groupby("model"):
        for s in sorted(d[d.common].season.unique()):
            test = d[d.season == s]
            for h in sorted(test.station_id.unique()):
                train = d[(d.season != s) & (d.station_id != h)]
                if train.empty:
                    continue
                base = None
                for name, mode in modes.items():
                    p = BackgroundModel(use_place=mode).fit(train).predict(test)
                    an = oi_at_station(p, st, h, grid=(name == "time"))
                    if an.empty:
                        break
                    cur = p[p.station_id == h][keep + ["hi_bg"]].rename(columns={"hi_bg": f"hi_bg_{name}"})
                    an_cols = {"hi_an": f"hi_an_{name}"}
                    if name == "time":
                        an_cols.update({c: c for c in an.columns if c.startswith("hi_an_L")})
                        first = p[p.station_id == h][keep + ["t2m", "td2m", "hi_obs", "common", "day"]]
                        cur = first.merge(cur, on=keep)
                    cur = cur.merge(an[keep + list(an_cols)].rename(columns=an_cols), on=keep)
                    base = cur if base is None else base.merge(cur, on=keep)
                if base is None:
                    continue
                base["hi_raw"] = heat_index_from_td(base.t2m, base.td2m)
                parts.append(base.assign(model=model, season=s, station_id=h))
            log.info("%s season %d done", model, s)
    res = pd.concat(parts, ignore_index=True)
    res = res[res.common]
    cols = {"raw forecast": "hi_raw",
            "background: time": "hi_bg_time", "analysis: time + OI": "hi_an_time",
            "background: time + LST fitted": "hi_bg_lst", "analysis: time + LST fitted + OI": "hi_an_lst",
            "background: time + LST prior": "hi_bg_lst_prior", "analysis: time + LST prior + OI": "hi_an_lst_prior",
            "background: time + land cover": "hi_bg_cov", "analysis: time + land cover + OI": "hi_an_cov"}
    res = add_tuned_alerts(res, cols)
    s1 = summarise(res[res.day == 1], cols, ["model"])
    s_station = summarise(res, {k: v for k, v in cols.items() if "analysis" in k or k == "raw forecast"},
                          ["model", "station_id"])
    grid = summarise(res[res.day == 1], {c: c for c in res.columns if c.startswith("hi_an_L")}, ["model"])
    s1.to_csv(args.out / "unobserved_place.csv", index=False)
    s_station.to_csv(args.out / "unobserved_place_by_station.csv", index=False)
    grid.to_csv(args.out / "oi_grid.csv", index=False)

    # ---- Test 2: cycling at known stations (held-out season) ----
    cyc = []
    for model, d in df.groupby("model"):
        for s in sorted(d[d.common].season.unique()):
            train, test = d[d.season != s], d[d.season == s]
            bgm = BackgroundModel(use_place=False).fit(train)
            p_tr, p_te = bgm.predict(train), bgm.predict(test)

            def with_d0(p):
                p = p.copy()
                for v in ["t2m", "td2m"]:
                    p[f"{v}_err"] = p[f"{v}_obs"] - p[f"{v}_bg"]
                d0 = p[p.lead_h == 0][["init_time", "station_id", "t2m_err", "td2m_err"]]
                d0 = d0.rename(columns={"t2m_err": "t2m_d0", "td2m_err": "td2m_d0"})
                return p[p.lead_h > 0].merge(d0, on=["init_time", "station_id"])

            q_tr, q_te = with_d0(p_tr), with_d0(p_te)
            if q_te.empty:
                continue
            for v in ["t2m", "td2m"]:
                g = q_tr.dropna(subset=[f"{v}_err", f"{v}_d0"]).groupby("lead_h")
                w = g.apply(lambda x: (x[f"{v}_err"] * x[f"{v}_d0"]).sum() / max((x[f"{v}_d0"] ** 2).sum(), 1e-9))
                q_te[f"{v}_cyc"] = q_te[f"{v}_bg"] + q_te.lead_h.map(w).fillna(0) * q_te[f"{v}_d0"]
            q_te["td2m_cyc"] = np.minimum(q_te.td2m_cyc, q_te.t2m_cyc)
            q_te["hi_cyc"] = heat_index_from_td(q_te.t2m_cyc, q_te.td2m_cyc)
            cyc.append(q_te.assign(model=model))
    cyc = pd.concat(cyc, ignore_index=True)
    cyc = cyc[cyc.common]
    s_cyc = summarise(cyc, {"background": "hi_bg", "background + cycling": "hi_cyc"}, ["model", "day"])
    s_cyc.to_csv(args.out / "cycling.csv", index=False)

    md = [
        "# Stages 2-3 evaluation",
        "",
        "Heat index at 14:00 PHT (06 UTC), 2024-2026 hot seasons, same cases as stage 1.",
        "",
        "## Unobserved place: each station held out in turn (day 1)",
        "",
        "pod/far/csi: Danger alerts at the fixed 42 C level; *_tuned: alert threshold chosen",
        "to maximise CSI on the other seasons (tuned_thr = mean threshold used).",
        "",
        f"OI uses L = {DEFAULT[0]:g} km and error ratio {DEFAULT[1]:g} (tuned in iteration 2). The held-out",
        "station's own reports are never used for it; OI spreads the other stations' innovations.",
        "",
        to_md(s1),
        "",
        "## Unobserved place, by station (all lead days)",
        "",
        to_md(s_station),
        "",
        "## OI settings on the time-corrected background (day 1, heat index MAE by L km and ratio r)",
        "",
        to_md(grid[["model", "estimate", "hi_mae", "hi_bias"]]),
        "",
        "## Cycling at known stations: carry the start-time innovation into the forecast",
        "",
        to_md(s_cyc),
        "",
    ]
    (args.out / "evaluation.md").write_text("\n".join(md))
    log.info("wrote %s", args.out / "evaluation.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
