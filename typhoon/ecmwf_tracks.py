"""Read ECMWF's own tropical cyclone tracks (open data BUFR) for the IFS and
AIFS deterministic runs and both ensembles, and save them in the same layout
as typhoon/tracker.py output.

ECMWF runs its tracker on every open-data forecast and publishes the tracks
next to the fields (s3://ecmwf-forecasts/<date>/<hh>z/.../*-tf.bufr). We use:
  ifs_ens_mean, aifs_ens_mean   ensemble-mean position, pressure and wind,
                                at leads where at least half the members
                                still have the storm
  ifs_ecmwf, aifs_ecmwf         the deterministic tracks from ECMWF's
                                tracker, a cross-check on our own tracker

Usage:
    python typhoon/ecmwf_tracks.py --data data/typhoon
Writes <data>/ecmwf_tracks.parquet.
"""

from __future__ import annotations

import argparse
import logging
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from typhoon.besttrack import is_active  # noqa: E402
from typhoon.tracker import haversine  # noqa: E402

BASE = "https://ecmwf-forecasts.s3.amazonaws.com"
SOURCES = {
    "ifs_ecmwf": "ifs/0p25/oper",
    "aifs_ecmwf": "aifs-single/0p25/oper",
    "ifs_ens_mean": "ifs/0p25/enfo",
    "aifs_ens_mean": "aifs-ens/0p25/enfo",
}
MATCH_KM = 300.0
log = logging.getLogger("ecmwf_tracks")


def _arr(h, key):
    import eccodes

    try:
        a = np.atleast_1d(eccodes.codes_get_array(h, key)).astype(float)
    except Exception:
        return None
    a[a < -1e90] = np.nan
    return a


def decode(blob: bytes) -> list[dict]:
    """One dict per storm: id, t0 obs position, and per-member arrays."""
    import eccodes

    out = []
    import tempfile, os

    with tempfile.NamedTemporaryFile(delete=False) as f:
        f.write(blob)
        tmp = f.name
    try:
        with open(tmp, "rb") as fh:
            while True:
                h = eccodes.codes_bufr_new_from_file(fh)
                if h is None:
                    break
                try:
                    eccodes.codes_set(h, "unpack", 1)
                    ns = eccodes.codes_get(h, "numberOfSubsets")
                    sid = eccodes.codes_get(h, "stormIdentifier").strip()
                    obs_lat, obs_lon = _arr(h, "#1#latitude"), _arr(h, "#1#longitude")
                    fit = lambda a: np.full(ns, np.nan) if a is None else (np.repeat(a, ns) if a.size == 1 else a[:ns])
                    leads = [0]
                    lat = [fit(_arr(h, "#2#latitude"))]
                    lon = [fit(_arr(h, "#2#longitude"))]
                    pres = [fit(_arr(h, "#1#pressureReducedToMeanSeaLevel"))]
                    wind = [fit(_arr(h, "#1#windSpeedAt10M"))]
                    i = 1
                    while True:
                        tp = _arr(h, f"#{i}#timePeriod")
                        if tp is None:
                            break
                        leads.append(int(np.nanmax(tp)))
                        lat.append(fit(_arr(h, f"#{i * 2 + 2}#latitude")))
                        lon.append(fit(_arr(h, f"#{i * 2 + 2}#longitude")))
                        pres.append(fit(_arr(h, f"#{i + 1}#pressureReducedToMeanSeaLevel")))
                        wind.append(fit(_arr(h, f"#{i + 1}#windSpeedAt10M")))
                        i += 1
                    out.append(dict(id=sid, obs_lat=float(obs_lat[0]) if obs_lat is not None else np.nan,
                                    obs_lon=float(obs_lon[0]) % 360 if obs_lon is not None else np.nan,
                                    leads=np.array(leads), lat=np.array(lat), lon=np.array(lon) % 360,
                                    pres=np.array(pres) / 100.0, wind=np.array(wind), members=ns))
                finally:
                    eccodes.codes_release(h)
    finally:
        os.unlink(tmp)
    return out


def _get(url: str, tries: int = 5) -> requests.Response:
    import time

    for i in range(tries):
        try:
            r = requests.get(url, timeout=300)
            if r.status_code == 200:
                return r
            log.warning("%s -> HTTP %s", url, r.status_code)
        except requests.RequestException as e:
            log.warning("%s -> %s", url, e)
        time.sleep(5 * (i + 1))
    raise RuntimeError(f"giving up on {url}")


def tf_url(model: str, t0: pd.Timestamp) -> str | None:
    prefix = f"{t0:%Y%m%d}/{t0:%H}z/{SOURCES[model]}/"
    r = _get(f"{BASE}/?list-type=2&prefix={prefix}")
    keys = [k for k in re.findall(r"<Key>([^<]+)</Key>", r.text) if k.endswith("-tf.bufr")]
    return f"{BASE}/{keys[0]}" if keys else None


def storm_rows(model: str, st: dict) -> pd.DataFrame:
    lat, lon, pres, wind = st["lat"], st["lon"], st["pres"], st["wind"]
    # The first lead in some messages duplicates t0; keep 6-hourly leads only.
    rows = []
    n0 = np.isfinite(lat[0]).sum() or st["members"]
    for k, lead in enumerate(st["leads"]):
        if lead % 6:
            continue
        ok = np.isfinite(lat[k]) & np.isfinite(lon[k])
        if model.endswith("ens_mean"):
            if ok.sum() < max(1, 0.5 * st["members"]):
                break
            # Mean of positions on a sphere is fine at these scales; unwrap longitude first.
            lo = np.degrees(np.unwrap(np.radians(lon[k][ok])))
            rows.append(dict(lead=int(lead), lat=float(lat[k][ok].mean()), lon=float(lo.mean() % 360),
                             pmin=float(np.nanmean(pres[k][ok])), vmax=float(np.nanmean(wind[k][ok])), members=int(ok.sum())))
        else:
            if not ok[0]:
                break
            rows.append(dict(lead=int(lead), lat=float(lat[k][0]), lon=float(lon[k][0]), pmin=float(pres[k][0]),
                             vmax=float(wind[k][0]), members=1))
    df = pd.DataFrame(rows)
    return df.drop_duplicates("lead") if len(df) else df


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", type=Path, default=Path("data/typhoon"))
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    bt = pd.read_parquet(args.data / "besttrack.parquet")
    inits = [pd.Timestamp(s[:8] + "T" + s[8:10]) for s in (args.data / "inits.txt").read_text().split()]
    cache = args.data / "bufr"
    cache.mkdir(parents=True, exist_ok=True)
    out = []
    for t0 in inits:
        active = bt[(bt.time == t0) & is_active(bt)]
        for model in SOURCES:
            f = cache / f"{model}_{t0:%Y%m%d%H}.bufr"
            if not f.exists():
                url = tf_url(model, t0)
                if url is None:
                    log.info("%s %s: no track file", model, t0)
                    continue
                f.write_bytes(_get(url).content)
            for st in decode(f.read_bytes()):
                # Match ECMWF's storm to a best-track storm by the t0 position.
                la, lo = (st["obs_lat"], st["obs_lon"]) if np.isfinite(st["obs_lat"]) else (np.nanmean(st["lat"][0]), np.nanmean(st["lon"][0]))
                if active.empty or not np.isfinite(la):
                    continue
                d = haversine(la, lo, active.lat.values, active.lon.values)
                if d.min() > MATCH_KM:
                    continue
                tr = storm_rows(model, st)
                if tr.empty:
                    continue
                tr.insert(0, "model", model)
                tr.insert(0, "init", t0)
                tr.insert(0, "sid", active.sid.values[int(np.argmin(d))])
                out.append(tr)
        log.info("%s done", t0)
    if not out:
        log.error("no ECMWF tracks matched")
        return 1
    df = pd.concat(out, ignore_index=True).drop_duplicates(["sid", "init", "model", "lead"])
    df.to_parquet(args.data / "ecmwf_tracks.parquet", index=False)
    log.info("%d rows:\n%s", len(df), df.groupby("model").init.nunique())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
