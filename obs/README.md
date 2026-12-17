# More Metro Manila stations: open-source survey (15 Dec 2026)

The heat analysis uses 4 GHCNh stations (NAIA, Science Garden, Sangley Point,
Port Area), of which only 3 report after 2023. This folder adds what open data
can add, and records what was checked and why it was not used.

## Usable now

| Source | Metro Manila stations | History | Access | QC / caveats | Code |
|---|---|---|---|---|---|
| **CWOP citizen stations via NOAA MADIS public archive** | 6 over 2024-2026 (4 still active), see table below | MADIS hourly files, unrestricted, no login; 2024-2026 hot seasons downloaded | `madis-data.ncep.noaa.gov/madisPublic1` | MADIS DD flags (V/S/C kept, Q/X/B dropped); home siting, deg F integers; most are in the south near NAIA; E0758 (Manila/Tondo) and G6113 (Pasig) add new places | `fetch_madis.py` |
| **CWOP live via findU** | FW0027, FW9028 seen live (any new ones in 30 km picked up) | ~10 days kept | `findu.com` raw APRS, public | 5-10 min reports; same siting caveats | `archive_obs.py` |
| **PAGASA AWS public table** | 1 (Science Garden), plus ring AWS outside NCR (San Ildefonso, Indang, Tanay, Tagaytay, Ambulong) | none: latest report only, so archive forward | `bagong.pagasa.dost.gov.ph/automated-weather-station` | whole deg C and %; ring stations are far or high (Tanay, Tagaytay, Indang 350-650 m) | `archive_obs.py` |

## Checked and not usable

| Source | Finding |
|---|---|
| Meteostat (CC BY 4.0) | Same 4 WMO stations only. Its "observations" for Port Area (2023-2026, 100 %) and Science Garden (2023-2025) are DWD MOSMIX / MET Norway **forecasts** filling gaps; Sangley is ~75 % forecast. Never use without filtering `*_source`. |
| sensor.community | 0 active sensors in the Philippines in the last 24 h (checked 15 Dec 2026). |
| Netatmo | About 3-4 public stations in Metro Manila (BGC, Taguig, Paranaque). API needs a Netatmo developer account and gives current values only. Not worth it. |
| Weather Underground PWS | Roughly 15 stations visible, but there is no open API: the API key is only for station owners and the terms forbid scraping. |
| DOST-ASTI PhilSensors (AWS, P/V-POTEKA) | Public map, but its API is for government and academic institutions by request; history by data request or eFOI. Not open data. |
| Manila Observatory "Metro Weather" (30 AWS, 2013) | metroweather.com.ph now redirects to an unrelated site; status unknown. |
| PAGASA historical AWS / climatological data | Hydromet data request portal or eFOI, signed terms (CADS-07). Not open. |
| AQICN / OpenAQ / PurpleAir | No usable open temperature and humidity in Manila; PurpleAir runs several deg C warm and needs a key. |

## Best non-open routes (if the open-data rule is relaxed)

1. **DOST-ASTI PhilSensors API** through Ateneo/ACCCRe as an academic
   institution: dozens of AWS and P-POTEKA units across Metro Manila, 10-min.
   Largest gain by far.
2. **Manila Observatory** (next door to ACCCRe at Ateneo): ask whether the
   Metro Weather AWS still run and whether past data exist.
3. **PAGASA data request** for Port Area and Science Garden hourly 2024-2026.

## MADIS citizen stations, 2024-2026 hot seasons (Slurm job 228, 15 Dec 2026)

Download: `obs/fetch_madis.py --seasons 2024 2025 2026` read all 1,104 files
(00/06/12/18 UTC, March-May) in under an hour. All reports are APRSWXNET
(CWOP); QC flags were S (screened) for 37,296 and Z for 37. MADIS drops one
character of the CWOP call sign (FW0027 appears as F0027).

Difference from NAIA (GHCNh) at 06 UTC (14:00 PHT), one report per day:

| station | location | lat, lon | active | days | T - NAIA (mean, sd) | Td - NAIA (mean, sd) |
|---|---|---|---|---|---|---|
| E0758 | Manila (Tondo area) | 14.650, 120.978 | 2024-2026 | 273 | -0.69, 1.55 | **+3.97**, 1.76 |
| F0027 (CWOP FW0027) | Paranaque | 14.487, 121.017 | 2024-2026 | 270 | -0.67, 0.71 | +1.38, 0.76 |
| F9028 (CWOP FW9028) | Las Pinas/Muntinlupa | 14.440, 121.040 | 2024-2026 | 273 | -1.15, 0.95 | +1.56, 1.17 |
| G3645 | Muntinlupa south | 14.383, 121.042 | 2024-May 2025 | 133 | -2.72, 0.97 | +1.54, 1.10 |
| G3663 | Paranaque | 14.496, 121.024 | 2024 only | 75 | -1.84, 0.76 | +0.20, 0.73 |
| G6113 | Pasig | 14.598, 121.092 | Apr 2025-2026 | 140 | +0.39, 1.16 | +0.80, 1.33 |

Reading: home stations run cooler and moister than NAIA at 14:00, by amounts
that are steady from day to day (sd 0.7-1.2 C), so they are usable in OI after
a per-station bias correction fitted on other seasons, with an observation
error of about 1 C. E0758's dew point is likely a sensor bias (+4 C) and
should be bias-corrected or left out. Next step: extract forecasts at these
points (`scorecard/fetch_forecasts.py --stations data/stations_madis/stations.csv`)
and rerun the held-out evaluation with them.
