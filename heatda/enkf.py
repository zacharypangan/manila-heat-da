"""Ensemble-based assimilation (stage 5): EnKF-style gain from the IFS ensemble.

The optimal interpolation (OI) in heatda.model uses one fixed error pattern:
background errors correlate as exp(-r / L) and every day gets the same
weights. Here the background error covariance comes from the 51 IFS ENS
members instead, so it changes with the weather of the day:

    P = beta * lambda * (A A^T / (K - 1)) o rho  +  (1 - beta) * B_static

A      member anomalies (member minus ensemble mean) at the points involved
lambda variance inflation (2 m ensembles are under-spread near the ground)
rho    localisation: exp(-r / L_loc) between points; cross terms between T and
       dew point kept only in the multivariate version
B_static  the OI covariance, sigma_b^2 exp(-r / L), no T-Td cross terms
beta   1 = pure ensemble (EnKF gain), 0 = OI, in between = hybrid

The gain K = P_to (P_oo + R)^-1 maps innovations (observed minus background)
at the observed points o to increments at the target points t. This is the
mean update of an EnKF / ETKF; only the mean is used, so no perturbed
observations are needed. The same function gives a time gain for cycling when
"points" are lead times at one station.
"""

from __future__ import annotations

import numpy as np


def ens_cov(a_t: np.ndarray, a_o: np.ndarray) -> np.ndarray:
    """Sample covariance per case: a_t (n, K, mt), a_o (n, K, mo) -> (n, mt, mo)."""
    k = a_t.shape[1]
    return np.einsum("nkt,nko->nto", a_t, a_o) / (k - 1)


def hybrid_gain(a_t, a_o, b_to, b_oo, r_oo, loc_to, loc_oo, lam: float, beta: float) -> np.ndarray:
    """Gain (n, mt, mo) from ensemble anomalies plus a static covariance.

    a_t, a_o: anomalies (n, K, mt) / (n, K, mo).
    b_to, b_oo: static covariances (mt, mo) / (mo, mo), or None if beta == 1.
    r_oo: observation error covariance (mo, mo).
    loc_to, loc_oo: localisation (mt, mo) / (mo, mo), multiplied element-wise.
    """
    p_to = beta * lam * ens_cov(a_t, a_o) * loc_to
    p_oo = beta * lam * ens_cov(a_o, a_o) * loc_oo
    if beta < 1:
        p_to = p_to + (1 - beta) * b_to
        p_oo = p_oo + (1 - beta) * b_oo
    s = p_oo + r_oo
    # K = P_to S^-1, batched; S is symmetric so solve S X = P_to^T and transpose
    return np.linalg.solve(s, np.swapaxes(p_to, 1, 2)).swapaxes(1, 2)


def point_blocks(dist_to: np.ndarray, dist_oo: np.ndarray, n_var: int, length_km: float,
                 multivariate: bool, cross: float = 1.0) -> tuple[np.ndarray, np.ndarray]:
    """Correlation blocks for n_var variables stacked variable-major
    (all points of var 0, then var 1): exp(-r / L) within a variable, times
    `cross` between variables if multivariate, else 0."""
    c_to, c_oo = np.exp(-dist_to / length_km), np.exp(-dist_oo / length_km)
    v = np.full((n_var, n_var), cross if multivariate else 0.0)
    np.fill_diagonal(v, 1.0)
    return np.kron(v, c_to), np.kron(v, c_oo)


def static_blocks(dist_to, dist_oo, sigma2: list[float], length_km: float):
    """OI covariance: sigma_v^2 exp(-r / L) per variable, no cross-variable terms."""
    c_to, c_oo = np.exp(-dist_to / length_km), np.exp(-dist_oo / length_km)
    d = np.diag(sigma2)
    return np.kron(d, c_to), np.kron(d, c_oo)
