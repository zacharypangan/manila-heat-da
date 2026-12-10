"""Score raw forecasts of temperature, dew point and heat index at stations.

Inputs: data/stations/obs_hourly.parquet and data/forecasts/<model>_<year>.parquet
Outputs (in --out): scores_common.csv, scores_ifs_long.csv, danger.csv,
scores_by_station.csv and scorecard.md.

Forecasts are compared with the station value at the same valid hour.
Every model is scored at 00, 06, 12 and 18 UTC (AIFS has 6-hourly steps).
06 UTC is 14:00 Philippine time, close to the daily peak, so the "afternoon"
rows stand in for the daily maximum.

Usage:
    python scorecard/score.py --data data --out scorecard/results
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from heatda.heat import DANGER_C, heat_index_from_td  # noqa: E402

log = logging.getLogger("score")
SYNOPTIC_HOURS = [0, 6, 12, 18]


def load_obs(path: Path) -> pd.DataFrame:
    obs = pd.read_parquet(path)
    obs["time"] = pd.to_datetime(obs["time"], utc=True)
    obs["valid_time"] = obs["time"].dt.round("h")
    obs["offset"] = (obs["time"] - obs["valid_time"]).abs()
    # Keep the report closest to each hour.
    obs = obs.sort_values("offset").drop_duplicates(["station_id", "valid_time"])
    obs = obs[obs["offset"] <= pd.Timedelta(minutes=20)]
    obs = obs.rename(columns={"t2m": "t2m_obs", "td2m": "td2m_obs"})
    obs["hi_obs"] = heat_index_from_td(obs.t2m_obs, obs.td2m_obs)
    return obs[["station_id", "valid_time", "t2m_obs", "td2m_obs", "hi_obs"]]


def load_forecasts(folder: Path, min_lead: int = 1) -> pd.DataFrame:
    files = [f for f in sorted(folder.glob("*.parquet")) if "-members_" not in f.name]
    fc = pd.concat([pd.read_parquet(f) for f in files], ignore_index=True)
    fc["valid_time"] = pd.to_datetime(fc["valid_time"], utc=True)
    fc["init_time"] = pd.to_datetime(fc["init_time"], utc=True)
    fc = fc[fc.valid_time.dt.hour.isin(SYNOPTIC_HOURS) & (fc.lead_h >= min_lead)]
    fc["hi"] = heat_index_from_td(fc.t2m, fc.td2m)
    fc["day"] = np.ceil(fc.lead_h / 24).astype(int)
    fc["season"] = fc.init_time.dt.year
    return fc


def metrics(df: pd.DataFrame, keys: list[str]) -> pd.DataFrame:
    rows = []
    for var, obs_col in [("t2m", "t2m_obs"), ("td2m", "td2m_obs"), ("hi", "hi_obs")]:
        d = df.dropna(subset=[var, obs_col]).assign(err=lambda x: x[var] - x[obs_col])
        g = d.groupby(keys)["err"]
        m = pd.DataFrame({
            "n": g.size(),
            "bias": g.mean(),
            "mae": g.apply(lambda e: e.abs().mean()),
            "rmse": g.apply(lambda e: np.sqrt((e ** 2).mean())),
        }).reset_index()
        m.insert(0, "variable", var)
        rows.append(m)
    return pd.concat(rows, ignore_index=True).round(2)


def danger_table(df: pd.DataFrame) -> pd.DataFrame:
    d = df[(df.valid_time.dt.hour == 6)].dropna(subset=["hi", "hi_obs"])
    out = []
    for (model, day), g in d.groupby(["model", "day"]):
        o, f = g.hi_obs >= DANGER_C, g.hi >= DANGER_C
        hits, misses, fa = int((o & f).sum()), int((o & ~f).sum()), int((~o & f).sum())
        out.append(dict(model=model, day=day, n=len(g), observed_danger=int(o.sum()),
                        hits=hits, misses=misses, false_alarms=fa,
                        pod=round(hits / max(hits + misses, 1), 2),
                        far=round(fa / max(hits + fa, 1), 2)))
    return pd.DataFrame(out)


def to_md(df: pd.DataFrame) -> str:
    cols = list(df.columns)
    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    lines += ["| " + " | ".join(str(v) for v in row) + " |" for row in df.itertuples(index=False)]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", type=Path, default=Path("data"))
    ap.add_argument("--out", type=Path, default=Path("scorecard/results"))
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    args.out.mkdir(parents=True, exist_ok=True)

    obs = load_obs(args.data / "stations" / "obs_hourly.parquet")
    fc = load_forecasts(args.data / "forecasts")
    df = fc.merge(obs, on=["station_id", "valid_time"], how="inner")
    log.info("matched %d forecast-observation pairs", len(df))

    # Common sample: only (station, valid time, lead) present for every model.
    n_models = df.model.nunique()
    key = ["station_id", "valid_time", "lead_h"]
    common = df[df.groupby(key)["model"].transform("nunique") == n_models]
    s_common = metrics(common, ["model", "day"])
    s_ifs = metrics(df[df.model.str.startswith("ifs-ens")], ["model", "season", "day"])
    s_station = metrics(common, ["model", "station_id", "day"])
    s_peak = metrics(common[common.valid_time.dt.hour == 6], ["model", "day"])
    danger = danger_table(common)

    s_common.to_csv(args.out / "scores_common.csv", index=False)
    s_ifs.to_csv(args.out / "scores_ifs_long.csv", index=False)
    s_station.to_csv(args.out / "scores_by_station.csv", index=False)
    s_peak.to_csv(args.out / "scores_afternoon.csv", index=False)
    danger.to_csv(args.out / "danger.csv", index=False)

    seasons = sorted(int(y) for y in common.valid_time.dt.year.unique())
    md = [
        "# Stage 1 scorecard: raw forecasts at Metro Manila stations",
        "",
        f"Hot seasons (Mar-May) in the common sample: {seasons}. Stations: {sorted(common.station_id.unique())}.",
        "Errors are forecast minus observed, in deg C. Day 1 = leads 1-24 h from 00 UTC runs.",
        "",
        "## Heat index at 14:00 PHT (06 UTC), all models, same cases",
        "",
        to_md(s_peak[s_peak.variable == "hi"]),
        "",
        "## All variables, 00/06/12/18 UTC, same cases",
        "",
        to_md(s_common),
        "",
        "## PAGASA Danger level (heat index >= 42 C) at 14:00 PHT",
        "",
        to_md(danger),
        "",
        "## IFS ENS by season (longer record)",
        "",
        to_md(s_ifs[s_ifs.variable == "hi"]),
        "",
    ]
    (args.out / "scorecard.md").write_text("\n".join(md))
    log.info("wrote %s", args.out / "scorecard.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
