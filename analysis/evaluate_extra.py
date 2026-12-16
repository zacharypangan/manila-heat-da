"""Do the citizen (CWOP) stations help the analysis at the official stations?

Held-out test, as in evaluate.py: for each season s and official station h,
the background is fitted on the other seasons at the other official stations,
and OI at h uses only other stations. The citizen stations are never used to
fit the background; they only add innovations to the OI.

Citizen reports are bias-corrected first: for each citizen station, variable
and hour of day, the mean (observed - background) over the other seasons is
subtracted (leave-season-out, at least MIN_BIAS_N cases, otherwise the station
is not used that season). They also get a larger observation error than the
official stations.

Inputs:
  <data>/stations, <data>/forecasts, <data>/static   (as evaluate.py)
  <extra>/obs_hourly.parquet, <extra>/stations.csv     (obs/fetch_madis.py)
  <extra-forecasts>/*.parquet                          (scorecard/fetch_forecasts.py
                                                        --stations <extra>/stations.csv)
Outputs (in --out): extra_stations.csv, extra_stations_by_station.csv,
extra_bias.csv, extra_stations.md

Usage:
    python analysis/evaluate_extra.py --data data --extra data/stations_madis \
        --extra-forecasts data/forecasts_madis --out analysis/results
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import xarray as xr

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scorecard"))
sys.path.insert(0, str(ROOT / "analysis"))
from evaluate import add_tuned_alerts, load, summarise  # noqa: E402
from heatda.heat import heat_index_from_td  # noqa: E402
from heatda.model import BackgroundModel, add_time_features, distance_km  # noqa: E402
from heatda.static import at_points  # noqa: E402
from score import load_forecasts, load_obs, to_md  # noqa: E402

log = logging.getLogger("evaluate_extra")
L_KM = 20.0
R_OFFICIAL = 0.25
R_CITIZEN = [0.25, 0.5, 1.0, 2.0]
MIN_BIAS_N = 15
# Dew point sensor about 4 C too moist against NAIA (obs/README.md): T only.
DROP_TD = ["E0758"]
MODES = {"time": False, "cov": "covariates"}
KEY = ["init_time", "lead_h", "valid_time"]


def load_extra(extra: Path, extra_fc: Path, data: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    obs = load_obs(extra / "obs_hourly.parquet")
    for sid in DROP_TD:
        obs.loc[obs.station_id.str.endswith(":" + sid), "td2m_obs"] = np.nan
    fc = load_forecasts(extra_fc, min_lead=0)
    df = fc.merge(obs, on=["station_id", "valid_time"], how="inner").dropna(subset=["t2m_obs"])
    df = add_time_features(df)
    st = pd.read_csv(extra / "stations.csv")
    st = st[st.station_id.isin(df.station_id.unique())].reset_index(drop=True)
    static = xr.open_dataset(data / "static" / "covariates.nc")
    cov = pd.DataFrame(at_points(static, st.LAT, st.LON))
    cov["station_id"] = st.station_id
    df = df.merge(cov, on="station_id")
    log.info("citizen cases per station and season:\n%s",
             df[df.lead_h == 24].groupby(["station_id", "season"]).size().unstack(fill_value=0))
    return df, st


def oi_point(h_lat, h_lon, lat, lon, ratios, inn) -> np.ndarray:
    """OI increment at one point for each row of inn (rows x obs, NaN = missing),
    with a per-observation error ratio."""
    inc = np.zeros(inn.shape[0])
    avail = ~np.isnan(inn)
    c_to_all = np.exp(-distance_km([h_lat], [h_lon], lat, lon)[0] / L_KM)
    c_oo_all = np.exp(-distance_km(lat, lon, lat, lon) / L_KM)
    for pattern in np.unique(avail, axis=0):
        if not pattern.any():
            continue
        rows = (avail == pattern).all(axis=1)
        c_oo = c_oo_all[np.ix_(pattern, pattern)] + np.diag(ratios[pattern])
        w = c_to_all[pattern] @ np.linalg.inv(c_oo)
        inc[rows] = inn[rows][:, pattern] @ w
    return inc


def citizen_bias(p_other: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for v in ["t2m", "td2m"]:
        e = (p_other[f"{v}_obs"] - p_other[f"{v}_bg"]).rename("err")
        g = pd.concat([p_other[["station_id", "hour"]], e], axis=1).dropna().groupby(["station_id", "hour"])["err"]
        b = g.agg(["mean", "count"]).reset_index().assign(var=v)
        rows.append(b[b["count"] >= MIN_BIAS_N])
    return pd.concat(rows, ignore_index=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", type=Path, default=Path("data"))
    ap.add_argument("--extra", type=Path, default=Path("data/stations_madis"))
    ap.add_argument("--extra-forecasts", type=Path, default=Path("data/forecasts_madis"))
    ap.add_argument("--out", type=Path, default=Path("analysis/results"))
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    args.out.mkdir(parents=True, exist_ok=True)

    df, st = load(args.data)
    ex, st_ex = load_extra(args.extra, args.extra_forecasts, args.data)
    pos = pd.concat([st[["station_id", "LAT", "LON"]], st_ex[["station_id", "LAT", "LON"]]]).set_index("station_id")
    citizens = list(st_ex.station_id)

    parts, biases = [], []
    for model, d in df.groupby("model"):
        e_model = ex[ex.model == model]
        for s in sorted(d[d.common].season.unique()):
            test = d[d.season == s]
            for h in sorted(test.station_id.unique()):
                train = d[(d.season != s) & (d.station_id != h)]
                if train.empty:
                    continue
                officials = [o for o in test.station_id.unique() if o != h]
                base = None
                for name, mode in MODES.items():
                    bgm = BackgroundModel(use_place=mode).fit(train)
                    p_off = bgm.predict(test)
                    p_ex = bgm.predict(e_model) if len(e_model) else e_model
                    bias = citizen_bias(p_ex[p_ex.season != s]) if len(p_ex) else pd.DataFrame()
                    biases.append(bias.assign(model=model, season=s, held_out=h, mode=name))
                    p_ex_s = p_ex[p_ex.season == s].copy()
                    raw_ex = p_ex_s.copy()
                    for v in ["t2m", "td2m"]:
                        b = bias[bias["var"] == v].set_index(["station_id", "hour"])["mean"]
                        k = pd.MultiIndex.from_frame(p_ex_s[["station_id", "hour"]])
                        p_ex_s[f"{v}_obs"] = p_ex_s[f"{v}_obs"].to_numpy() - b.reindex(k).to_numpy()
                    cols = ["t2m_bg", "td2m_bg", "t2m_obs", "td2m_obs"]

                    def wide(frames):
                        long = pd.concat([f[KEY + ["station_id"] + cols] for f in frames], ignore_index=True)
                        return long.drop_duplicates(KEY + ["station_id"]).set_index(KEY + ["station_id"]).unstack("station_id")

                    w_corr = wide([p_off, p_ex_s])
                    w_raw = wide([p_off, raw_ex])
                    present = set(w_corr["t2m_bg"].columns)
                    if h not in present:
                        break
                    tgt = w_corr.xs(h, axis=1, level=1)
                    out = tgt[["t2m_bg", "td2m_bg"]].copy()
                    out["hi_bg"] = heat_index_from_td(out.t2m_bg, np.minimum(out.td2m_bg, out.t2m_bg))
                    off = [o for o in officials if o in present]
                    cit = [c for c in citizens if c in present]
                    setups = {"official": (w_corr, off, [])}
                    for r in R_CITIZEN:
                        setups[f"citizen_r{r:g}"] = (w_corr, off + cit, [r] * len(cit))
                    setups["citizen_nobias_r1"] = (w_raw, off + cit, [1.0] * len(cit))
                    for label, (w, use, r_cit) in setups.items():
                        if not use:
                            continue
                        ratios = np.array([R_OFFICIAL] * (len(use) - len(r_cit)) + r_cit)
                        lat, lon = pos.LAT[use].to_numpy(), pos.LON[use].to_numpy()
                        an = {}
                        for v in ["t2m", "td2m"]:
                            inn = (w[f"{v}_obs"][use] - w[f"{v}_bg"][use]).to_numpy()
                            an[v] = tgt[f"{v}_bg"].to_numpy() + oi_point(pos.LAT[h], pos.LON[h], lat, lon, ratios, inn)
                        out[f"hi_{name}_{label}"] = heat_index_from_td(an["t2m"], np.minimum(an["td2m"], an["t2m"]))
                    out = out.drop(columns=["t2m_bg", "td2m_bg"]).rename(columns={"hi_bg": f"hi_bg_{name}"}).reset_index()
                    if base is None:
                        first = p_off[p_off.station_id == h][KEY + ["hi_obs", "common", "day"]]
                        base = first.merge(out, on=KEY)
                    else:
                        base = base.merge(out, on=KEY)
                if base is not None:
                    parts.append(base.assign(model=model, season=s, station_id=h))
            log.info("%s season %d done", model, s)

    res = pd.concat(parts, ignore_index=True)
    res = res[res.common]
    est = [c for c in res.columns if c.startswith("hi_") and c != "hi_obs"]
    cols = {c[3:]: c for c in est}
    res = add_tuned_alerts(res, cols)
    s1 = summarise(res[res.day == 1], cols, ["model"])
    s_st = summarise(res[res.day == 1], {k: v for k, v in cols.items() if "official" in k or "r1" in k},
                     ["model", "station_id"])
    b = pd.concat(biases, ignore_index=True)
    b_sum = (b[b["mode"] == "cov"].groupby(["model", "station_id", "var", "hour"])["mean"]
             .agg(["mean", "std"]).round(2).reset_index())
    s1.to_csv(args.out / "extra_stations.csv", index=False)
    s_st.to_csv(args.out / "extra_stations_by_station.csv", index=False)
    b_sum.to_csv(args.out / "extra_bias.csv", index=False)
    md = [
        "# Citizen (CWOP) stations in the OI: held-out official stations",
        "",
        "Day 1 heat index at 14:00 PHT, 2024-2026 hot seasons. Each official station is held out in turn;",
        f"OI L = {L_KM:g} km, official error ratio {R_OFFICIAL:g}, citizen ratio r as labelled.",
        "Citizen reports are bias-corrected per station and hour on the other seasons, except",
        "`citizen_nobias_r1`. Estimates: `bg_<mode>` background, `<mode>_official` OI from the other",
        "official stations only, `<mode>_citizen_r*` adds the citizen stations. Modes: `time` = time",
        "correction, `cov` = time + land cover.",
        "",
        to_md(s1),
        "",
        "## By held-out station (day 1)",
        "",
        to_md(s_st),
        "",
        "## Citizen biases (observed - background, deg C, mean over held-out folds; land-cover mode)",
        "",
        to_md(b_sum[b_sum.hour == 6]),
        "",
    ]
    (args.out / "extra_stations.md").write_text("\n".join(md))
    log.info("wrote %s", args.out / "extra_stations.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
