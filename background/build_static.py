"""Build the 1 km static covariates (land cover, elevation, distance to water).

Usage:
    python background/build_static.py --out data/static/covariates.nc
"""

import argparse
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import xarray as xr  # noqa: E402

from heatda.static import build  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=Path("data/static/covariates.nc"))
    ap.add_argument("--lst-only", action="store_true", help="add the MODIS LST layer to an existing file")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    from heatda.lst import build_lst

    if args.lst_only and args.out.exists():
        with xr.open_dataset(args.out) as old:
            ds = old.load().drop_vars(["lst_day", "lst_anom", "lst_count"], errors="ignore")
    else:
        ds = build()
    ds = ds.merge(build_lst(), compat="override", join="left")
    ds.to_netcdf(args.out)
    logging.info("wrote %s", args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
