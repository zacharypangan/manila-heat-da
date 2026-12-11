import numpy as np
import pandas as pd
import xarray as xr

from typhoon.besttrack import in_par
from typhoon.tracker import haversine, track


def synthetic(path_lat, path_lon, depth=20.0):
    lat = np.arange(0, 45.01, 0.25)
    lon = np.arange(100, 170.01, 0.25)
    LAT, LON = np.meshgrid(lat, lon, indexing="ij")
    msl, u, v = [], [], []
    for la, lo in zip(path_lat, path_lon):
        r = haversine(la, lo, LAT, LON)
        msl.append(1010 - depth * np.exp(-((r / 200.0) ** 2)))
        u.append(20 * np.exp(-((r - 100) / 80.0) ** 2))
        v.append(np.zeros_like(r))
    t = pd.date_range("2026-09-01", periods=len(path_lat), freq="6h")
    return xr.Dataset(
        {"msl": (("time", "latitude", "longitude"), np.array(msl)),
         "u10": (("time", "latitude", "longitude"), np.array(u)),
         "v10": (("time", "latitude", "longitude"), np.array(v))},
        coords={"time": t, "latitude": lat, "longitude": lon},
    )


def test_tracker_follows_moving_low():
    lats = np.linspace(12, 20, 11)
    lons = np.linspace(135, 122, 11)
    tr = track(synthetic(lats, lons), lats[0] + 0.5, lons[0] - 0.5)
    assert len(tr) == 11
    err = haversine(tr.lat.values, tr.lon.values, lats, lons)
    assert err.max() < 20
    assert abs(tr.pmin.iloc[5] - 990) < 1


def test_tracker_stops_when_low_fills():
    lats, lons = np.full(8, 15.0), np.full(8, 130.0)
    ds = synthetic(lats, lons)
    ds["msl"][4:] = 1010.0
    assert len(track(ds, 15, 130)) == 4


def test_par():
    assert in_par([125, 140, 118, 118], [12, 12, 10, 20]).tolist() == [True, False, True, False]
