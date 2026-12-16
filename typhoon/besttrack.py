"""Download IBTrACS (western Pacific) and keep the storms that entered the
Philippine Area of Responsibility (PAR) in the chosen seasons.

IBTrACS (NOAA NCEI, open) merges agency best tracks. For the current season
it is provisional: positions and winds come from JTWC working best tracks
(USA_* columns) until JMA (TOKYO_*) and JTWC finalise theirs, usually in the
following spring. We take the IBTrACS merged position, and for intensity the
JTWC 1-minute wind and pressure, falling back to JMA's when JTWC has none.
The agency used is kept in the output so the scorecard can say so.

Output: <out>/besttrack.parquet, one row per storm per time (3-hourly where
IBTrACS has it), and <out>/storms.csv, one row per storm.

Usage:
    python typhoon/besttrack.py --seasons 2026 --out data/typhoon
"""

from __future__ import annotations

import argparse
import io
import logging
from pathlib import Path

import numpy as np
import pandas as pd
import requests

URL = "https://www.ncei.noaa.gov/data/international-best-track-archive-for-climate-stewardship-ibtracs/v04r01/access/csv/ibtracs.{subset}.list.v04r01.csv"
KT = 0.514444

# PAR corners (PAGASA): 5N 115E, 15N 115E, 21N 120E, 25N 120E, 25N 135E, 5N 135E.
PAR = np.array([(115, 5), (115, 15), (120, 21), (120, 25), (135, 25), (135, 5)], dtype=float)

log = logging.getLogger("besttrack")


def in_par(lon: np.ndarray, lat: np.ndarray) -> np.ndarray:
    """Point-in-polygon (ray casting) for the PAR polygon."""
    lon, lat = np.asarray(lon, float), np.asarray(lat, float)
    inside = np.zeros(lon.shape, bool)
    x, y = PAR[:, 0], PAR[:, 1]
    j = len(PAR) - 1
    for i in range(len(PAR)):
        cross = ((y[i] > lat) != (y[j] > lat)) & (lon < (x[j] - x[i]) * (lat - y[i]) / (y[j] - y[i] + 1e-12) + x[i])
        inside ^= cross
        j = i
    return inside


def load(subset: str) -> pd.DataFrame:
    r = requests.get(URL.format(subset=subset), timeout=600, headers={"User-Agent": "typhoon-scorecard/0.1"})
    r.raise_for_status()
    df = pd.read_csv(io.BytesIO(r.content), skiprows=[1], low_memory=False, keep_default_na=False, na_values=[" ", ""])
    return df


def tidy(df: pd.DataFrame, seasons: list[int]) -> pd.DataFrame:
    df = df[(df.BASIN.str.strip() == "WP") & df.SEASON.astype(int).isin(seasons)].copy()
    num = lambda c: pd.to_numeric(df[c], errors="coerce") if c in df else pd.Series(np.nan, index=df.index)
    out = pd.DataFrame(
        {
            "sid": df.SID.str.strip(),
            "name": df.NAME.str.strip(),
            "season": df.SEASON.astype(int),
            "atcf_id": df.get("USA_ATCF_ID", pd.Series("", index=df.index)).astype(str).str.strip(),
            "time": pd.to_datetime(df.ISO_TIME),
            "nature": df.NATURE.str.strip(),
            "lat": num("LAT"),
            "lon": num("LON") % 360,
            "dist2land_km": num("DIST2LAND"),
        }
    )
    usa_w, usa_p = num("USA_WIND"), num("USA_PRES")
    jma_w, jma_p = num("TOKYO_WIND"), num("TOKYO_PRES")
    out["vmax_ms"] = (usa_w * KT).where(usa_w.notna(), jma_w * KT * 1.14)  # JMA 10-min -> ~1-min
    out["pmin_hpa"] = usa_p.where(usa_p.notna(), jma_p)
    out["wind_source"] = np.where(usa_w.notna(), "JTWC 1-min", np.where(jma_w.notna(), "JMA 10-min x1.14", ""))
    out["jma_vmax_ms"] = jma_w * KT
    out["jma_pmin_hpa"] = jma_p
    out["in_par"] = in_par(out.lon.values, out.lat.values)
    return out.dropna(subset=["lat", "lon"]).sort_values(["sid", "time"]).reset_index(drop=True)


def storm_table(bt: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for sid, g in bt.groupby("sid"):
        tc = g[g.nature.isin(["TS", "NR", "MX", "SS"])]
        rows.append(
            dict(
                sid=sid,
                name=g.name.iloc[0],
                atcf_id=g.atcf_id.iloc[0],
                first=g.time.min(),
                last=g.time.max(),
                entered_par=bool(g.in_par.any()),
                par_hours=3 * int(g.in_par.sum()),
                peak_vmax_ms=float(tc.vmax_ms.max()) if len(tc) else np.nan,
                min_pmin_hpa=float(tc.pmin_hpa.min()) if len(tc) else np.nan,
                wind_source=",".join(sorted(set(g.wind_source) - {""})),
            )
        )
    return pd.DataFrame(rows).sort_values("first")


def is_active(g: pd.DataFrame) -> pd.Series:
    """Best-track rows where the storm is a tropical depression or stronger."""
    return g.nature.isin(["TS", "NR", "MX", "SS"]) & (g.vmax_ms.fillna(0) >= 25 * KT)


def forecast_inits(bt: pd.DataFrame) -> list[pd.Timestamp]:
    act = bt[is_active(bt) & bt.time.dt.hour.isin([0, 12]) & (bt.time.dt.minute == 0)]
    return sorted(set(act.time))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--seasons", nargs="+", type=int, default=[2026])
    ap.add_argument("--subset", default="last3years", help="IBTrACS file: last3years, WP, ACTIVE, ...")
    ap.add_argument("--csv", type=Path, help="use a downloaded IBTrACS csv instead")
    ap.add_argument("--out", type=Path, default=Path("data/typhoon"))
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    raw = pd.read_csv(args.csv, skiprows=[1], low_memory=False, keep_default_na=False, na_values=[" ", ""]) if args.csv else load(args.subset)
    bt = tidy(raw, args.seasons)
    storms = storm_table(bt)
    keep = storms[storms.entered_par & (storms.peak_vmax_ms >= 34 * KT)]
    log.info("%d WP storms, %d reached tropical storm strength and entered PAR:\n%s", len(storms), len(keep), keep.to_string(index=False))
    args.out.mkdir(parents=True, exist_ok=True)
    bt[bt.sid.isin(keep.sid)].to_parquet(args.out / "besttrack.parquet", index=False)
    storms.assign(scored=storms.sid.isin(keep.sid)).to_csv(args.out / "storms.csv", index=False)
    inits = forecast_inits(bt[bt.sid.isin(keep.sid)])
    (args.out / "inits.txt").write_text("\n".join(t.strftime("%Y%m%d%H") for t in inits) + "\n")
    log.info("%d forecast start times (00 and 12 UTC) with a scored storm active", len(inits))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
