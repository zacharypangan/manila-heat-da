"""Stage 2, step 1: remove forecast bias at Metro Manila stations.

Corrects 2 m temperature and dew point separately (heat index is computed
from the corrected pair), for each model, with two methods:

  - hourly: add the mean past error for that valid hour and lead day
  - gbm: gradient boosting on forecast T, Td, RH, valid hour, lead and day of
    year (no station id, so it can be applied anywhere on the map)

Two honest tests:
  - season: train on all other hot seasons, test on the held-out season at all
    stations (how well it corrects a new year at known stations)
  - station: train on the other stations, test on the held-out station (how
    well it transfers to a place with no station, i.e. the 1 km map)

Scores use the same cases as stage 1: 2024-2026, where every model exists.

Usage:
    python background/bias_correct.py --data data --out background/results
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scorecard"))
from heatda.heat import DANGER_C, heat_index_from_td, relative_humidity  # noqa: E402
from score import load_forecasts, load_obs, to_md  # noqa: E402

log = logging.getLogger("bias_correct")
FEATURES = ["t2m", "td2m", "rh", "hour", "lead_h", "doy"]


def add_features(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["rh"] = relative_humidity(df.t2m, df.td2m)
    df["hour"] = df.valid_time.dt.hour
    df["doy"] = df.valid_time.dt.day_of_year
    return df


def fit_predict(train: pd.DataFrame, test: pd.DataFrame, method: str) -> pd.DataFrame:
    """Return test with corrected columns t2m_c, td2m_c, hi_c."""
    out = test.copy()
    for var in ["t2m", "td2m"]:
        tr = train.dropna(subset=[var, f"{var}_obs"])
        err = tr[f"{var}_obs"] - tr[var]
        if method == "raw":
            corr = np.zeros(len(out))
        elif method == "hourly":
            table = err.groupby([tr.hour, tr.day]).mean()
            idx = pd.MultiIndex.from_arrays([out.hour, out.day])
            corr = table.reindex(idx).fillna(err.mean()).to_numpy()
        elif method == "gbm":
            model = HistGradientBoostingRegressor(max_iter=300, learning_rate=0.05, max_leaf_nodes=15,
                                                  min_samples_leaf=40, l2_regularization=1.0, random_state=0)
            model.fit(tr[FEATURES], err)
            corr = model.predict(out[FEATURES])
        else:
            raise ValueError(method)
        out[f"{var}_c"] = out[var] + corr
    out["td2m_c"] = np.minimum(out.td2m_c, out.t2m_c)
    out["hi_c"] = heat_index_from_td(out.t2m_c, out.td2m_c)
    return out


def scores(pred: pd.DataFrame, keys: list[str]) -> pd.DataFrame:
    rows = []
    for k, g in pred.groupby(keys):
        k = k if isinstance(k, tuple) else (k,)
        aft = g[g.hour == 6].dropna(subset=["hi_c", "hi_obs"])
        e_hi = aft.hi_c - aft.hi_obs
        o, f = aft.hi_obs >= DANGER_C, aft.hi_c >= DANGER_C
        hits, misses, fa = int((o & f).sum()), int((o & ~f).sum()), int((~o & f).sum())
        row = dict(zip(keys, k))
        row.update(
            n_afternoon=len(aft),
            hi_bias=e_hi.mean(), hi_mae=e_hi.abs().mean(),
            t2m_mae=(g.t2m_c - g.t2m_obs).abs().mean(),
            td2m_mae=(g.td2m_c - g.td2m_obs).abs().mean(),
            danger_obs=int(o.sum()), danger_pod=hits / max(hits + misses, 1),
            danger_far=fa / max(hits + fa, 1),
        )
        rows.append(row)
    return pd.DataFrame(rows).round(2)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", type=Path, default=Path("data"))
    ap.add_argument("--out", type=Path, default=Path("background/results"))
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    args.out.mkdir(parents=True, exist_ok=True)

    obs = load_obs(args.data / "stations" / "obs_hourly.parquet")
    fc = load_forecasts(args.data / "forecasts")
    df = add_features(fc.merge(obs, on=["station_id", "valid_time"], how="inner"))
    df = df.dropna(subset=["t2m", "td2m"])
    key = ["station_id", "valid_time", "lead_h"]
    n_models = df.model.nunique()
    common = df.groupby(key)["model"].transform("nunique") == n_models
    df["common"] = common
    log.info("pairs: %d, common-sample pairs: %d", len(df), int(common.sum()))

    preds = []
    for model, d in df.groupby("model"):
        seasons = sorted(d.season.unique())
        stations = sorted(d.station_id.unique())
        for method in ["raw", "hourly", "gbm"]:
            for s in seasons:  # held-out season
                test = d[(d.season == s) & d.common]
                if test.empty:
                    continue
                p = fit_predict(d[d.season != s], test, method)
                preds.append(p.assign(method=method, test="season"))
            for st in stations:  # held-out station
                test = d[(d.station_id == st) & d.common]
                if test.empty:
                    continue
                p = fit_predict(d[d.station_id != st], test, method)
                preds.append(p.assign(method=method, test="station"))
            log.info("%s %s done", model, method)
    pred = pd.concat(preds, ignore_index=True)

    s_all = scores(pred, ["test", "model", "method", "day"])
    s_station = scores(pred[pred.test == "station"], ["model", "method", "station_id"])
    s_all.to_csv(args.out / "bias_scores.csv", index=False)
    s_station.to_csv(args.out / "bias_scores_by_station.csv", index=False)

    day1 = s_all[s_all.day == 1].drop(columns="day")
    md = [
        "# Stage 2 step 1: station bias correction",
        "",
        "Heat index at 14:00 PHT (06 UTC), day 1, 2024-2026 hot seasons, same cases as stage 1.",
        "'season' = held-out hot season; 'station' = held-out station. raw = no correction.",
        "",
        to_md(day1),
        "",
        "## Held-out station, by station (all lead days)",
        "",
        to_md(s_station),
        "",
    ]
    (args.out / "bias_results.md").write_text("\n".join(md))
    log.info("wrote %s", args.out / "bias_results.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
