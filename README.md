<p align="center">
  <img src="assets/agfieldweather_us_logo.png" alt="AgFieldWeather US" width="850">
</p>

# AgFieldWeather-US

**A field-level agricultural weather and evapotranspiration processing framework for the United States.**

AgFieldWeather-US transforms coarse gridded meteorological data and remotely
sensed evapotranspiration into analysis-ready time series for individual
agricultural fields. The workflow was designed for repeatable large-area
processing, portal integration, safe resume after interruptions, and explicit
scientific handling of missing values.

The current U.S. provider integrates:

- **gridMET** for daily meteorological variables;
- **OpenET Ensemble** for daily actual evapotranspiration (ETa);
- **Google Earth Engine** for spatial extraction;
- **Parquet** for efficient intermediate and final storage;
- optional **ArcGIS geodatabase export** for web-GIS/portal workflows.

---

## Why this project exists

Agricultural field polygons are often much smaller than the native grid cells
of meteorological products. A direct "one pixel = one field" assumption can
therefore be misleading, while naïve polygon statistics can also produce NULL
values for small fields.

AgFieldWeather-US explicitly separates:

1. **the native resolution of the source data**, and
2. **the field-level statistical summary used to associate that source with a
   polygon**.

The workflow does not claim to downscale gridMET or OpenET. It creates a
consistent field-level representation while preserving the scientific meaning
of the source products.

---

## Processing architecture

```text
Agricultural field polygons
          │
          ├───────────────┐
          │               │
          ▼               ▼
      gridMET           OpenET
   daily weather      Ensemble ETa
          │               │
          ▼               ▼
 Earth Engine        OpenET API +
 field extraction    EE asset workflow
          │               │
          └───────┬───────┘
                  ▼
       Field_ID + date join
                  │
                  ▼
       Daily field-level table
                  │
          ┌───────┼───────────┐
          ▼       ▼           ▼
      5-day     Current     Checkpoints /
      charts     cards       resume state
          │       │
          └───┬───┘
              ▼
      Parquet / ArcGIS GDB
```

---

## Input requirements

The workflow expects a polygon layer containing:

| Field | Description |
|---|---|
| `Field_ID` | Unique numeric field identifier |
| `geometry` | Polygon or MultiPolygon agricultural field geometry |
| CRS | Any valid CRS; converted internally to EPSG:4326 |

The OpenET workflow preserves complex geometries by exporting the field sample
or full field set to an **Earth Engine FeatureCollection asset**. This avoids
simplifying MultiPolygons or polygons with interior rings merely to fit a
simple-polygon API endpoint.

---

## Weather and ET variables

### Daily variables

| Variable | Unit | Source / derivation | Meaning |
|---|---:|---|---|
| `tmin_c` | °C | gridMET `tmmn` | Daily minimum air temperature |
| `tmax_c` | °C | gridMET `tmmx` | Daily maximum air temperature |
| `tmean_c` | °C | `(Tmin + Tmax) / 2` | Daily mean air temperature |
| `precip_mm` | mm day⁻¹ | gridMET `pr` | Daily precipitation |
| `srad_mj_m2_day` | MJ m⁻² day⁻¹ | gridMET `srad × 0.0864` | Daily solar radiation |
| `vpd_kpa` | kPa | gridMET `vpd` | Vapor pressure deficit |
| `eto_mm_day` | mm day⁻¹ | gridMET `eto` | Reference evapotranspiration |
| `eta_mm_day` | mm day⁻¹ | OpenET Ensemble | Actual evapotranspiration |

---

## Spatial methodology

### gridMET weather

gridMET has a native grid of roughly 4.6 km, which is coarse relative to many
agricultural fields.

The pipeline uses an Earth Engine **mean reducer**, which applies fractional
pixel weighting to pixels intersecting a field polygon. A finer computational
reduction scale is used only to represent small-field overlap more reliably.

**Important:** the computational scale does **not** create finer-resolution
meteorological data. gridMET remains a coarse gridded product.

### OpenET ETa

OpenET ETa is requested using:

- endpoint: multipolygon time series;
- model: `Ensemble`;
- interval: `daily`;
- variable: `ET`;
- reducer: `median`;
- reference ET: `gridMET`;
- units: `mm`.

The field boundary dataset is supplied as an Earth Engine FeatureCollection
asset with `Field_ID` retained as the unique attribute.

---

## Temporal products

### Daily table

One row per:

```text
Field_ID + date
```

with all daily weather variables and ETa.

### 5-day chart table

A complete 5-day rolling window is required (`min_periods=5`).

| Variable | 5-day statistic |
|---|---|
| Tmin | mean |
| Tmax | mean |
| Tmean | mean |
| Precipitation | sum |
| Solar radiation | mean |
| VPD | mean |
| ETo | mean |
| ETa | mean |

Some field names retain legacy portal naming such as `*_total_*`, even where
the scientifically implemented statistic is a mean. This is documented in
`docs/OUTPUT_SCHEMA.md`.

### Current card

The latest available date supplies:

- Tmin
- Tmax
- Tmean
- precipitation
- solar radiation
- VPD
- ETo
- ETa

The water-balance metric is:

```text
P_minus_ETo_7d = precipitation_7d_sum - ETo_7d_sum
```

and is calculated **only when all seven dates contain valid precipitation and
ETo values**.

---

## Missing-data policy

Missing data are not silently converted into zero.

The pipeline explicitly distinguishes:

```text
0    = observed / modelled value is zero
NaN  = value is unavailable
```

For required gridMET variables, any remaining field/day NULL values trigger a
validation error before final portal products are written.

For OpenET, field/date coverage is measured after the join. Very low ETa
coverage causes the pipeline to stop rather than silently publishing incomplete
results.

---

## Reliability and restartability

Large geospatial jobs can fail because of network interruptions, API errors, or
machine restarts. AgFieldWeather-US therefore includes:

- field batching;
- date chunking;
- Parquet staging;
- CSV checkpoints;
- resume logic;
- retry logic for transient OpenET HTTP 5xx errors;
- token-format validation before expensive processing begins.

Completed chunks are reused on rerun.

---

## Repository structure

```text
AgFieldWeather-US/
├── assets/
│   ├── agfieldweather_us_logo.png
│   └── agfieldweather_us_badge.png
├── docs/
│   ├── METHODOLOGY.md
│   ├── OUTPUT_SCHEMA.md
│   ├── VALIDATION.md
│   ├── VARIABLES.md
│   └── WORKFLOW.md
├── examples/
│   ├── daily_weather_example.csv
│   ├── five_day_chart_example.csv
│   └── current_card_example.csv
├── src/
│   ├── weather_pipeline.py
│   ├── prepare_openet_asset.py
│   ├── export_parquet_to_gdb.py
│   └── config.example.py
├── .env.example
├── .gitignore
├── CITATION.cff
├── environment.yml
├── LICENSE
├── requirements.txt
└── README.md
```

---

## Quick start

### 1. Create the environment

```bash
conda env create -f environment.yml
conda activate agfieldweather-us
```

### 2. Create a local configuration

Copy:

```text
src/config.example.py
```

to:

```text
src/config.py
```

and set your own:

- field boundary path;
- field layer name;
- Earth Engine project;
- output directory;
- OpenET asset IDs.

### 3. Set credentials

Windows example:

```bat
set "EE_PROJECT=YOUR_EE_PROJECT"
set "OPENET_API_TOKEN=YOUR_OPENET_API_KEY"
```

Credentials are never stored in the public repository.

### 4. Prepare the OpenET asset

```bash
cd src
python prepare_openet_asset.py
```

### 5. Run the pipeline

```bash
python weather_pipeline.py
```

### 6. Optional ArcGIS export

`export_parquet_to_gdb.py` requires ArcPy and an ArcGIS Python environment.

---

## Technical validation

The final workflow was tested in a controlled 100-field run with:

- complete gridMET daily weather values in the validation window;
- successful OpenET retrieval;
- field/date ETa coverage checking;
- duplicate protection;
- complete 5-day windows;
- complete 7-day water-balance windows;
- successful final Parquet generation.

The included examples are small public demonstrations with anonymized field
identifiers. They are not a benchmark dataset.

---

## Intended use

AgFieldWeather-US is intended for:

- precision-agriculture research;
- field-level weather dashboards;
- agricultural GIS platforms;
- crop-environment studies;
- evapotranspiration monitoring;
- reproducible geospatial data engineering.

---

## Author

**Flavia Luize Pereira de Souza, Ph.D.**

Precision Agriculture · GIS · Remote Sensing · Agricultural Data Science ·
Scalable Geospatial Processing
