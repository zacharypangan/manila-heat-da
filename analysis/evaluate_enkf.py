"""Stage 5 evaluation: ensemble (EnKF-style) assimilation against OI.

Same tests as analysis/evaluate.py, for the IFS ENS mean background (the only
model with 51 archived members):

Test 1, unobserved place. Each station is held out in turn; the analysis there
comes from the other stations' innovations, with
  - OI: fixed exp(-r / 20 km) pattern, error ratio 0.25 (current method)
  - EnKF: covariances from the 51 members, inflated by lambda, localised,
    univariate or multivariate (a T innovation also moves dew point)
  - hybrid: half ensemble, half OI
Settings (lambda, multivariate) are chosen per held-out season on the other
seasons only, so the comparison stays out of sample.

Test 2, cycling at known stations. The innovation at analysis lead a (0 h =
08:00 PHT, 6 h = 14:00 PHT on day 0) is carried into the forecast with
  - the live map's rule: OI weight x exp(-(t - a) / 12 h)
  - a per-lead weight fitted on past seasons (iteration 2)
  - the ensemble's own covariance between lead a and lead t (4D EnKF gain),
    pure and hybrid.

Usage:
    python analysis/evaluate_enkf.py --data data --out analysis/results
"""

from __future__ import annotations

import argparse
import itertools
import logging
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scorecard"))
sys.path.insert(0, str(ROOT / "analysis"))
from evaluate import add_tuned_alerts, load, summarise  # noqa: E402
from heatda.enkf import hybrid_gain, point_blocks, static_blocks  # noqa: E402
from heatda.heat import heat_index_from_td  # noqa: E402
from heatda.model import BackgroundModel, distance_km  # noqa: E402
from score import to_md  # noqa: E402

log = logging.getLogger("evaluate_enkf")
MODEL = "ifs-ens-mean"
OI_L, RATIO = 20.0, 0.25   # current OI (iteration 2)
LOC_L = 50.0               # ensemble localisation length (stations are 5-15 km apart)
TAU_H = 12.0               # live map's cycling decay
LAMS = [1.0, 4.0, 16.0, 32.0, 64.0]  # spread is ~1/3 of the error, so big inflation is expected
VARS = ["t2m", "td2m"]
CASE = ["init_time", "lead_h", "valid_time"]


SCALED_LAMS = [0.5, 1.0, 2.0]


def settings():
    yield "oi", dict(beta=0.0, lam=1.0, mv=False, scaled=False)
    for beta, lam, mv in itertools.product([1.0, 0.5], LAMS, [False, True]):
        fam = "enkf" if beta == 1.0 else "hybrid"
        yield f"{fam}_l{lam:g}_{'mv' if mv else 'uv'}", dict(beta=beta, lam=lam, mv=mv, scaled=False)
    # "scaled": the ensemble's day-to-day patterns (correlations between places
    # and between T and Td) with each member spread rescaled to the error size
    # measured at the stations, instead of one inflation factor for all.
    for beta, lam, mv in itertools.product([1.0, 0.5], SCALED_LAMS, [False, True]):
        fam = "scaled" if beta == 1.0 else "scaledhyb"
        yield f"{fam}_l{lam:g}_{'mv' if mv else 'uv'}", dict(beta=beta, lam=lam, mv=mv, scaled=True)


def rescale(cube: np.ndarray, sig2: list[float]) -> np.ndarray:
    """Anomalies with unit spread per case/point/variable, times the error sigma."""
    sd = np.nanstd(cube, axis=1, ddof=1, keepdims=True)
    out = cube / np.where(sd > 1e-6, sd, np.nan)
    return np.nan_to_num(out) * np.sqrt(np.array(sig2))[None, None, None, :]


def load_members(data: Path, stations: list[str]) -> pd.DataFrame:
    """Member anomalies (member minus mean) per case and station."""
    files = sorted((data / "forecasts").glob("ifs-ens-members_*.parquet"))
    m = pd.concat([pd.read_parquet(f) for f in files], ignore_index=True)
    m = m[m.station_id.isin(stations) & (m.lead_h % 6 == 0)]
    for c in ["init_time", "valid_time"]:
        m[c] = pd.to_datetime(m[c], utc=True)
    for v in VARS:
        m[f"{v}_a"] = m[v] - m.groupby(CASE + ["station_id"])[v].transform("mean")
    log.info("members: %d rows, %d members", len(m), m.ensemble_member.nunique())
    return m


def load_members_aifs(path: Path, st: pd.DataFrame) -> pd.DataFrame:
    """AIFS ENS box fields (analysis/fetch_aifs_ens.py) interpolated to the stations."""
    import xarray as xr
    box = pd.read_parquet(path)
    box["init_time"] = pd.to_datetime(box.init_time, utc=True)
    ds = box.set_index(["init_time", "lead_h", "ensemble_member", "latitude", "longitude"]).to_xarray()
    ds = ds.assign_coords(init_time=ds.init_time.to_index().tz_convert(None))
    pts = ds.interp(latitude=xr.DataArray(st.LAT.to_numpy(float), dims="station"),
                    longitude=xr.DataArray(st.LON.to_numpy(float), dims="station"))
    m = pts.to_dataframe().reset_index()
    m["station_id"] = st.station_id.to_numpy()[m.station.to_numpy()]
    m["init_time"] = pd.to_datetime(m.init_time).dt.tz_localize("UTC")
    m["valid_time"] = m.init_time + pd.to_timedelta(m.lead_h, unit="h")
    for v in VARS:
        m[f"{v}_a"] = m[v] - m.groupby(CASE + ["station_id"])[v].transform("mean")
    log.info("AIFS ENS members: %d rows, %d runs, %d members", len(m), m.init_time.nunique(),
             m.ensemble_member.nunique())
    return m


def anomaly_cube(mem: pd.DataFrame, index: pd.MultiIndex, stations: list[str]) -> np.ndarray:
    """(n_case, K, n_station, 2) anomalies aligned to index; NaN where missing."""
    k = mem.ensemble_member.nunique()
    cube = np.full((len(index), k, len(stations), 2), np.nan)
    w = mem.set_index(CASE + ["ensemble_member", "station_id"])[["t2m_a", "td2m_a"]].unstack("station_id")
    for j, v in enumerate(["t2m_a", "td2m_a"]):
        x = w[v].reindex(columns=stations)
        x = x.unstack("ensemble_member")  # rows: case, columns: (station, member)
        x = x.reindex(index)
        arr = x.to_numpy().reshape(len(index), len(stations), k)
        cube[..., j] = arr.transpose(0, 2, 1)
    return cube


def error_variances(pred: pd.DataFrame) -> list[float]:
    """sigma_b^2 per variable from training innovations: var = sigma_b^2 (1 + ratio)."""
    return [float(np.nanvar(pred[f"{v}_obs"] - pred[f"{v}_bg"])) / (1 + RATIO) for v in VARS]


def analyse_held_out(pred, cube, index, st, h, sig2):
    """Analysis at held-out station h for every setting."""
    wide = pred.drop_duplicates(CASE + ["station_id"]).set_index(CASE + ["station_id"])[
        ["t2m_bg", "td2m_bg", "t2m_obs", "td2m_obs"]].unstack("station_id").reindex(index)
    names = list(st.station_id)
    present = set(wide["t2m_bg"].dropna(how="all", axis=1).columns)
    others = [s for s in names if s != h and s in present]
    if h not in present or not others:
        return pd.DataFrame()
    pos = st.set_index("station_id")
    inn = np.stack([(wide[f"{v}_obs"][others] - wide[f"{v}_bg"][others]).to_numpy() for v in VARS], -1)
    avail = ~np.isnan(inn).any(-1)
    a_all = cube[:, :, [names.index(s) for s in others], :]
    a_h = cube[:, :, names.index(h), :]
    sc = rescale(cube, sig2)
    sa_all, sa_h = sc[:, :, [names.index(s) for s in others], :], sc[:, :, names.index(h), :]
    has_ens = ~np.isnan(a_all).any((1, 2, 3)) & ~np.isnan(a_h).any((1, 2))
    out = pd.DataFrame(index=index)
    for c in ["t2m_bg", "td2m_bg", "t2m_obs", "td2m_obs"]:
        out[c] = wide[c][h].to_numpy()
    out["has_ens"] = has_ens
    out["spread_t"] = np.sqrt(np.nanvar(a_h[..., 0], axis=1, ddof=1))
    r_diag = [s * RATIO for s in sig2]
    for name, s in settings():
        t, td = out.t2m_bg.to_numpy().copy(), out.td2m_bg.to_numpy().copy()
        for pattern in np.unique(avail, axis=0):
            use_idx = np.flatnonzero(pattern)
            if len(use_idx) == 0:
                continue
            rows = (avail == pattern).all(1) & (has_ens | (s["beta"] == 0))
            if not rows.any():
                continue
            use = [others[i] for i in use_idx]
            d_to = distance_km([pos.LAT[h]], [pos.LON[h]], pos.LAT[use], pos.LON[use])
            d_oo = distance_km(pos.LAT[use], pos.LON[use], pos.LAT[use], pos.LON[use])
            b_to, b_oo = static_blocks(d_to, d_oo, sig2, OI_L)
            loc_to, loc_oo = point_blocks(d_to, d_oo, 2, LOC_L, s["mv"])
            r_oo = np.diag(np.repeat(r_diag, len(use)))
            src_all, src_h = (sa_all, sa_h) if s["scaled"] else (a_all, a_h)
            ao = src_all[rows][:, :, use_idx, :].transpose(0, 1, 3, 2).reshape(rows.sum(), cube.shape[1], -1)
            at = src_h[rows]
            ao, at = np.nan_to_num(ao), np.nan_to_num(at)
            k = hybrid_gain(at, ao, b_to, b_oo, r_oo, loc_to, loc_oo, s["lam"], s["beta"])
            y = inn[rows][:, use_idx, :].transpose(0, 2, 1).reshape(rows.sum(), -1)
            incr = np.einsum("nto,no->nt", k, y)
            t[rows] += incr[:, 0]
            td[rows] += incr[:, 1]
        td = np.minimum(td, t)
        out[f"hi_{name}"] = heat_index_from_td(t, td)
    return out.reset_index().assign(station_id=h)


def setting_cols(res: pd.DataFrame, family: str) -> list[str]:
    return [c for c in res.columns if c.startswith(f"hi_{family}_l") and not c.endswith(("_alert", "_thr"))]


def pick_per_season(res: pd.DataFrame, family: str, day: int | None = 1) -> pd.Series:
    """For each season, the family's setting with the lowest 14:00 MAE (on `day`,
    or all days if None) on the other seasons."""
    cols = setting_cols(res, family)
    aft = res[res.valid_time.dt.hour == 6]
    if day is not None:
        aft = aft[aft.day == day]
    mae = pd.DataFrame({c: (aft[c] - aft.hi_obs).abs().groupby(aft.season).mean() for c in cols})
    pick = {}
    for s in mae.index:
        other = mae.drop(index=s) if len(mae) > 1 else mae  # one fold only: in-sample (flagged in the log)
        pick[s] = other.mean().idxmin()
    return pd.Series(pick)


def apply_pick(res: pd.DataFrame, pick: pd.Series, col: str) -> pd.DataFrame:
    res[col] = np.nan
    for s, c in pick.items():
        idx = res.season == s
        res.loc[idx, col] = res.loc[idx, c]
    return res


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", type=Path, default=Path("data"))
    ap.add_argument("--out", type=Path, default=Path("analysis/results"))
    ap.add_argument("--members", default="ifs", choices=["ifs", "aifs"],
                    help="ensemble for the covariances (the background is always the IFS ENS mean)")
    ap.add_argument("--aifs-file", type=Path, default=Path("analysis/inputs/aifs-ens-box_2026.parquet"))
    ap.add_argument("--seasons", nargs="*", type=int, help="test only these seasons")
    ap.add_argument("--tag", default="", help="suffix for output files")
    ap.add_argument("--skip-cycling", action="store_true")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    args.out.mkdir(parents=True, exist_ok=True)
    df, st = load(args.data)
    d = df[df.model == MODEL].copy()
    names = list(st.station_id)
    mem = load_members(args.data, names) if args.members == "ifs" else load_members_aifs(args.aifs_file, st)
    index = pd.MultiIndex.from_frame(d[CASE].drop_duplicates().sort_values(CASE))
    cube = anomaly_cube(mem, index, names)
    log.info("anomaly cube %s, cases with members: %.0f%%", cube.shape,
             100 * (~np.isnan(cube).all((1, 2, 3))).mean())

    # ---- Test 1: unobserved place ----
    parts = []
    for mode_name, mode in [("time", False), ("cov", "covariates")]:
        for s in sorted(d[d.common].season.unique()):
            if args.seasons and s not in args.seasons:
                continue
            test = d[d.season == s]
            sel = index.get_level_values("init_time").year == s
            for h in sorted(test.station_id.unique()):
                train = d[(d.season != s) & (d.station_id != h)]
                if train.empty:
                    continue
                bgm = BackgroundModel(use_place=mode).fit(train)
                sig2 = error_variances(bgm.predict(train))
                an = analyse_held_out(bgm.predict(test), cube[sel], index[sel], st, h, sig2)
                if an.empty:
                    continue
                extra = test[test.station_id == h][CASE + ["hi_obs", "common", "day"]]
                parts.append(an.merge(extra, on=CASE).assign(season=s, background=mode_name, sig2_t=sig2[0]))
            log.info("test 1 %s season %d done", mode_name, s)
    res = pd.concat(parts, ignore_index=True)
    res = res[res.common & res.has_ens].copy()
    res["model"] = res.background  # summarise/add_tuned_alerts group by "model"
    res["hi_bg"] = heat_index_from_td(res.t2m_bg, res.td2m_bg)
    if res.season.nunique() == 1:  # one season: settings and alert thresholds picked month-out instead
        log.info("single season: leave-one-month-out picking")
        res["season"] = res.valid_time.dt.month
    fams = ["enkf", "hybrid", "scaled", "scaledhyb"]
    picks = {}
    for bg, g in res.groupby("background"):
        for fam in fams:
            picks[(bg, fam)] = pick_per_season(g, fam)
    for fam in fams:
        res[f"hi_{fam}"] = np.nan
        for bg in res.background.unique():
            sub = res.background == bg
            res.loc[sub] = apply_pick(res.loc[sub].copy(), picks[(bg, fam)], f"hi_{fam}")
    cols = {"background": "hi_bg", "OI (current)": "hi_oi", "EnKF": "hi_enkf", "hybrid EnKF + OI": "hi_hybrid",
            "EnKF, spread rescaled": "hi_scaled", "hybrid, spread rescaled": "hi_scaledhyb"}
    res = add_tuned_alerts(res, cols)
    t1 = summarise(res[res.day == 1], cols, ["model"]).rename(columns={"model": "background"})
    t1_st = summarise(res[res.day == 1], {k: v for k, v in cols.items() if k != "background"},
                      ["model", "station_id"]).rename(columns={"model": "background"})
    grid_cols = {c: c for f in fams for c in setting_cols(res, f)}
    grid = summarise(res[res.day == 1], grid_cols, ["model"])[["model", "estimate", "hi_mae", "hi_bias"]]
    grid = grid.rename(columns={"model": "background"})
    pick_tab = pd.DataFrame([dict(background=bg, family=fam, **{str(s): c.replace("hi_", "") for s, c in p.items()})
                             for (bg, fam), p in picks.items()])
    aft = res[(res.valid_time.dt.hour == 6) & (res.background == "time")]
    spread = pd.DataFrame({
        "day": [1, 2, 3],
        "ens_spread_T": [aft[aft.day == k].spread_t.mean() for k in [1, 2, 3]],
        "bg_rmse_T": [np.sqrt(((aft[aft.day == k].t2m_obs - aft[aft.day == k].t2m_bg) ** 2).mean()) for k in [1, 2, 3]],
        "oi_sigma_b_T": [np.sqrt(aft.sig2_t.mean())] * 3,
    }).round(2)
    tag = args.tag
    t1.to_csv(args.out / f"enkf_unobserved_place{tag}.csv", index=False)
    grid.to_csv(args.out / f"enkf_grid{tag}.csv", index=False)
    if args.skip_cycling:
        md = [f"# Stage 5: {args.members.upper()} ENS covariances vs OI{tag}", "",
              f"Seasons tested: {sorted(res.valid_time.dt.year.unique())}; picking folds: {sorted(res.season.unique())}.", "",
              "## Test 1 (day 1)", "", to_md(t1), "", "### By station", "", to_md(t1_st), "",
              "### Settings picked", "", to_md(pick_tab), "", "### All settings", "", to_md(grid), "",
              "### Spread vs error (T, 14:00 PHT)", "", to_md(spread), ""]
        (args.out / f"enkf_evaluation{tag}.md").write_text("\n".join(md))
        log.info("wrote %s", args.out / f"enkf_evaluation{tag}.md")
        return 0

    # ---- Test 2: cycling at known stations ----
    cyc_parts = []
    for s in sorted(d[d.common].season.unique()):
        if args.seasons and s not in args.seasons:
            continue
        train, test = d[d.season != s], d[d.season == s]
        bgm = BackgroundModel(use_place=False).fit(train)
        p_tr, p_te = bgm.predict(train), bgm.predict(test)
        sig2 = error_variances(p_tr)
        for a in [0, 6]:
            for label, p in [("train", p_tr), ("test", p_te)]:
                p = p.copy()
                for v in VARS:
                    p[f"{v}_err"] = p[f"{v}_obs"] - p[f"{v}_bg"]
                d0 = p[p.lead_h == a][["init_time", "station_id", "t2m_err", "td2m_err"]].rename(
                    columns={"t2m_err": "t2m_d0", "td2m_err": "td2m_d0"})
                q = p[p.lead_h > a].merge(d0, on=["init_time", "station_id"]).dropna(
                    subset=["t2m_d0", "td2m_d0"])
                if label == "train":
                    q_tr = q
                else:
                    q_te = q
            if q_te.empty:
                continue
            out = q_te[CASE + ["station_id", "t2m_bg", "td2m_bg", "t2m_obs", "td2m_obs", "hi_obs", "hi_bg",
                               "common", "day"]].copy()
            # live rule
            g0 = [s2 / (s2 + s2 * RATIO) for s2 in sig2]
            dec = np.exp(-(q_te.lead_h - a) / TAU_H).to_numpy()
            t = q_te.t2m_bg + g0[0] * dec * q_te.t2m_d0
            td = q_te.td2m_bg + g0[1] * dec * q_te.td2m_d0
            out["hi_live"] = heat_index_from_td(t, np.minimum(td, t))
            # per-lead regression weight fitted on training seasons
            for v in VARS:
                g = q_tr.dropna(subset=[f"{v}_err"]).groupby("lead_h")
                w = g.apply(lambda x: (x[f"{v}_err"] * x[f"{v}_d0"]).sum() / max((x[f"{v}_d0"] ** 2).sum(), 1e-9))
                out[f"{v}_fit"] = q_te[f"{v}_bg"] + q_te.lead_h.map(w).fillna(0) * q_te[f"{v}_d0"]
            out["hi_fitted"] = heat_index_from_td(out.t2m_fit, np.minimum(out.td2m_fit, out.t2m_fit))
            # ensemble 4D gain: target (T, Td) at lead t, obs (T, Td) at lead a, same station
            key_a = pd.MultiIndex.from_arrays([q_te.init_time, np.full(len(q_te), a), q_te.init_time
                                               + pd.Timedelta(hours=a)], names=CASE)
            key_t = pd.MultiIndex.from_frame(q_te[CASE])
            pos_a, pos_t = index.get_indexer(key_a), index.get_indexer(key_t)
            si = q_te.station_id.map({n: i for i, n in enumerate(names)}).to_numpy()
            ok = (pos_a >= 0) & (pos_t >= 0)
            a_o = np.where(ok[:, None, None], cube[pos_a, :, si, :], np.nan)
            a_t = np.where(ok[:, None, None], cube[pos_t, :, si, :], np.nan)
            ens_ok = ok & ~np.isnan(a_o).any((1, 2)) & ~np.isnan(a_t).any((1, 2))
            out["has_ens"] = ens_ok
            y = q_te[["t2m_d0", "td2m_d0"]].to_numpy()
            dt_h = (q_te.lead_h - a).to_numpy(float)
            r_oo = np.diag([s2 * RATIO for s2 in sig2])
            for beta, lam, mv in itertools.product([1.0, 0.5], LAMS, [False, True]):
                fam = "enkf" if beta == 1.0 else "hybrid"
                col = f"hi_{fam}_l{lam:g}_{'mv' if mv else 'uv'}"
                t, td = q_te.t2m_bg.to_numpy().copy(), q_te.td2m_bg.to_numpy().copy()
                rows = np.flatnonzero(ens_ok)
                loc = np.array([[1.0, float(mv)], [float(mv), 1.0]])
                # static time covariance differs per row (lead gap): build per row
                b_to = np.einsum("n,vw->nvw", np.exp(-dt_h[rows] / TAU_H), np.diag(sig2))
                b_oo = np.diag(sig2)
                p_to = beta * lam * np.einsum("nkt,nko->nto", np.nan_to_num(a_t[rows]),
                                              np.nan_to_num(a_o[rows])) / (cube.shape[1] - 1) * loc
                p_oo = beta * lam * np.einsum("nkt,nko->nto", np.nan_to_num(a_o[rows]),
                                              np.nan_to_num(a_o[rows])) / (cube.shape[1] - 1) * loc
                p_to = p_to + (1 - beta) * b_to
                p_oo = p_oo + (1 - beta) * b_oo
                k = np.linalg.solve(p_oo + r_oo, np.swapaxes(p_to, 1, 2)).swapaxes(1, 2)
                inc = np.einsum("nto,no->nt", k, y[rows])
                t[rows] += inc[:, 0]
                td[rows] += inc[:, 1]
                out[col] = heat_index_from_td(t, np.minimum(td, t))
            cyc_parts.append(out.assign(season=s, a=a))
        log.info("test 2 season %d done", s)
    cyc = pd.concat(cyc_parts, ignore_index=True)
    cyc = cyc[cyc.common & cyc.has_ens].copy()
    rows2 = []
    for a, g in cyc.groupby("a"):
        g = g.copy()
        g["day"] = np.ceil(g.lead_h / 24).astype(int)
        for fam in ["enkf", "hybrid"]:
            # with the analysis at 14:00 on day 0, the first afternoon forecast is day 2: pick on all days
            g = apply_pick(g, pick_per_season(g, fam, day=None), f"hi_{fam}")
        g["model"] = f"analysis at lead {a} h"
        c2 = {"no cycling": "hi_bg", "live rule (decay 12 h)": "hi_live", "fitted weight per lead": "hi_fitted",
              "EnKF time covariance": "hi_enkf", "hybrid": "hi_hybrid"}
        rows2.append(summarise(g, c2, ["model", "day"]))
    s_cyc = pd.concat(rows2, ignore_index=True)
    s_cyc = s_cyc[s_cyc.n > 0]  # analysis at 14:00 day 0 leaves no day-1 afternoon to forecast
    s_cyc.to_csv(args.out / f"enkf_cycling{tag}.csv", index=False)

    md = [
        "# Stage 5: ensemble (EnKF-style) assimilation vs OI",
        "",
        "IFS ENS mean background, heat index at 14:00 PHT, 2021-2026 hot seasons (00 UTC runs),",
        "only cases with all 51 members. EnKF/hybrid settings (inflation lambda, uni/multivariate)",
        "are picked per held-out season on the other seasons.",
        "",
        "## Test 1: unobserved place, each station held out in turn (day 1)",
        "",
        to_md(t1),
        "",
        "### By held-out station (day 1)",
        "",
        to_md(t1_st),
        "",
        "### Settings picked per held-out season",
        "",
        to_md(pick_tab),
        "",
        "### All settings (day 1 MAE)",
        "",
        to_md(grid),
        "",
        "### Ensemble spread vs background error at the stations (T, 14:00 PHT)",
        "",
        to_md(spread),
        "",
        "## Test 2: cycling at known stations",
        "",
        to_md(s_cyc),
        "",
    ]
    (args.out / f"enkf_evaluation{tag}.md").write_text("\n".join(md))
    log.info("wrote %s", args.out / f"enkf_evaluation{tag}.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
