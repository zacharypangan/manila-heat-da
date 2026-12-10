import numpy as np

from heatda.model import distance_km, oi_weights


def test_distance():
    d = distance_km([14.5], [121.0], [14.6], [121.0])
    assert abs(d[0, 0] - 11.12) < 0.05


def test_oi_weights_limits():
    # At an observation point with tiny obs error, the weight on that obs -> ~1
    w = oi_weights([14.5], [121.0], [14.5, 14.7], [121.0, 121.0], length_km=10, ratio=1e-6)
    assert abs(w[0, 0] - 1) < 1e-3 and abs(w[0, 1]) < 1e-3
    # Far away, weights -> 0
    w = oi_weights([16.0], [121.0], [14.5], [121.0], length_km=10, ratio=0.5)
    assert abs(w).max() < 1e-6
