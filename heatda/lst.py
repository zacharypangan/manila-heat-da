"""Hot-season daytime land surface temperature (LST) pattern at 1 km.

Source: MODIS Aqua MYD21A2 v061 8-day LST (overpass about 13:30 local time,
close to the 14:00 PHT heat index peak), read from the Microsoft Planetary
Computer STAC catalogue (collection modis-21A2-061, anonymous access with
URL signing). March-May composites are averaged over the years given.

Outputs added to the static covariates:
  lst_day     mean hot-season daytime LST (deg C)
  lst_anom    LST minus its ~25 km smoothed field over land (K): the
              city-scale hot/cool pattern a 0.25 deg forecast cannot see
"""

from __future__ import annotations

import logging

import numpy as np
import xarray as xr

from heatda.static import GRID, grid_coords

log = logging.getLogger(__name__)
STAC = "https://planetarycomputer.microsoft.com/api/stac/v1"
COLLECTION = "modis-21A2-061"
SCALE = 0.02  # K per count
SMOOTH_SIGMA_CELLS = 12  # ~12 km Gaussian sigma, i.e. the ~25 km forecast scale


def build_lst(years=range(2016, 2027)) -> xr.Dataset:
    import planetary_computer
    import pystac_client
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.transform import from_origin
    from rasterio.warp import reproject
    from scipy.ndimage import gaussian_filter

    cat = pystac_client.Client.open(STAC, modifier=planetary_computer.sign_inplace)
    bbox = [GRID["lon_min"], GRID["lat_min"], GRID["lon_max"], GRID["lat_max"]]
    lat, lon = grid_coords()
    transform = from_origin(GRID["lon_min"], GRID["lat_max"], GRID["res"], GRID["res"])
    total = np.zeros((lat.size, lon.size))
    count = np.zeros((lat.size, lon.size))
    n_items = 0
    for year in years:
        search = cat.search(collections=[COLLECTION], bbox=bbox, datetime=f"{year}-03-01/{year}-05-31",
                            query={"platform": {"eq": "aqua"}})
        for item in search.items():
            href = item.assets["LST_Day_1KM"].href
            dst = np.zeros((lat.size, lon.size), dtype=np.float32)
            try:
                with rasterio.open(href) as src:
                    reproject(source=rasterio.band(src, 1), destination=dst, dst_transform=transform,
                              dst_crs="EPSG:4326", resampling=Resampling.nearest, src_nodata=0, dst_nodata=0)
            except Exception as exc:
                log.warning("skip %s: %s", item.id, exc)
                continue
            ok = dst > 0
            total[ok] += dst[ok] * SCALE - 273.15
            count[ok] += 1
            n_items += 1
        log.info("LST %d: %d composites so far", year, n_items)
    with np.errstate(invalid="ignore"):
        lst = np.where(count >= 5, total / np.maximum(count, 1), np.nan)
    land = np.isfinite(lst)
    filled = np.where(land, lst, 0.0)
    smooth = gaussian_filter(filled, SMOOTH_SIGMA_CELLS) / np.maximum(gaussian_filter(land.astype(float), SMOOTH_SIGMA_CELLS), 1e-6)
    anom = np.where(land, lst - smooth, np.nan)
    # Coastal cells MODIS treats as water (e.g. Sangley Point) take the nearest
    # land value within 3 km; open water gets 0.
    from scipy.ndimage import distance_transform_edt
    dist, (iy, ix) = distance_transform_edt(~land, return_indices=True)
    near = anom[iy, ix]
    anom = np.where(land, anom, np.where(dist <= 3, near, 0.0))
    log.info("LST from %d composites; land cells %d; anomaly range %.1f to %.1f K",
             n_items, int(land.sum()), float(np.nanmin(anom)), float(np.nanmax(anom)))
    return xr.Dataset(
        {"lst_day": (("latitude", "longitude"), lst.astype("float32")),
         "lst_anom": (("latitude", "longitude"), anom.astype("float32")),
         "lst_count": (("latitude", "longitude"), count.astype("int16"))},
        coords={"latitude": lat, "longitude": lon},
        attrs={"lst_source": f"MODIS Aqua MYD21A2 v061 via Planetary Computer, Mar-May {min(years)}-{max(years)}"},
    )
