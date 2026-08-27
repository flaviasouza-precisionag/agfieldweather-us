# Output schema

## Daily
`Field_ID`, `year`, `date`, `tmin_c`, `tmax_c`, `tmean_c`, `precip_mm`,
`srad_mj_m2_day`, `vpd_kpa`, `eto_mm_day`, `eta_mm_day`

## 5-day chart
`Field_ID`, `year`, `window_end_date`, `tmean_5d_avg_c`, `tmin_5d_avg_c`,
`tmax_5d_avg_c`, `precip_5d_total_mm`, `srad_5d_total_mj_m2`,
`vpd_5d_avg_kpa`, `eto_5d_total_mm`, `eta_5d_total_mm`

**Note:** the three `*_total_*` radiation/ET field names are retained for
legacy portal compatibility, while the current code computes 5-day means for
solar radiation, ETo, and ETa.

## Current card
Latest-day weather/ET plus `p_minus_eto_7d_mm`.
