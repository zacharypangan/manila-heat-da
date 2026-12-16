import math
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "live"))
import run_live  # noqa: E402
from run_live import parse_synop, reports_near  # noqa: E402

# Sangley Point (WMO 98428) reports as served by OGIMET's getsynop
MAY25_06Z = "AAXX 25061 98428 42460 73203 10360 20266 30073 40077 57022 81108 333 81818 87280=="


def test_sangley_report():
    assert parse_synop(MAY25_06Z) == (36.0, 26.6)  # 14:00 PHT, 25 May 2026
    # day 22 at 21 UTC: YYGGi 22211 is a date, not a section marker
    assert parse_synop("AAXX 22211 98428 43459 23402 10271 20235 30140=") == (27.1, 23.5)


def test_wind_group_is_not_a_temperature():
    # 15 Dec 2026 15 UTC: Nddff 10000 (calm, 1 okta of cloud) comes before 1snTTT
    rep = "AAXX 15151 98428 43459 10000 10271 20235 30140 40144 58001 81100 333 81818=="
    assert parse_synop(rep) == (27.1, 23.5)


def test_section_3_extremes_are_not_read():
    # 13 May 2026 12 UTC: no section 1; 10348 after 333 is the day's maximum
    assert all(math.isnan(v) for v in parse_synop("AAXX 13121 98428 333 10348 59014 81818=="))
    assert all(math.isnan(v) for v in parse_synop("AAXX 13121 98428 333 10348 20255 59014=="))
    # temperature missing in section 1; after 333 come the maximum and the minimum
    t, td = parse_synop("AAXX 15121 98428 43459 23402 1//// 20229 30141 333 10322 20255 58008==")
    assert math.isnan(t) and td == 22.9


def test_signs_strong_wind_nil_and_humidity():
    assert parse_synop("AAXX 01001 12345 41560 83299 00105 11025 21050 39950=") == (-2.5, -5.0)
    assert all(math.isnan(v) for v in parse_synop("AAXX 25061 98425 NIL="))
    t, td = parse_synop("AAXX 25061 98428 42460 73203 10360 29085 30073=")  # 29UUU is humidity
    assert t == 36.0 and math.isnan(td)


def test_fetch_synops_reads_ogimet_lines(monkeypatch):
    class Reply:
        text = ("98428,2026,05,25,03,00,AAXX 25031 98428 42460 63401 10348 20266 30095 40099 58010 81104==\n"
                f"98428,2026,05,25,06,00,{MAY25_06Z}\n"
                "98428,2026,05,25,09,00,AAXX 25091 98428 NIL=\n")

        def raise_for_status(self):
            pass

    monkeypatch.setattr(run_live.requests, "get", lambda *a, **k: Reply())
    df = run_live.fetch_synops()
    assert list(df.station) == ["RPLS", "RPLS"]
    assert list(df.t2m) == [34.8, 36.0] and list(df.td2m) == [26.6, 26.6]
    assert df.time.iloc[1] == pd.Timestamp("2026-05-25 06:00", tz="UTC")


def test_metar_first_then_synop():
    t0 = pd.Timestamp("2026-05-25 06:00", tz="UTC")
    obs = pd.DataFrame([
        dict(station="RPLL", time=t0, t2m=36.0, td2m=25.0, source="METAR"),
        dict(station="RPLL", time=t0 + pd.Timedelta(minutes=30), t2m=36.0, td2m=26.0, source="METAR"),
        dict(station="RPLL", time=t0, t2m=36.2, td2m=25.1, source="SYNOP"),
        dict(station="RPLS", time=t0, t2m=36.0, td2m=26.6, source="SYNOP"),
        dict(station="RPLS", time=t0 - pd.Timedelta(hours=3), t2m=34.8, td2m=26.6, source="SYNOP"),
    ])
    near = reports_near(obs, t0).set_index("station")
    assert (near.loc["RPLL", "source"], near.loc["RPLL", "td2m"]) == ("METAR", 26.0)
    assert (near.loc["RPLS", "source"], near.loc["RPLS", "t2m"]) == ("SYNOP", 36.0)
    assert len(reports_near(pd.DataFrame(), t0)) == 0
