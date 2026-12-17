"""Background model (stage 2) and optimal interpolation (stage 3).

Background: forecast + a time correction (gradient boosting on forecast T, Td,
RH, hour, lead, day of year) + a place correction (ridge regression on the
1 km covariates, allowed to change through the day). T and dew point are
corrected separately; heat index comes from the corrected pair.

Analysis: optimal interpolation of station innovations (observed minus
background) with an exponential correlation of length L_km and an
observation-to-background error variance ratio.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import Ridge

from heatda.heat import heat_index_from_td, relative_humidity
from heatda.static import COVARIATES

TIME_FEATURES = ["t2m", "td2m", "rh", "hour", "lead_h", "doy"]
VARS = ["t2m", "td2m"]


def add_time_features(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["rh"] = relative_humidity(df.t2m, df.td2m)
    df["hour"] = df.valid_time.dt.hour
    df["doy"] = df.valid_time.dt.day_of_year
    return df


PLACE_MODES = {
    # 12 free terms: land cover, elevation, distance to water, x time of day
    "covariates": COVARIATES,
    # 3 terms: one satellite surface-temperature anomaly slope, x time of day
    "lst": ["lst_anom"],
}
# Fixed physical prior: daytime 2 m air temperature anomaly ~ 0.3 x surface
# temperature anomaly (a typical urban value; a guess to test), zero at night.
LST_PRIOR_SLOPE = 0.3


def _place_design(df: pd.DataFrame, mode: str) -> np.ndarray:
    h = 2 * np.pi * df["hour"].to_numpy(float) / 24.0
    basis = [np.ones_like(h), np.sin(h), np.cos(h)]
    cols = [df[c].to_numpy(float) * b for c in PLACE_MODES[mode] for b in basis]
    return np.column_stack(cols)


def _lst_prior(df: pd.DataFrame, var: str) -> np.ndarray:
    if var != "t2m":
        return np.zeros(len(df))
    day = df["hour"].isin([3, 6, 9]).to_numpy()  # 11:00-17:00 PHT
    return LST_PRIOR_SLOPE * df["lst_anom"].to_numpy(float) * day


class BackgroundModel:
    def __init__(self, use_place: bool | str = False, alpha_per_sample: float = 1.0):
        # use_place: False, "covariates", "lst" (fitted slope) or "lst_prior" (fixed slope)
        if use_place is True:
            use_place = "covariates"
        self.use_place = use_place
        # Ridge penalty grows with the sample count: with only a handful of
        # stations, the place term must stay small or it extrapolates wildly
        # (a weak penalty gave 10-14 C errors at held-out stations, Dec 2026).
        self.alpha_per_sample = alpha_per_sample
        self.time_models: dict = {}
        self.place_models: dict = {}
        self.scale: dict = {}
        self.ranges: dict = {}

    def fit(self, df: pd.DataFrame) -> "BackgroundModel":
        if self.use_place in PLACE_MODES:
            self.ranges = {c: (float(df[c].min()), float(df[c].max())) for c in PLACE_MODES[self.use_place]}
        for var in VARS:
            d = df.dropna(subset=[var, f"{var}_obs"])
            err = (d[f"{var}_obs"] - d[var]).to_numpy()
            gbm = HistGradientBoostingRegressor(max_iter=300, learning_rate=0.05, max_leaf_nodes=15,
                                                min_samples_leaf=40, l2_regularization=1.0, random_state=0)
            gbm.fit(d[TIME_FEATURES], err)
            self.time_models[var] = gbm
            if self.use_place in PLACE_MODES:
                resid = err - gbm.predict(d[TIME_FEATURES])
                x = _place_design(d, self.use_place)
                mu, sd = x.mean(0), x.std(0) + 1e-6
                self.scale[var] = (mu, sd)
                self.place_models[var] = Ridge(alpha=self.alpha_per_sample * len(x)).fit((x - mu) / sd, resid)
        return self

    def predict(self, df: pd.DataFrame, clip: bool = False) -> pd.DataFrame:
        """clip=True holds the place covariates inside the range seen at the
        training stations, so the map never extrapolates the place term (used
        live; the held-out-station tests run without it)."""
        out = df.copy()
        if clip and self.use_place in PLACE_MODES:
            df = df.copy()
            for c, (lo, hi) in getattr(self, "ranges", {}).items():
                df[c] = df[c].clip(lo, hi)
        for var in VARS:
            corr = self.time_models[var].predict(df[TIME_FEATURES])
            if self.use_place in PLACE_MODES:
                mu, sd = self.scale[var]
                corr = corr + self.place_models[var].predict((_place_design(df, self.use_place) - mu) / sd)
            elif self.use_place == "lst_prior":
                corr = corr + _lst_prior(df, var)
            out[f"{var}_bg"] = df[var].to_numpy() + corr
        out["td2m_bg"] = np.minimum(out.td2m_bg, out.t2m_bg)
        out["hi_bg"] = heat_index_from_td(out.t2m_bg, out.td2m_bg)
        return out


def distance_km(lat1, lon1, lat2, lon2) -> np.ndarray:
    """Pairwise distances (km) between two sets of points (equirectangular; fine at city scale)."""
    lat1, lon1 = np.asarray(lat1, float)[:, None], np.asarray(lon1, float)[:, None]
    lat2, lon2 = np.asarray(lat2, float)[None, :], np.asarray(lon2, float)[None, :]
    k = 111.2
    dx = (lon1 - lon2) * k * np.cos(np.deg2rad((lat1 + lat2) / 2))
    dy = (lat1 - lat2) * k
    return np.hypot(dx, dy)


def oi_weights(target_lat, target_lon, obs_lat, obs_lon, length_km: float, ratio: float) -> np.ndarray:
    """OI gain matrix W (n_target x n_obs): increment = W @ innovations.

    B correlation is exp(-r / L); ratio = sigma_o^2 / sigma_b^2 (R = ratio * I in
    correlation units). ratio may be one number or one per observation (e.g.
    citizen stations get a larger observation error than official ones).
    """
    c_to = np.exp(-distance_km(target_lat, target_lon, obs_lat, obs_lon) / length_km)
    c_oo = np.exp(-distance_km(obs_lat, obs_lon, obs_lat, obs_lon) / length_km)
    r = np.broadcast_to(np.asarray(ratio, float), (len(c_oo),))
    return c_to @ np.linalg.inv(c_oo + np.diag(r))


def analyse(bg_t, bg_td, innov_t, innov_td, weights):
    """Apply OI increments to background T and Td (arrays over targets); returns T, Td, HI."""
    t = bg_t + weights @ innov_t
    td = np.minimum(bg_td + weights @ innov_td, t)
    return t, td, heat_index_from_td(t, td)
