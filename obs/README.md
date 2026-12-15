# More Metro Manila stations: open-source survey (15 Dec 2026)

The heat analysis uses 4 GHCNh stations (NAIA, Science Garden, Sangley Point,
Port Area), of which only 3 report after 2023. This folder adds what open data
can add, and records what was checked and why it was not used.

## Usable now

| Source | Metro Manila stations | History | Access | QC / caveats | Code |
|---|---|---|---|---|---|
| **CWOP citizen stations via NOAA MADIS public archive** | 2 (Paranaque ~14.49N 121.01E, Las Pinas/Muntinlupa ~14.44N 121.04E) | MADIS hourly files, unrestricted, no login; both stations present Apr 2025 | `madis-data.ncep.noaa.gov/madisPublic1` | MADIS DD flags (V/S/C kept, Q/X/B dropped); home siting, deg F integers; both near NAIA, so mostly a check on NAIA, not new coverage | `fetch_madis.py` |
| **CWOP live via findU** | same 2 (any new ones in 30 km picked up) | ~10 days kept | `findu.com` raw APRS, public | 5-10 min reports; same siting caveats | `archive_obs.py` |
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
