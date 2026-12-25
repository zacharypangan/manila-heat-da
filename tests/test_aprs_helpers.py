from datetime import datetime, timezone

import numpy as np
import pytest

from heatda.heat import relative_humidity
from obs import aprs


def test_resolve_day_year_rollover():
    # A packet stamped day 31 seen on 2 January belongs to 31 December.
    ref = datetime(2027, 1, 2, 0, 5, tzinfo=timezone.utc)
    assert aprs._resolve_day(31, 23, 50, ref) == datetime(2026, 12, 31, 23, 50, tzinfo=timezone.utc)


def test_resolve_day_skips_short_month():
    # Day 30 seen on 1 March: February has no 30th, so it is 30 January.
    ref = datetime(2027, 3, 1, 0, 0, tzinfo=timezone.utc)
    assert aprs._resolve_day(30, 12, 0, ref) == datetime(2027, 1, 30, 12, 0, tzinfo=timezone.utc)


def test_resolve_day_allows_small_clock_skew():
    ref = datetime(2026, 12, 15, 18, 30, tzinfo=timezone.utc)
    assert aprs._resolve_day(15, 18, 35, ref) == datetime(2026, 12, 15, 18, 35, tzinfo=timezone.utc)


@pytest.mark.parametrize("t,rh", [(30.0, 70.0), (25.0, 95.0), (35.0, 40.0)])
def test_dewpoint_inverts_relative_humidity(t, rh):
    td = aprs.dewpoint_c(t, rh)
    assert float(relative_humidity(t, td)) == pytest.approx(rh, abs=1e-6)


@pytest.mark.parametrize("t,rh", [(30.0, 0.0), (np.nan, 50.0), (30.0, np.nan)])
def test_dewpoint_invalid_inputs(t, rh):
    assert np.isnan(aprs.dewpoint_c(t, rh))
