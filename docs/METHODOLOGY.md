# Scientific methodology

## gridMET
Daily `tmmn`, `tmmx`, `pr`, `srad`, `vpd`, and `eto` are extracted from
`IDAHO_EPSCOR/GRIDMET`.

- K -> °C for Tmin/Tmax
- Tmean = (Tmin + Tmax) / 2
- solar radiation: W m⁻² -> MJ m⁻² day⁻¹ using 0.0864
- precipitation: mm
- VPD: kPa
- ETo: mm day⁻¹

The Earth Engine mean reducer provides fractional pixel weighting across field
footprints. A finer computational scale does not imply weather downscaling.

## OpenET
The OpenET multipolygon workflow uses:
- variable: ET
- model: Ensemble
- interval: daily
- reducer: median
- reference ET: gridMET
- units: mm

## Temporal statistics
Five-day products require a complete 5-day window.
The water-balance card requires all seven daily precipitation and ETo values:
`P_7d - ETo_7d`.

An incomplete seven-day window remains missing.
