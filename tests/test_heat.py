import numpy as np

from heatda.heat import heat_index, heat_index_from_td, relative_humidity


def f2c(f):
    return (f - 32) * 5 / 9


def test_nws_table_values():
    # NWS heat index chart: 90 F at 60% -> 100 F; 96 F at 65% -> 121 F; 80 F at 40% -> 80 F
    assert abs(heat_index(f2c(90), 60) - f2c(100)) < 0.6
    assert abs(heat_index(f2c(96), 65) - f2c(121)) < 0.8
    assert abs(heat_index(f2c(80), 40) - f2c(80)) < 0.8


def test_rh_saturation_and_dry():
    assert abs(relative_humidity(30, 30) - 100) < 1e-6
    assert relative_humidity(35, 20) < 50


def test_vectorised():
    out = heat_index_from_td(np.array([30.0, 34.0]), np.array([25.0, 26.0]))
    assert out.shape == (2,) and np.all(out > np.array([30.0, 34.0]))
