"""Fetch past AIFS ENS 2 m temperature and dew point over Metro Manila.

AIFS ENS (51 members) is operational since July 2025, so the 2026 hot season
(March-May, 00 UTC runs) is the only one available. ECMWF open data on Google
Cloud keeps it; each field is read by byte range from the GRIB index, cropped
to a small box around Metro Manila, and kept as rows.

Default steps 6, 30 and 54 h are 14:00 PHT on days 0-2 (the scored hour).
Output: one parquet with init_time, lead_h, ensemble_member, latitude,
longitude, t2m, td2m (deg C). About 10 minutes with 16 threads.

Usage:
    python analysis/fetch_aifs_ens.py --out analysis/inputs/aifs-ens-box_2026.parquet
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import eccodes
import numpy as np
import pandas as pd
import requests

BASE = "https://storage.googleapis.com/ecmwf-open-data"
BOX = dict(lat_min=14.0, lat_max=15.25, lon_min=120.5, lon_max=121.5)
PARAMS = {"2t": "t2m", "2d": "td2m"}
log = logging.getLogger("fetch_aifs_ens")
session = requests.Session()


def get(url: str, rng: tuple[int, int] | None = None) -> bytes:
    headers = {"Range": f"bytes={rng[0]}-{rng[0] + rng[1] - 1}"} if rng else {}
    for attempt in range(6):
        try:
            r = session.get(url, headers=headers, timeout=60)
            if r.status_code in (200, 206):
                return r.content
            if r.status_code == 404:
                raise FileNotFoundError(url)
        except requests.RequestException:
            pass
        time.sleep(2 ** attempt)
    raise RuntimeError(f"failed: {url}")


def decode(buf: bytes) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    gid = eccodes.codes_new_from_message(buf)
    try:
        ni, nj = eccodes.codes_get(gid, "Ni"), eccodes.codes_get(gid, "Nj")
        lat0 = eccodes.codes_get(gid, "latitudeOfFirstGridPointInDegrees")
        lon0 = eccodes.codes_get(gid, "longitudeOfFirstGridPointInDegrees")
        dlat = eccodes.codes_get(gid, "jDirectionIncrementInDegrees")
        dlon = eccodes.codes_get(gid, "iDirectionIncrementInDegrees")
        vals = eccodes.codes_get_values(gid).reshape(nj, ni)
    finally:
        eccodes.codes_release(gid)
    lats = lat0 - dlat * np.arange(nj)
    lons = (lon0 + dlon * np.arange(ni)) % 360
    li = np.flatnonzero((lats >= BOX["lat_min"]) & (lats <= BOX["lat_max"]))
    lo = np.flatnonzero((lons >= BOX["lon_min"]) & (lons <= BOX["lon_max"]))
    return lats[li], lons[lo], vals[np.ix_(li, lo)]


def one_file(date: pd.Timestamp, step: int, kind: str) -> list[dict]:
    stem = f"{BASE}/{date:%Y%m%d}/00z/aifs-ens/0p25/enfo/{date:%Y%m%d}000000-{step}h-enfo-{kind}"
    entries = [json.loads(line) for line in get(stem + ".index").decode().splitlines() if line.strip()]
    rows = []
    for e in entries:
        if e.get("param") not in PARAMS or e.get("levtype") != "sfc":
            continue
        lats, lons, v = decode(get(stem + ".grib2", (e["_offset"], e["_length"])))
        member = int(e.get("number", 0)) if kind == "pf" else 0
        la, lo = np.meshgrid(lats, lons, indexing="ij")
        rows.append(pd.DataFrame(dict(init_time=date, lead_h=step, ensemble_member=member,
                                      latitude=la.ravel(), longitude=lo.ravel(),
                                      var=PARAMS[e["param"]], value=v.ravel() - 273.15)))
    return rows


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=Path("analysis/inputs/aifs-ens-box_2026.parquet"))
    ap.add_argument("--start", default="2026-03-01")
    ap.add_argument("--end", default="2026-05-31")
    ap.add_argument("--steps", nargs="+", type=int, default=[6, 30, 54])
    ap.add_argument("--threads", type=int, default=16)
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    dates = pd.date_range(args.start, args.end, tz="UTC")
    jobs = [(d, s, k) for d in dates for s in args.steps for k in ("cf", "pf")]
    parts, missing = [], []

    def run(job):
        try:
            return one_file(*job)
        except FileNotFoundError:
            missing.append(job)
            return []

    with ThreadPoolExecutor(args.threads) as ex:
        for i, rows in enumerate(ex.map(run, jobs)):
            parts.extend(rows)
            if i % 50 == 0:
                log.info("%d / %d files", i, len(jobs))
    df = pd.concat(parts, ignore_index=True)
    df = df.pivot_table(index=["init_time", "lead_h", "ensemble_member", "latitude", "longitude"],
                        columns="var", values="value").reset_index()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(args.out, index=False)
    log.info("wrote %s: %d rows, %d runs, members per run %s; %d files missing", args.out, len(df),
             df.init_time.nunique(), df.groupby(["init_time", "lead_h"]).ensemble_member.nunique().describe().to_dict(),
             len(missing))
    return 0


if __name__ == "__main__":
    sys.exit(main())
