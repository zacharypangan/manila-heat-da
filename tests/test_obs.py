from datetime import datetime, timezone

import numpy as np
import pandas as pd
import pytest

from obs import aprs
from obs.archive_obs import parse_findu_raw, parse_pagasa_aws

RAW = (
    "<body>\nFW9028&gt;APN000,TCPXX*,qAX,CWOP-6:@141832z1426.42N/12102.39E_105/002g006t080r000p000P000b10130h83L000eMB55 <br>\n"
    "FW0027&gt;APRS,TCPXX*,qAX,CWOP-3:@301826z1429.12N/12100.59E_108/000g000t078r000p000P000h00b10144L000WeatherCat <br>\n"
    "garbage line <br>\n</body>"
)


def test_aprs_packet():
    ref = datetime(2026, 12, 15, 18, 30, tzinfo=timezone.utc)
    df = parse_findu_raw(RAW, ref)
    assert len(df) == 2
    a = df.iloc[0]
    assert a.station_id == "CWOP:FW9028"
    assert a.time == datetime(2026, 12, 14, 18, 32, tzinfo=timezone.utc)
    assert a.lat == pytest.approx(14 + 26.42 / 60, abs=1e-4)
    assert a.lon == pytest.approx(121 + 2.39 / 60, abs=1e-4)
    assert a.t2m == pytest.approx(26.67, abs=0.01)
    assert a.rh == 83 and a.pres_hpa == pytest.approx(1013.0)
    assert 23 < a.td2m < 24
    b = df.iloc[1]
    # Day 30 is after the 15th, so it belongs to the previous month; h00 = 100 %.
    assert b.time == datetime(2026, 11, 30, 18, 26, tzinfo=timezone.utc)
    assert b.rh == 100 and b.td2m == pytest.approx(b.t2m, abs=0.05)


def test_aprs_missing_temperature():
    ref = datetime(2026, 12, 15, 18, 30, tzinfo=timezone.utc)
    r = aprs.parse("X1>APRS,qAX:@151800z1429.12N/12100.59E_.../...g...t...h50b10144", ref)
    assert r is not None and np.isnan(r["t2m"]) and np.isnan(r["td2m"])


def test_pagasa_table():
    now = pd.Timestamp.now(tz="Asia/Manila").floor("10min")
    stamp = now.strftime("%B ") + str(now.day) + now.strftime(", %Y, ") + str(int(now.strftime("%I"))) + now.strftime(":%M ") + now.strftime("%p").lower()
    html = f"""<table class="table"><thead><tr><th>Site ID</th><th>Site Name</th><th>Temperature</th><th>Humidity</th>
    <th>Wind Speed</th><th>Wind Direction</th><th>Precipitation</th><th>Pressure</th><th>Solar Radiation</th><th>Last Updated</th></tr></thead>
    <tbody><tr><td>98</td><td>Science Garden, Quezon City</td><td>24 °C</td><td>90 %</td><td>0 km/hr</td><td>N</td><td>0 mm/hr</td><td>1008.9</td><td>0</td><td>{stamp}</td></tr>
    <tr><td>5003</td><td>Romblon</td><td>-- °C</td><td>-- %</td><td>--</td><td>--</td><td>0 mm/hr</td><td>993.9</td><td>0</td><td>{stamp}</td></tr>
    <tr><td>5001</td><td>San Jose</td><td>29 °C</td><td>65 %</td><td>7.2 km/hr</td><td>ENE</td><td>0 mm/hr</td><td>1014.4</td><td>126.7</td><td>December 1, 2020, 7:20 am</td></tr>
    </tbody></table>"""
    df = parse_pagasa_aws(html)
    assert list(df.station_id) == ["PAGASA_AWS:98", "PAGASA_AWS:5003"]  # stale 5001 dropped
    sg = df.iloc[0]
    assert sg.t2m == 24 and sg.rh == 90 and 22 < sg.td2m < 23
    assert sg.time == now.tz_convert("UTC")
    assert np.isnan(df.iloc[1].t2m)


def test_madis_read_box(tmp_path):
    netCDF4 = pytest.importorskip("netCDF4")
    from obs.fetch_madis import read_box, tidy

    p = tmp_path / "m.nc"
    with netCDF4.Dataset(p, "w", format="NETCDF3_CLASSIC") as nc:
        nc.createDimension("recNum", 3)
        nc.createDimension("maxStaIdLen", 8)
        nc.createDimension("maxProvLen", 11)
        sid = nc.createVariable("stationId", "S1", ("recNum", "maxStaIdLen"))
        sid[:] = netCDF4.stringtochar(np.array(["FW9028", "FW0027", "KXYZ"], "S8"))
        pv = nc.createVariable("dataProvider", "S1", ("recNum", "maxProvLen"))
        pv[:] = netCDF4.stringtochar(np.array(["APRSWXNET"] * 3, "S11"))
        for name, vals in {"latitude": [14.44, 14.487, 40.0], "longitude": [121.04, 121.01, -90.0],
                           "elevation": [10, 12, 200], "observationTime": [1744696800, 1744697100, 1744696800],
                           "temperature": [305.15, 306.15, 290.0], "dewpoint": [297.15, 299.15, 280.0],
                           "relHumidity": [60, 66, 50]}.items():
            v = nc.createVariable(name, "f8", ("recNum",))
            v[:] = vals
        # MADIS stores DD flags as one char per record.
        for name, flags in {"temperatureDD": ["V", "X", "V"], "dewpointDD": ["S", "V", "V"]}.items():
            v = nc.createVariable(name, "S1", ("recNum",))
            v[:] = np.array(flags, "S1")
    df = read_box(p)
    assert sorted(df.madis_id) == ["FW0027", "FW9028"]
    t = tidy(df).set_index("madis_id")
    assert t.loc["FW9028", "t2m"] == pytest.approx(32.0)
    assert np.isnan(t.loc["FW0027", "t2m"])  # failed QC (X)
    assert t.loc["FW0027", "td2m"] == pytest.approx(26.0)
    assert t.loc["FW9028", "station_id"] == "MADIS:APRSWXNET:FW9028"


def test_live_citizen_helpers(tmp_path):
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "live"))
    import run_live

    assert run_live.madis_id("CWOP:FW0027") == "MADIS:APRSWXNET:F0027"
    assert run_live.madis_id("CWOP:GW6113") == "MADIS:APRSWXNET:G6113"
    now = pd.Timestamp("2026-12-17 06:05", tz="UTC")
    pd.DataFrame({"station_id": ["CWOP:FW0027", "CWOP:FW0027", "CWOP:EW0758"],
                  "time": [now, now - pd.Timedelta(days=2), now], "lat": [14.487, 14.487, 14.65],
                  "lon": [121.017, 121.017, 120.978], "t2m": [33.0, 30.0, 34.0], "td2m": [26.0, 25.0, 50.0],
                  "rh": [70, 70, 70]}).to_parquet(tmp_path / "cwop_202612.parquet")
    cit = run_live.load_citizens(tmp_path, now - pd.Timedelta(hours=1))
    assert list(cit.station) == ["MADIS:APRSWXNET:F0027", "MADIS:APRSWXNET:E0758"]
    assert np.isnan(cit.td2m.iloc[1])  # impossible dew point dropped
    near = cit.assign(hour=6)
    off = {"MADIS:APRSWXNET:F0027|t2m|6": -1.0, "MADIS:APRSWXNET:F0027|td2m|6": 1.5}
    nb = run_live.correct_citizens(near, off, "nb")
    assert nb.t2m.iloc[0] == 34.0 and nb.td2m.iloc[0] == 24.5
    assert np.isnan(nb.t2m.iloc[1])  # no offset fitted -> not used
    half = run_live.correct_citizens(near, off, "nb50")
    assert half.t2m.iloc[0] == 33.5
    raw = run_live.correct_citizens(near, off, "raw")
    assert raw.t2m.iloc[1] == 34.0
