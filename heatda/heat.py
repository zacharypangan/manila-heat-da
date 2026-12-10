"""Humidity and heat index formulas.

Heat index follows the US NWS algorithm (Rothfusz regression with the NWS
adjustments), which PAGASA also uses. Inputs and outputs are in degrees C.
"""

from __future__ import annotations

import numpy as np


def relative_humidity(t_c, td_c):
    """Relative humidity (%) from temperature and dew point (deg C), Magnus form
    with the Alduchov and Eskridge (1996) coefficients."""
    t_c = np.asarray(t_c, dtype=float)
    td_c = np.asarray(td_c, dtype=float)
    a, b = 17.625, 243.04
    rh = 100.0 * np.exp(a * td_c / (b + td_c) - a * t_c / (b + t_c))
    return np.clip(rh, 0.0, 100.0)


def heat_index(t_c, rh):
    """NWS heat index (deg C) from air temperature (deg C) and RH (%)."""
    t = np.asarray(t_c, dtype=float) * 9.0 / 5.0 + 32.0
    rh = np.asarray(rh, dtype=float)
    simple = 0.5 * (t + 61.0 + (t - 68.0) * 1.2 + rh * 0.094)
    full = (-42.379 + 2.04901523 * t + 10.14333127 * rh - 0.22475541 * t * rh
            - 6.83783e-3 * t ** 2 - 5.481717e-2 * rh ** 2 + 1.22874e-3 * t ** 2 * rh
            + 8.5282e-4 * t * rh ** 2 - 1.99e-6 * t ** 2 * rh ** 2)
    with np.errstate(invalid="ignore"):
        dry = (rh < 13) & (t >= 80) & (t <= 112)
        full = np.where(dry, full - ((13 - rh) / 4) * np.sqrt(np.clip((17 - np.abs(t - 95.0)) / 17, 0, None)), full)
        humid = (rh > 85) & (t >= 80) & (t <= 87)
        full = np.where(humid, full + ((rh - 85) / 10) * ((87 - t) / 5), full)
    use_full = (simple + t) / 2.0 >= 80.0
    hi_f = np.where(use_full, full, simple)
    return (hi_f - 32.0) * 5.0 / 9.0


def heat_index_from_td(t_c, td_c):
    return heat_index(t_c, relative_humidity(t_c, td_c))


# PAGASA heat index classification (deg C).
PAGASA_LEVELS = [(27, "Caution"), (33, "Extreme Caution"), (42, "Danger"), (52, "Extreme Danger")]
DANGER_C = 42.0
