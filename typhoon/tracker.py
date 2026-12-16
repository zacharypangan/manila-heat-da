"""A simple, model-agnostic tropical cyclone tracker.

The same tracker runs on every model's 0.25 deg, 6-hourly fields, so track
differences come from the models and not from different trackers.

Method (close to the GFDL/ECMWF practice, simplified):
  1. Start at the best-track position at the forecast start time.
  2. At each 6 h step, first guess = last position + last 6 h motion.
     Search for the mean sea level pressure minimum within SEARCH_KM of the
     first guess (START_KM at t0, from the best-track position).
  3. Refine the minimum to sub-grid position with a 3x3 quadratic fit.
  4. Accept it only if it is a closed low: the mean pressure on a ring
     RING_KM away is at least MIN_DEPTH_HPA higher than the centre.
  5. Stop the track at the first step that fails, or that leaves the domain.
Intensity: centre pressure (hPa) and maximum 10 m wind within VMAX_KM.

Models at 0.25 deg cannot resolve a typhoon's core, so their maximum winds
are far too weak and their centre pressures too high. The scorecard reports
those biases rather than hiding them.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import xarray as xr

R_EARTH = 6371.0
START_KM = 250.0
SEARCH_KM = 300.0
RING_KM = (300.0, 500.0)
MIN_DEPTH_HPA = 1.0
VMAX_KM = 250.0


def haversine(lat1, lon1, lat2, lon2):
    lat1, lon1, lat2, lon2 = map(np.radians, (lat1, lon1, lat2, lon2))
    a = np.sin((lat2 - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    return 2 * R_EARTH * np.arcsin(np.sqrt(np.clip(a, 0, 1)))


def _refine(field: np.ndarray, i: int, j: int) -> tuple[float, float, float]:
    """Sub-grid minimum from 1-D quadratic fits along each axis."""
    di = dj = 0.0
    val = field[i, j]
    if 0 < i < field.shape[0] - 1:
        a, b, c = field[i - 1, j], field[i, j], field[i + 1, j]
        den = a - 2 * b + c
        if den > 0:
            di = float(np.clip(0.5 * (a - c) / den, -0.5, 0.5))
            val = min(val, b - 0.25 * (a - c) * di)
    if 0 < j < field.shape[1] - 1:
        a, b, c = field[i, j - 1], field[i, j], field[i, j + 1]
        den = a - 2 * b + c
        if den > 0:
            dj = float(np.clip(0.5 * (a - c) / den, -0.5, 0.5))
            val = min(val, val - 0.25 * (a - c) * dj + 0.0)
    return di, dj, float(min(val, field[i, j]))


def track(ds: xr.Dataset, lat0: float, lon0: float, motion0: tuple[float, float] = (0.0, 0.0)) -> pd.DataFrame:
    """Track one storm through one forecast. Returns one row per lead (h)."""
    lat = ds.latitude.values
    lon = ds.longitude.values
    dlat, dlon = lat[1] - lat[0], lon[1] - lon[0]
    LAT, LON = np.meshgrid(lat, lon, indexing="ij")
    t0 = pd.Timestamp(ds.time.values[0])
    rows = []
    pos = (lat0, lon0)
    motion = motion0  # degrees lat, lon per 6 h
    for k, t in enumerate(ds.time.values):
        lead = int((pd.Timestamp(t) - t0) / pd.Timedelta(hours=1))
        msl = ds.msl.isel(time=k).values
        if np.all(np.isnan(msl)):
            if k == 0:  # model has no t0 output: carry the best-track start
                rows.append(dict(lead=lead, lat=lat0, lon=lon0, pmin=np.nan, vmax=np.nan, depth=np.nan))
                continue
            break
        guess = (pos[0] + motion[0], pos[1] + motion[1]) if k else pos
        dist = haversine(guess[0], guess[1], LAT, LON)
        radius = START_KM if k == 0 else SEARCH_KM
        m = np.where(dist <= radius, msl, np.nan)
        if np.all(np.isnan(m)):
            break
        i, j = np.unravel_index(np.nanargmin(m), m.shape)
        # Reject a minimum sitting on the search edge: not a closed centre.
        if dist[i, j] > radius - 30:
            break
        di, dj, pmin = _refine(msl, i, j)
        clat, clon = lat[i] + di * dlat, lon[j] + dj * dlon
        r = haversine(clat, clon, LAT, LON)
        ring = msl[(r >= RING_KM[0]) & (r <= RING_KM[1])]
        depth = float(np.nanmean(ring) - pmin) if ring.size else np.nan
        if not depth >= MIN_DEPTH_HPA:
            break
        near = r <= VMAX_KM
        wspd = np.hypot(ds.u10.isel(time=k).values, ds.v10.isel(time=k).values)
        vmax = float(np.nanmax(wspd[near])) if near.any() else np.nan
        if k:
            motion = (clat - pos[0], clon - pos[1])
        pos = (clat, clon)
        rows.append(dict(lead=lead, lat=clat, lon=clon, pmin=pmin, vmax=vmax, depth=depth))
        if not (lat[1] + 1 < clat < lat[-2] - 1 and lon[1] + 1 < clon < lon[-2] - 1):
            break
    return pd.DataFrame(rows)
