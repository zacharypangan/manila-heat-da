"""Save PAGASA's public heat index products once a day.

These are the forecasts the POC must beat at NAIA and Science Garden. PAGASA
does not keep an archive of past issues online, so we save a dated copy.
URLs are a best guess from December 2026; check the log after the first run
and edit URLS if PAGASA moves them.

Usage:
    python archive_pagasa.py --out ../data/pagasa
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import logging
import sys
from pathlib import Path

import requests

URLS = {
    "heat_index_summary.pdf": "https://pubfiles.pagasa.dost.gov.ph/tamss/weather/heat_index_summary.pdf",
    "heat_index_page.html": "https://www.pagasa.dost.gov.ph/weather/heat-index",
}

log = logging.getLogger("archive_pagasa")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=Path(__file__).resolve().parent.parent / "data" / "pagasa")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    now = dt.datetime.now(dt.timezone.utc)
    day_dir = args.out / f"{now:%Y}" / f"{now:%m}"
    day_dir.mkdir(parents=True, exist_ok=True)
    failures = 0
    for name, url in URLS.items():
        try:
            r = requests.get(url, timeout=60, headers={"User-Agent": "heat-poc-archiver/0.1"})
            r.raise_for_status()
        except Exception as exc:
            log.error("%s: %s", url, exc)
            failures += 1
            continue
        digest = hashlib.sha256(r.content).hexdigest()[:12]
        stem, ext = name.rsplit(".", 1)
        # Skip if today's content is identical to an earlier saved copy.
        if any(digest in p.name for p in args.out.rglob(f"{stem}_*.{ext}")):
            log.info("%s unchanged since last save", name)
            continue
        target = day_dir / f"{stem}_{now:%Y%m%dT%H%M}Z_{digest}.{ext}"
        target.write_bytes(r.content)
        log.info("saved %s (%d KB)", target, len(r.content) // 1024)
    return 1 if failures == len(URLS) else 0


if __name__ == "__main__":
    sys.exit(main())
