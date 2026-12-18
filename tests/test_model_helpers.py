"""Small checks of heatda.model helpers that the live map relies on."""

import numpy as np
import pandas as pd

from heatda.model import add_time_features, analyse, oi_weights

LAT, LON = [14.50, 14.60], [121.00, 121.02]


def test_oi_scalar_ratio_equals_per_obs_ratio():
    w1 = oi_weights([14.55], [121.01], LAT, LON, length_km=20, ratio=0.25)
    w2 = oi_weights([14.55], [121.01], LAT, LON, length_km=20, ratio=np.array([0.25, 0.25]))
    assert np.allclose(w1, w2)


def test_oi_larger_obs_error_gets_less_weight():
    # Target midway between two stations; the second has a 4x larger error ratio
    # (as citizen stations do in live/run_live.py), so it must get less weight.
    w = oi_weights([14.55], [121.01], LAT, LON, length_km=20, ratio=np.array([0.25, 1.0]))
    assert w[0, 0] > w[0, 1] > 0
    same = oi_weights([14.55], [121.01], LAT, LON, length_km=20, ratio=0.25)
    assert w[0, 1] < same[0, 1]


def test_analyse_caps_dew_point_at_temperature():
    w = np.eye(2)
    t, td, hi = analyse(np.array([30.0, 30.0]), np.array([25.0, 29.0]),
                        np.array([0.0, -2.0]), np.array([0.0, 1.0]), w)
    assert t.tolist() == [30.0, 28.0]
    assert td.tolist() == [25.0, 28.0]  # 29 + 1 = 30 > T = 28, capped
    assert np.all(np.isfinite(hi)) and hi[1] > t[1]


def test_add_time_features():
    df = pd.DataFrame({"t2m": [30.0], "td2m": [30.0],
                       "valid_time": pd.to_datetime(["2026-05-25 06:00"], utc=True)})
    out = add_time_features(df)
    assert out.hour.iloc[0] == 6 and out.doy.iloc[0] == 145
    assert abs(out.rh.iloc[0] - 100.0) < 1e-9
    assert "rh" not in df  # input left unchanged
