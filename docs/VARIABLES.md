# Variable dictionary — AgFieldWeather-US

| Output field | Unit | Source | Processing |
|---|---:|---|---|
| Field_ID | — | field boundary | unique field identifier |
| year | — | date | calendar year |
| date | date | source image date | daily timestamp |
| tmin_c | °C | gridMET tmmn | K → °C |
| tmax_c | °C | gridMET tmmx | K → °C |
| tmean_c | °C | derived | (Tmin + Tmax) / 2 |
| precip_mm | mm day⁻¹ | gridMET pr | daily precipitation |
| srad_mj_m2_day | MJ m⁻² day⁻¹ | gridMET srad | W m⁻² × 0.0864 |
| vpd_kpa | kPa | gridMET vpd | daily VPD |
| eto_mm_day | mm day⁻¹ | gridMET eto | reference ET |
| eta_mm_day | mm day⁻¹ | OpenET Ensemble | median field statistic |

## 5-day fields

- `tmean_5d_avg_c`: 5-day mean Tmean
- `tmin_5d_avg_c`: 5-day mean Tmin
- `tmax_5d_avg_c`: 5-day mean Tmax
- `precip_5d_total_mm`: 5-day precipitation sum
- `srad_5d_total_mj_m2`: legacy portal name; current statistic = 5-day mean
- `vpd_5d_avg_kpa`: 5-day mean VPD
- `eto_5d_total_mm`: legacy portal name; current statistic = 5-day mean
- `eta_5d_total_mm`: legacy portal name; current statistic = 5-day mean

## Current-card metric

`p_minus_eto_7d_mm` =
complete 7-day precipitation sum − complete 7-day ETo sum.
