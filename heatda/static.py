"""Static 1 km covariates for the heat map: land cover, elevation, distance to water.

Sources (both open, read over HTTPS as cloud-optimised GeoTIFFs, no account):
  - ESA WorldCover 10 m 2021 v200 (CC BY 4.0), 3x3 degree tiles
  - Copernicus DEM GLO-30 (free licence), 1x1 degree tiles
Each source is resampled to a 100 m grid, then aggregated to the 0.01 degree
(~1 km) model grid.
"""

from __future__ import annotations

import logging
import math

import numpy as np
import xarray as xr

log = logging.getLogger(__name__)

# Model grid: wide enough that Manila Bay and Laguna de Bay are inside, so
# distance to water is right at the edge of the city.
GRID = dict(lat_min=13.9, lat_max=15.3, lon_min=120.4, lon_max=121.6, res=0.01)
# The map we publish: Metro Manila and a small margin.
MAP_BOX = dict(lat_min=14.30, lat_max=14.90, lon_min=120.85, lon_max=121.20)
FINE = 10  # 100 m cells per 1 km cell

WORLDCOVER = "https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/ESA_WorldCover_10m_2021_v200_{tile}_Map.tif"
DEM = ("https://copernicus-dem-30m.s3.amazonaws.com/Copernicus_DSM_COG_10_{ns}_00_{ew}_00_DEM/"
       "Copernicus_DSM_COG_10_{ns}_00_{ew}_00_DEM.tif")

# WorldCover classes
TREE, SHRUB, GRASS, CROP, BUILT, BARE, SNOW, WATER, WETLAND, MANGROVE, MOSS = 10, 20, 30, 40, 50, 60, 70, 80, 90, 95, 100


def grid_coords(res: float = GRID["res"]):
    n_lat = round((GRID["lat_max"] - GRID["lat_min"]) / res)
    n_lon = round((GRID["lon_max"] - GRID["lon_min"]) / res)
    lat = GRID["lat_max"] - res * (np.arange(n_lat) + 0.5)  # north to south
    lon = GRID["lon_min"] + res * (np.arange(n_lon) + 0.5)
    return lat, lon


def _read_mosaic(urls: list[str], res: float, resampling, dtype, nodata):
    import rasterio
    from rasterio.transform import from_origin
    from rasterio.warp import reproject

    lat, lon = grid_coords(res)
    dst = np.full((lat.size, lon.size), nodata, dtype=dtype)
    transform = from_origin(GRID["lon_min"], GRID["lat_max"], res, res)
    for url in urls:
        try:
            with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif"):
                with rasterio.open("/vsicurl/" + url) as src:
                    reproject(source=rasterio.band(src, 1), destination=dst, dst_transform=transform,
                              dst_crs="EPSG:4326", resampling=resampling, dst_nodata=nodata,
                              init_dest_nodata=False)
            log.info("read %s", url)
        except Exception as exc:  # a tile over open sea may not exist
            log.warning("could not read %s: %s", url, exc)
    return dst


def build() -> xr.Dataset:
    from rasterio.enums import Resampling
    from scipy.ndimage import distance_transform_edt

    fine_res = GRID["res"] / FINE
    wc_tiles = set()
    for la in range(int(GRID["lat_min"] // 3 * 3), int(GRID["lat_max"]) + 1, 3):
        for lo in range(int(GRID["lon_min"] // 3 * 3), int(GRID["lon_max"]) + 1, 3):
            wc_tiles.add(f"N{la:02d}E{lo:03d}")
    wc = _read_mosaic([WORLDCOVER.format(tile=t) for t in sorted(wc_tiles)], fine_res,
                      Resampling.mode, np.uint8, 0)
    dem_urls = [DEM.format(ns=f"N{la:02d}", ew=f"E{lo:03d}")
                for la in range(math.floor(GRID["lat_min"]), math.floor(GRID["lat_max"]) + 1)
                for lo in range(math.floor(GRID["lon_min"]), math.floor(GRID["lon_max"]) + 1)]
    dem = _read_mosaic(dem_urls, fine_res, Resampling.average, np.float32, np.nan)
    # Missing WorldCover (open sea outside tiles) counts as water; missing DEM as sea level.
    wc = np.where(wc == 0, WATER, wc)
    dem = np.where(np.isnan(dem) | (wc == WATER), 0.0, dem)

    def frac(mask):
        n_lat, n_lon = mask.shape[0] // FINE, mask.shape[1] // FINE
        return mask[: n_lat * FINE, : n_lon * FINE].reshape(n_lat, FINE, n_lon, FINE).mean(axis=(1, 3))

    water = frac(wc == WATER)
    built = frac(wc == BUILT)
    green = frac(np.isin(wc, [TREE, SHRUB, GRASS, CROP, WETLAND, MANGROVE]))
    elev = frac(dem)
    # Distance (km) from each 100 m cell to open water (large water bodies only:
    # 1 km cells at least half water), then averaged to 1 km.
    big_water = np.kron(water >= 0.5, np.ones((FINE, FINE), dtype=bool))
    km_per_cell = fine_res * 111.0
    dist = frac(distance_transform_edt(~big_water) * km_per_cell)

    lat, lon = grid_coords()
    ds = xr.Dataset(
        {
            "water_frac": (("latitude", "longitude"), water.astype("float32")),
            "built_frac": (("latitude", "longitude"), built.astype("float32")),
            "green_frac": (("latitude", "longitude"), green.astype("float32")),
            "elevation": (("latitude", "longitude"), elev.astype("float32")),
            "dist_water_km": (("latitude", "longitude"), dist.astype("float32")),
        },
        coords={"latitude": lat, "longitude": lon},
        attrs={"sources": "ESA WorldCover 2021 v200 (CC BY 4.0); Copernicus DEM GLO-30"},
    )
    for v in ds.data_vars:
        log.info("%s: min %.2f mean %.2f max %.2f", v, float(ds[v].min()), float(ds[v].mean()), float(ds[v].max()))
    return ds


COVARIATES = ["built_frac", "green_frac", "elevation", "log_dist_water"]


def at_points(static: xr.Dataset, lat, lon) -> dict:
    """Covariates at points (nearest 1 km cell) as a dict of arrays."""
    pts = static.sel(latitude=xr.DataArray(np.asarray(lat, float), dims="p"),
                     longitude=xr.DataArray(np.asarray(lon, float), dims="p"), method="nearest")
    out = {v: pts[v].to_numpy() for v in static.data_vars}
    out["log_dist_water"] = np.log1p(out["dist_water_km"])
    return out
