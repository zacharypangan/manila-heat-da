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
import re
import logging
import sys
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests

URLS = {
    "heat_index_page.html": "https://www.pagasa.dost.gov.ph/weather/heat-index",
}
# PDFs and images linked from the heat index page are saved too, so a moved
# file is followed automatically (the old fixed summary PDF URL went 404 in Dec 2026).
LINK_RE = re.compile(r'''(?:href|src)=["\']([^"\']*heat[^"\']*\.(?:pdf|png|jpe?g))["\']''', re.I)

log = logging.getLogger("archive_pagasa")


def save(out: Path, day_dir: Path, now: dt.datetime, name: str, content: bytes) -> None:
    digest = hashlib.sha256(content).hexdigest()[:12]
    stem, _, ext = name.rpartition(".")
    # Skip if identical content was saved before.
    if any(digest in p.name for p in out.rglob(f"{stem}_*.{ext}")):
        log.info("%s unchanged since last save", name)
        return
    target = day_dir / f"{stem}_{now:%Y%m%dT%H%M}Z_{digest}.{ext}"
    target.write_bytes(content)
    log.info("saved %s (%d KB)", target, len(content) // 1024)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=Path(__file__).resolve().parent.parent / "data" / "pagasa")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    now = dt.datetime.now(dt.timezone.utc)
    day_dir = args.out / f"{now:%Y}" / f"{now:%m}"
    day_dir.mkdir(parents=True, exist_ok=True)
    failures = 0
    queue = list(URLS.items())
    seen = set()
    while queue:
        name, url = queue.pop(0)
        if url in seen:
            continue
        seen.add(url)
        try:
            r = requests.get(url, timeout=60, headers={"User-Agent": "heat-poc-archiver/0.1"})
            r.raise_for_status()
        except Exception as exc:
            if name in URLS:
                log.error("%s: %s", url, exc)
                failures += 1
            else:
                # Linked products (e.g. forecast maps) are not served outside the hot season.
                log.warning("linked file not available: %s (%s)", url, exc)
            continue
        if name.endswith(".html"):
            for link in sorted(set(LINK_RE.findall(r.text))):
                full = urljoin(url, link)
                queue.append((Path(urlparse(full).path).name, full))
        save(args.out, day_dir, now, name, r.content)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
