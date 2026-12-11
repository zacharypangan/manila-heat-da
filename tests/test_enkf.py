import numpy as np

from heatda.enkf import hybrid_gain, point_blocks, static_blocks
from heatda.model import distance_km, oi_weights


def _setup():
    tl, tn = [14.6], [121.0]
    ol, on = [14.51, 14.65, 14.49], [121.02, 121.04, 120.91]
    return distance_km(tl, tn, ol, on), distance_km(ol, on, ol, on), (tl, tn, ol, on)


def test_beta0_equals_oi():
    d_to, d_oo, (tl, tn, ol, on) = _setup()
    sig2, ratio = [1.7, 2.3], 0.25
    b_to, b_oo = static_blocks(d_to, d_oo, sig2, 20.0)
    r = np.diag(np.repeat(np.array(sig2) * ratio, 3))
    a = np.zeros((1, 5, 2)), np.zeros((1, 5, 6))
    loc_to, loc_oo = point_blocks(d_to, d_oo, 2, 40.0, True)
    k = hybrid_gain(a[0], a[1], b_to, b_oo, r, loc_to, loc_oo, lam=1.0, beta=0.0)[0]
    w = oi_weights(tl, tn, ol, on, 20.0, ratio)[0]
    assert np.allclose(k[0, :3], w) and np.allclose(k[1, 3:], w)
    assert np.allclose(k[0, 3:], 0) and np.allclose(k[1, :3], 0)


def test_pure_ensemble_scalar_kalman():
    # one point, one var: K = lam*var / (lam*var + r)
    rng = np.random.default_rng(0)
    a = rng.normal(size=(1, 51, 1))
    a -= a.mean(1, keepdims=True)
    var = (a[0, :, 0] ** 2).sum() / 50
    one = np.ones((1, 1))
    k = hybrid_gain(a, a, None, None, 0.5 * one, one, one, lam=2.0, beta=1.0)
    assert np.isclose(k[0, 0, 0], 2 * var / (2 * var + 0.5))
