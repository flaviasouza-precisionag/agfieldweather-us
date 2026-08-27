import io
import json
import time
from datetime import datetime
from pathlib import Path

import ee
import geopandas as gpd
import pandas as pd
import requests
from google.auth.transport.requests import AuthorizedSession
from tqdm import tqdm

import config as cfg


NUMERIC_DAILY_COLUMNS = [
    "tmin_c",
    "tmax_c",
    "tmean_c",
    "precip_mm",
    "srad_mj_m2_day",
    "vpd_kpa",
    "eto_mm_day",
    "eta_mm_day",
]


# ============================================================
# General helpers
# ============================================================

def log(message: str) -> None:
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{timestamp}] {message}", flush=True)



def validate_openet_token() -> None:
    """
    Validate the OpenET API token before any expensive processing starts.

    This catches a common Windows CMD mistake where multiple `set ...`
    commands or placeholder text are pasted on the same line, producing an
    Authorization header that contains extra words/spaces.
    """
    if not cfg.OPENET_ENABLED:
        return

    token = str(cfg.OPENET_API_TOKEN or "").strip()

    if not token:
        raise RuntimeError(
            "OPENET_API_TOKEN is empty. In Anaconda Prompt use:\n"
            '  set "OPENET_API_TOKEN=PASTE_YOUR_REAL_KEY_ONLY"'
        )

    bad_markers = (
        "SUA_CHAVE",
        "YOUR_TOKEN",
        "YOUR_KEY",
        "OPENET_API_TOKEN=",
        "set OPENET",
    )

    if any(marker.lower() in token.lower() for marker in bad_markers):
        raise RuntimeError(
            "OPENET_API_TOKEN contains placeholder text or another SET command. "
            "Clear it and set ONLY the real API key."
        )

    if any(char.isspace() for char in token):
        raise RuntimeError(
            "OPENET_API_TOKEN contains spaces/newlines. This usually means "
            "multiple commands were pasted together. Clear it and set ONLY "
            "the real API key."
        )

    # OpenET keys used by this project are 60 characters long. This catches
    # accidental prefixes/suffixes such as a project name pasted together
    # with the key. Do not print the key itself.
    if len(token) != 60:
        raise RuntimeError(
            "OPENET_API_TOKEN has an unexpected length "
            f"({len(token)} characters; expected 60). "
            "Copy ONLY the API key from the OpenET dashboard, with no project "
            "name, label, spaces, quotes inside the value, or extra text."
        )

    # Store the stripped token back into config so the Authorization header
    # uses exactly the key and nothing else.
    cfg.OPENET_API_TOKEN = token
    log("OpenET token format validation passed (60 characters).")


def ensure_ee() -> None:
    try:
        ee.Initialize(project=cfg.EE_PROJECT)
    except Exception:
        ee.Authenticate()
        ee.Initialize(project=cfg.EE_PROJECT)


def selected_dates() -> tuple[str, str, str, str]:
    if cfg.TEST_MODE:
        return (
            cfg.TEST_HIST_START,
            cfg.TEST_HIST_END,
            cfg.TEST_CURR_START,
            cfg.TEST_CURR_END,
        )

    today = pd.Timestamp.today().normalize()
    current_end = min(pd.Timestamp(cfg.CURR_END), today).strftime("%Y-%m-%d")
    return cfg.HIST_START, cfg.HIST_END, cfg.CURR_START, current_end


def daterange_chunks(start_date: str, end_date: str, chunk_days: int):
    current = pd.Timestamp(start_date)
    end = pd.Timestamp(end_date)

    while current <= end:
        chunk_end = min(
            current + pd.Timedelta(days=chunk_days - 1),
            end,
        )
        yield current.strftime("%Y-%m-%d"), chunk_end.strftime("%Y-%m-%d")
        current = chunk_end + pd.Timedelta(days=1)


def gdf_batches(gdf: gpd.GeoDataFrame, size: int):
    for start in range(0, len(gdf), size):
        yield start // size + 1, gdf.iloc[start:start + size].copy()


def load_fields() -> gpd.GeoDataFrame:
    log("Loading field boundaries...")
    gdf = gpd.read_file(cfg.FIELDS_GDB, layer=cfg.FIELDS_LAYER)

    if cfg.FIELD_ID_COLUMN not in gdf.columns:
        raise KeyError(
            f"Required field '{cfg.FIELD_ID_COLUMN}' was not found in "
            f"{cfg.FIELDS_GDB}\\{cfg.FIELDS_LAYER}."
        )

    gdf = gdf.loc[gdf.geometry.notna() & ~gdf.geometry.is_empty].copy()
    gdf[cfg.FIELD_ID_COLUMN] = pd.to_numeric(
        gdf[cfg.FIELD_ID_COLUMN],
        errors="raise",
    ).astype("int64")

    if gdf.crs is None:
        raise ValueError("The field layer has no CRS.")

    gdf = gdf.to_crs("EPSG:4326")
    log(f"Fields loaded: {len(gdf)}")
    return gdf


def geometry_mapping(geometry) -> dict:
    return json.loads(
        gpd.GeoSeries([geometry], crs="EPSG:4326").to_json()
    )["features"][0]["geometry"]


def gdf_to_ee_fc(gdf: gpd.GeoDataFrame) -> ee.FeatureCollection:
    features = [
        ee.Feature(
            ee.Geometry(geometry_mapping(row.geometry)),
            {cfg.FIELD_ID_COLUMN: int(row[cfg.FIELD_ID_COLUMN])},
        )
        for _, row in gdf.iterrows()
    ]
    return ee.FeatureCollection(features)


# ============================================================
# Generic checkpoint helpers
# ============================================================

def checkpoint_columns() -> list[str]:
    return [
        "stage",
        "prefix",
        "batch_num",
        "start_date",
        "end_date",
        "field_id",
        "status",
        "updated_at",
    ]


def load_checkpoint(path: Path) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame(columns=checkpoint_columns())

    df = pd.read_csv(path, dtype={"prefix": "string", "status": "string"})
    for column in checkpoint_columns():
        if column not in df.columns:
            df[column] = pd.NA
    return df[checkpoint_columns()]


def append_checkpoint(path: Path, record: dict) -> None:
    existing = load_checkpoint(path)
    updated = pd.concat([existing, pd.DataFrame([record])], ignore_index=True)
    updated.to_csv(path, index=False)


def gridmet_completed(
    checkpoint: pd.DataFrame,
    prefix: str,
    batch_num: int,
    start_date: str,
    end_date: str,
) -> bool:
    if checkpoint.empty:
        return False

    batch = pd.to_numeric(checkpoint["batch_num"], errors="coerce")
    match = (
        checkpoint["stage"].eq("gridmet")
        & checkpoint["prefix"].eq(prefix)
        & batch.eq(batch_num)
        & checkpoint["start_date"].eq(start_date)
        & checkpoint["end_date"].eq(end_date)
        & checkpoint["status"].eq("done")
    )
    return bool(match.any())


def openet_chunk_completed(
    checkpoint: pd.DataFrame,
    prefix: str,
    start_date: str,
    end_date: str,
) -> bool:
    if checkpoint.empty:
        return False

    match = (
        checkpoint["stage"].eq("openet_asset")
        & checkpoint["prefix"].eq(prefix)
        & checkpoint["start_date"].eq(start_date)
        & checkpoint["end_date"].eq(end_date)
        & checkpoint["status"].eq("done")
    )
    return bool(match.any())


def combine_parquets(folder: Path) -> pd.DataFrame:
    files = sorted(folder.glob("*.parquet"))
    if not files:
        return pd.DataFrame()

    return pd.concat(
        [pd.read_parquet(path) for path in files],
        ignore_index=True,
    )


# ============================================================
# GRIDMET
# Spatial rule: fractional-overlap weighted mean for coarse weather grid
# ============================================================

def extract_gridmet_chunk(
    fields_fc: ee.FeatureCollection,
    start_date: str,
    end_date: str,
) -> pd.DataFrame:
    collection = (
        ee.ImageCollection(cfg.GRIDMET_COLLECTION)
        .filterDate(
            start_date,
            (pd.Timestamp(end_date) + pd.Timedelta(days=1)).strftime("%Y-%m-%d"),
        )
        .select(["tmmn", "tmmx", "pr", "srad", "vpd", "eto"])
    )

    def summarize(image):
        date_text = ee.Date(image.get("system:time_start")).format("YYYY-MM-dd")

        reduced = image.reduceRegions(
            collection=fields_fc,
            # gridMET is coarse (~4.6 km) relative to many fields. A weighted
            # mean is more appropriate than a median for field assignment:
            # Earth Engine weights intersecting pixels by fractional coverage.
            reducer=ee.Reducer.mean(),
            # Finer rasterization avoids NULLs caused by fractional-weight
            # quantization in very small field polygons. This is computational
            # only; it does NOT increase the native weather resolution.
            scale=cfg.GRIDMET_REDUCTION_SCALE,
            tileScale=cfg.GRIDMET_TILE_SCALE,
        )

        return reduced.map(
            lambda feature: feature.set(
                {
                    "date": date_text,
                    "year": ee.Number.parse(ee.String(date_text).slice(0, 4)),
                }
            )
        )

    features = ee.FeatureCollection(collection.map(summarize).flatten())
    response = features.getInfo()

    rows = []
    for feature in response.get("features", []):
        properties = feature["properties"]

        tmin_k = properties.get("tmmn")
        tmax_k = properties.get("tmmx")

        tmin_c = tmin_k - 273.15 if tmin_k is not None else None
        tmax_c = tmax_k - 273.15 if tmax_k is not None else None

        rows.append(
            {
                "Field_ID": int(properties[cfg.FIELD_ID_COLUMN]),
                "year": int(properties["year"]),
                "date": properties["date"],
                "tmin_c": tmin_c,
                "tmax_c": tmax_c,
                "tmean_c": (
                    (tmin_c + tmax_c) / 2
                    if tmin_c is not None and tmax_c is not None
                    else None
                ),
                "precip_mm": properties.get("pr"),
                "srad_mj_m2_day": (
                    properties["srad"] * 0.0864
                    if properties.get("srad") is not None
                    else None
                ),
                "vpd_kpa": properties.get("vpd"),
                "eto_mm_day": properties.get("eto"),
            }
        )

    df = pd.DataFrame(rows)

    if not df.empty:
        df["Field_ID"] = df["Field_ID"].astype("int64")
        df["year"] = df["year"].astype("int32")
        df["date"] = pd.to_datetime(df["date"])

    return df


def run_gridmet_stage(
    fields: gpd.GeoDataFrame,
    start_date: str,
    end_date: str,
    stage_dir: Path,
    checkpoint_path: Path,
    prefix: str,
) -> pd.DataFrame:
    chunks = list(
        daterange_chunks(start_date, end_date, cfg.DATE_CHUNK_DAYS)
    )

    total_batches = (
        len(fields) + cfg.FIELD_BATCH_SIZE - 1
    ) // cfg.FIELD_BATCH_SIZE

    for batch_num, batch in gdf_batches(fields, cfg.FIELD_BATCH_SIZE):
        log(
            f"{prefix}: GRIDMET batch {batch_num}/{total_batches} | "
            f"fields={len(batch)}"
        )

        fields_fc = gdf_to_ee_fc(batch)

        for chunk_start, chunk_end in tqdm(
            chunks,
            desc=f"{prefix} GRIDMET batch {batch_num}",
        ):
            output = stage_dir / (
                f"{prefix}_gridmet_b{batch_num:04d}_"
                f"{chunk_start.replace('-', '')}_"
                f"{chunk_end.replace('-', '')}.parquet"
            )

            checkpoint = load_checkpoint(checkpoint_path)

            if (
                cfg.RESUME_STAGE
                and output.exists()
                and gridmet_completed(
                    checkpoint,
                    prefix,
                    batch_num,
                    chunk_start,
                    chunk_end,
                )
            ):
                continue

            log(f"{prefix}: GRIDMET chunk {chunk_start} -> {chunk_end}")

            result = extract_gridmet_chunk(
                fields_fc,
                chunk_start,
                chunk_end,
            )
            result.to_parquet(output, index=False)

            append_checkpoint(
                checkpoint_path,
                {
                    "stage": "gridmet",
                    "prefix": prefix,
                    "batch_num": batch_num,
                    "start_date": chunk_start,
                    "end_date": chunk_end,
                    "field_id": pd.NA,
                    "status": "done",
                    "updated_at": datetime.now().isoformat(),
                },
            )

    combined = combine_parquets(stage_dir)

    if not combined.empty:
        combined["date"] = pd.to_datetime(combined["date"])
        combined = (
            combined
            .drop_duplicates(["Field_ID", "date"])
            .sort_values(["Field_ID", "date"])
            .reset_index(drop=True)
        )

    return combined



def validate_gridmet_output(
    df: pd.DataFrame,
    label: str,
) -> None:
    """
    Stop if any expected daily gridMET weather variable is still missing.

    Mississippi lies inside the gridMET domain. After the weighted field
    extraction, NULL weather values are treated as a data/pipeline problem
    rather than silently propagated to the portal.
    """
    if df.empty:
        raise RuntimeError(f"{label}: GRIDMET returned no records.")

    required = [
        "tmin_c",
        "tmax_c",
        "tmean_c",
        "precip_mm",
        "srad_mj_m2_day",
        "vpd_kpa",
        "eto_mm_day",
    ]

    missing = df[required].isna()
    bad_rows = missing.any(axis=1)
    n_bad = int(bad_rows.sum())

    if n_bad:
        sample = (
            df.loc[bad_rows, ["Field_ID", "date"] + required]
            .head(10)
            .to_string(index=False)
        )
        counts = {k: int(v) for k, v in missing.sum().to_dict().items()}
        raise RuntimeError(
            f"{label}: GRIDMET still contains {n_bad} field/day rows with "
            f"one or more NULL weather variables. Missing counts: {counts}\\n"
            f"Sample:\\n{sample}"
        )

    log(
        f"{label}: GRIDMET validation passed "
        f"({len(df):,} field/day rows; no NULL weather values)."
    )


# ============================================================
# OpenET ASSET MODE
#
# Why:
# /raster/timeseries/polygon accepts only a simple polygon.
# The actual field layer contains MultiPolygons and polygons with holes.
# /raster/timeseries/multipolygon accepts an Earth Engine FeatureCollection
# asset and preserves those geometries without triangulating/dropping pieces.
# ============================================================

def active_openet_asset_id() -> str:
    asset_id = (
        cfg.OPENET_TEST_ASSET_ID
        if cfg.TEST_MODE
        else cfg.OPENET_FULL_ASSET_ID
    )

    if not asset_id:
        raise RuntimeError(
            "No OpenET Earth Engine asset is configured for this run."
        )

    return asset_id


def validate_openet_asset(asset_id: str) -> None:
    try:
        asset = ee.data.getAsset(asset_id)
    except Exception as exc:
        raise RuntimeError(
            f"OpenET boundary asset was not found in Earth Engine: {asset_id}\n"
            f"Run prepare_openet_asset.py first."
        ) from exc

    asset_type = asset.get("type", "")
    if "TABLE" not in asset_type and "FEATURE_COLLECTION" not in asset_type:
        raise RuntimeError(
            f"OpenET asset is not a table/FeatureCollection: "
            f"{asset_id} (type={asset_type})"
        )


def _earth_engine_authorized_session() -> AuthorizedSession:
    """
    Create an authenticated Google session from Earth Engine's persistent
    credentials.

    Do NOT rely on ee.data._credentials: that is an internal/private attribute
    and may be absent even when ee.Initialize() works normally.

    Earth Engine's public helper get_persistent_credentials() reads the
    credentials saved by ee.Authenticate()/earthengine authenticate.
    """
    try:
        credentials = ee.data.get_persistent_credentials()
    except Exception as exc:
        raise RuntimeError(
            "Could not load the persistent Earth Engine credentials. "
            "Run `earthengine authenticate` or `ee.Authenticate()` once, "
            "then try the weather pipeline again."
        ) from exc

    if credentials is None:
        raise RuntimeError(
            "Earth Engine persistent credentials were not found."
        )

    # Charge/quota the authenticated REST request to the same Cloud Project
    # already used by ee.Initialize(project=cfg.EE_PROJECT), when supported.
    try:
        credentials = credentials.with_quota_project(cfg.EE_PROJECT)
    except (AttributeError, TypeError):
        pass

    return AuthorizedSession(credentials)


def _download_earth_engine_table(url: str):
    """
    Download the temporary result table created by OpenET.

    Earth Engine projects.tables.getFeatures returns a GeoJSON-like
    FeatureCollection. The request is authenticated with the same credentials
    already used by the Earth Engine Python API.
    """
    session = _earth_engine_authorized_session()
    log("Earth Engine persistent credentials loaded; fetching OpenET result...")

    response = session.get(
        url,
        timeout=cfg.OPENET_TIMEOUT_SECONDS,
    )

    if response.status_code != 200:
        raise RuntimeError(
            "OpenET returned an Earth Engine result URL, but downloading the "
            f"table failed; HTTP {response.status_code}: "
            f"{response.text[:2000]}"
        )

    try:
        return response.json()
    except ValueError:
        text = response.text.strip()

        if "," in text and "\n" in text:
            return pd.read_csv(io.StringIO(text))

        raise RuntimeError(
            "The Earth Engine result URL returned content that was neither "
            f"JSON nor CSV. Preview: {text[:1500]}"
        )


def _extract_result_url(obj):
    """
    Detect the result URL formats observed from OpenET.

    Examples handled:
      {"url": "https://earthengine-highvolume.googleapis.com/...:getFeatures"}
      [{"url": "..."}]
      DataFrame with a single 'url' column
    """
    if isinstance(obj, pd.DataFrame):
        if "url" in obj.columns and len(obj) >= 1:
            value = obj["url"].dropna()
            if not value.empty:
                return str(value.iloc[0])
        return None

    if isinstance(obj, dict):
        value = obj.get("url")
        if isinstance(value, str) and value.startswith(("http://", "https://")):
            return value

        for key in ("data", "result", "results"):
            nested = obj.get(key)
            found = _extract_result_url(nested)
            if found:
                return found
        return None

    if isinstance(obj, list):
        for item in obj:
            found = _extract_result_url(item)
            if found:
                return found
        return None

    if isinstance(obj, str):
        value = obj.strip().strip('"')
        if value.startswith(("http://", "https://")):
            return value

    return None


def normalize_openet_response(response):
    """
    Normalize the multipolygon API response.

    OpenET can return:
    - records directly;
    - a JSON-encoded object/string;
    - CSV text;
    - or a temporary Earth Engine getFeatures URL.

    The earlier build stopped because it converted {"url": "..."} into a
    one-column DataFrame instead of following that URL. This version follows
    the URL with authenticated Earth Engine credentials and returns the actual
    result FeatureCollection.
    """
    try:
        obj = response.json()
    except ValueError:
        text = response.text.strip()

        if "," in text and "\n" in text:
            return pd.read_csv(io.StringIO(text))

        raise RuntimeError(
            f"OpenET returned an unsupported response: {text[:1500]}"
        )

    # Unwrap JSON-encoded strings, but preserve URL strings.
    for _ in range(3):
        if not isinstance(obj, str):
            break

        text = obj.strip().strip('"')

        if text.startswith(("http://", "https://")):
            obj = text
            break

        try:
            obj = json.loads(obj)
        except json.JSONDecodeError:
            if "," in text and "\n" in text:
                return pd.read_csv(io.StringIO(text))
            break

    result_url = _extract_result_url(obj)

    if result_url:
        log("OpenET result ready; downloading Earth Engine result table...")
        return _download_earth_engine_table(result_url)

    return obj

def _find_column(columns, candidates):
    lookup = {str(c).lower(): c for c in columns}

    for candidate in candidates:
        key = candidate.lower()
        if key in lookup:
            return lookup[key]

    return None


def openet_object_to_dataframe(obj) -> pd.DataFrame:
    """
    Convert common OpenET response layouts to a DataFrame.

    This intentionally fails with the exact response preview if OpenET changes
    its response schema, instead of generating silent NULL ETa values.
    """
    if isinstance(obj, pd.DataFrame):
        df = obj.copy()

    elif isinstance(obj, list):
        if not obj:
            return pd.DataFrame()
        df = pd.DataFrame(obj)

    elif isinstance(obj, dict):
        # Common wrapper keys
        for key in (
            "data",
            "results",
            "result",
            "timeseries",
            "time_series",
            "features",
        ):
            value = obj.get(key)
            if isinstance(value, list):
                df = pd.DataFrame(value)
                break
        else:
            # Column-oriented JSON
            try:
                df = pd.DataFrame(obj)
            except Exception:
                df = pd.DataFrame([obj])

    else:
        raise RuntimeError(
            f"Unsupported OpenET response object: {type(obj).__name__}"
        )

    if df.empty:
        return df

    # Flatten feature-style responses if needed.
    if "properties" in df.columns:
        props = pd.json_normalize(df["properties"])
        df = pd.concat(
            [df.drop(columns=["properties"]), props],
            axis=1,
        )

    return df


def standardize_openet_dataframe(
    df: pd.DataFrame,
    start_date: str,
    end_date: str,
) -> pd.DataFrame:
    if df.empty:
        raise RuntimeError(
            f"OpenET returned no records for {start_date} -> {end_date}."
        )

    id_col = _find_column(
        df.columns,
        [
            cfg.OPENET_ASSET_ATTRIBUTE,
            "Field_ID",
            "field_id",
            "id",
        ],
    )
    date_col = _find_column(
        df.columns,
        [
            "date",
            "time",
            "datetime",
            "timestamp",
        ],
    )
    eta_col = _find_column(
        df.columns,
        [
            "ET",
            "et",
            "value",
            "eta",
            "eta_mm_day",
        ],
    )

    if id_col is None or date_col is None or eta_col is None:
        raise RuntimeError(
            "OpenET response was received, but the required Field_ID/date/ET "
            "columns could not be identified.\n"
            f"Columns: {list(df.columns)}\n"
            f"Preview:\n{df.head(5).to_string(index=False)}"
        )

    out = df[[id_col, date_col, eta_col]].copy()
    out.columns = ["Field_ID", "date", "eta_mm_day"]

    out["Field_ID"] = pd.to_numeric(
        out["Field_ID"],
        errors="raise",
    ).astype("int64")

    out["date"] = pd.to_datetime(
        out["date"],
        errors="raise",
    )

    out["eta_mm_day"] = pd.to_numeric(
        out["eta_mm_day"],
        errors="coerce",
    )

    if out["eta_mm_day"].notna().sum() == 0:
        raise RuntimeError(
            "OpenET returned records, but all ET values were NULL/non-numeric."
        )

    return (
        out
        .drop_duplicates(["Field_ID", "date"])
        .sort_values(["Field_ID", "date"])
        .reset_index(drop=True)
    )


def fetch_openet_asset_chunk(
    asset_id: str,
    start_date: str,
    end_date: str,
) -> pd.DataFrame:
    if not cfg.OPENET_API_TOKEN:
        raise RuntimeError(
            "OPENET_API_TOKEN is empty. Set it in the Anaconda Prompt first."
        )

    url = f"{cfg.OPENET_BASE_URL}/raster/timeseries/multipolygon"

    headers = {
        "Authorization": cfg.OPENET_API_TOKEN,
        "Content-Type": "application/json",
        "Accept": "application/json",
    }

    # These fields follow the current Swagger schema shown by OpenET for
    # /raster/timeseries/multipolygon.
    payload = {
        "asset_id": asset_id,
        "attributes": [cfg.OPENET_ASSET_ATTRIBUTE],
        "date_range": [start_date, end_date],
        "interval": "daily",
        "model": "Ensemble",
        "reducer": "median",
        "reference_et": "gridMET",
        "units": "mm",
        "variable": "ET",
        "version": cfg.OPENET_VERSION,
    }

    transient_statuses = {500, 502, 503, 504}

    response = None

    for attempt in range(1, cfg.OPENET_MAX_RETRIES + 1):
        try:
            response = requests.post(
                url,
                headers=headers,
                json=payload,
                timeout=cfg.OPENET_TIMEOUT_SECONDS,
            )
        except requests.RequestException as exc:
            if attempt >= cfg.OPENET_MAX_RETRIES:
                raise RuntimeError(
                    f"OpenET network request failed for "
                    f"{start_date} -> {end_date} after "
                    f"{cfg.OPENET_MAX_RETRIES} attempts: {exc}"
                ) from exc

            wait_seconds = cfg.OPENET_RETRY_BACKOFF_SECONDS[
                min(attempt - 1, len(cfg.OPENET_RETRY_BACKOFF_SECONDS) - 1)
            ]
            log(
                f"OpenET network error on attempt "
                f"{attempt}/{cfg.OPENET_MAX_RETRIES}; "
                f"retrying in {wait_seconds}s..."
            )
            time.sleep(wait_seconds)
            continue

        if response.status_code == 200:
            break

        if response.status_code in transient_statuses:
            if attempt >= cfg.OPENET_MAX_RETRIES:
                raise RuntimeError(
                    f"OpenET multipolygon request failed for "
                    f"{start_date} -> {end_date} after "
                    f"{cfg.OPENET_MAX_RETRIES} attempts; "
                    f"HTTP {response.status_code}: "
                    f"{response.text[:2000]}"
                )

            wait_seconds = cfg.OPENET_RETRY_BACKOFF_SECONDS[
                min(attempt - 1, len(cfg.OPENET_RETRY_BACKOFF_SECONDS) - 1)
            ]
            log(
                f"OpenET server returned HTTP {response.status_code} "
                f"on attempt {attempt}/{cfg.OPENET_MAX_RETRIES}; "
                f"retrying in {wait_seconds}s..."
            )
            time.sleep(wait_seconds)
            continue

        # Non-transient errors such as 400/401/403/404/422 are not retried.
        raise RuntimeError(
            f"OpenET multipolygon request failed for "
            f"{start_date} -> {end_date}; HTTP {response.status_code}: "
            f"{response.text[:2000]}"
        )

    if response is None or response.status_code != 200:
        raise RuntimeError(
            f"OpenET request did not complete successfully for "
            f"{start_date} -> {end_date}."
        )

    obj = normalize_openet_response(response)
    df = openet_object_to_dataframe(obj)

    return standardize_openet_dataframe(
        df,
        start_date,
        end_date,
    )


def run_openet_asset_stage(
    start_date: str,
    end_date: str,
    stage_dir: Path,
    checkpoint_path: Path,
    prefix: str,
) -> pd.DataFrame:
    if not cfg.OPENET_ENABLED:
        return pd.DataFrame(
            columns=["Field_ID", "date", "eta_mm_day"]
        )

    asset_id = active_openet_asset_id()
    validate_openet_asset(asset_id)

    chunks = list(
        daterange_chunks(
            start_date,
            end_date,
            cfg.OPENET_DATE_CHUNK_DAYS,
        )
    )

    for chunk_start, chunk_end in tqdm(
        chunks,
        desc=f"{prefix} OpenET asset",
    ):
        output = stage_dir / (
            f"{prefix}_openet_asset_"
            f"{chunk_start.replace('-', '')}_"
            f"{chunk_end.replace('-', '')}.parquet"
        )

        checkpoint = load_checkpoint(checkpoint_path)

        if (
            cfg.RESUME_STAGE
            and output.exists()
            and openet_chunk_completed(
                checkpoint,
                prefix,
                chunk_start,
                chunk_end,
            )
        ):
            continue

        log(
            f"{prefix}: OpenET asset chunk "
            f"{chunk_start} -> {chunk_end}"
        )

        result = fetch_openet_asset_chunk(
            asset_id,
            chunk_start,
            chunk_end,
        )

        result.to_parquet(output, index=False)

        append_checkpoint(
            checkpoint_path,
            {
                "stage": "openet_asset",
                "prefix": prefix,
                "batch_num": pd.NA,
                "start_date": chunk_start,
                "end_date": chunk_end,
                "field_id": pd.NA,
                "status": "done",
                "updated_at": datetime.now().isoformat(),
            },
        )

        time.sleep(cfg.OPENET_SLEEP_SECONDS)

    combined = combine_parquets(stage_dir)

    if not combined.empty:
        combined["Field_ID"] = pd.to_numeric(
            combined["Field_ID"],
            errors="raise",
        ).astype("int64")

        combined["date"] = pd.to_datetime(
            combined["date"],
            errors="raise",
        )

        combined["eta_mm_day"] = pd.to_numeric(
            combined["eta_mm_day"],
            errors="coerce",
        )

        combined = (
            combined
            .drop_duplicates(["Field_ID", "date"])
            .sort_values(["Field_ID", "date"])
            .reset_index(drop=True)
        )

    return combined


# ============================================================
# Final tables
# ============================================================

def build_daily_table(
    gridmet: pd.DataFrame,
    openet: pd.DataFrame,
) -> pd.DataFrame:
    if gridmet.empty:
        raise RuntimeError("GRIDMET produced no daily records.")

    daily = gridmet.copy()
    daily["date"] = pd.to_datetime(daily["date"], errors="raise")
    daily["Field_ID"] = pd.to_numeric(
        daily["Field_ID"],
        errors="raise",
    ).astype("int64")

    if openet.empty:
        daily["eta_mm_day"] = pd.NA
    else:
        eta = openet[["Field_ID", "date", "eta_mm_day"]].copy()

        eta["date"] = pd.to_datetime(
            eta["date"],
            errors="raise",
        )

        eta["Field_ID"] = pd.to_numeric(
            eta["Field_ID"],
            errors="raise",
        ).astype("int64")

        daily = daily.merge(
            eta,
            on=["Field_ID", "date"],
            how="left",
            validate="one_to_one",
        )

    for column in NUMERIC_DAILY_COLUMNS:
        daily[column] = pd.to_numeric(
            daily[column],
            errors="coerce",
        )

    if cfg.OPENET_ENABLED:
        expected = daily[["Field_ID", "date"]]
        received = daily.loc[
            daily["eta_mm_day"].notna(),
            ["Field_ID", "date"],
        ]

        if received.empty:
            raise RuntimeError(
                "OpenET is enabled, but no ETa values were joined."
            )

        # Do not silently accept complete ET failure.
        coverage = len(received) / len(expected)
        log(f"OpenET ETa join coverage: {coverage:.2%}")

        if coverage < 0.95:
            raise RuntimeError(
                f"OpenET ETa coverage is only {coverage:.2%}. "
                "Pipeline stopped before generating final portal tables."
            )

    daily["year"] = daily["date"].dt.year.astype("int32")

    daily = daily[
        [
            "Field_ID",
            "year",
            "date",
            "tmin_c",
            "tmax_c",
            "tmean_c",
            "precip_mm",
            "srad_mj_m2_day",
            "vpd_kpa",
            "eto_mm_day",
            "eta_mm_day",
        ]
    ]

    return (
        daily
        .sort_values(["Field_ID", "date"])
        .reset_index(drop=True)
    )


def build_5d_chart_table(daily: pd.DataFrame) -> pd.DataFrame:
    columns = [
        "Field_ID",
        "year",
        "window_end_date",
        "tmean_5d_avg_c",
        "tmin_5d_avg_c",
        "tmax_5d_avg_c",
        "precip_5d_total_mm",
        "srad_5d_total_mj_m2",
        "vpd_5d_avg_kpa",
        "eto_5d_total_mm",
        "eta_5d_total_mm",
    ]

    if daily.empty:
        return pd.DataFrame(columns=columns)

    frames = []

    for field_id, group in daily.groupby(
        "Field_ID",
        sort=False,
    ):
        group = group.sort_values("date").copy()

        frames.append(
            pd.DataFrame(
                {
                    "Field_ID": field_id,
                    "year": group["date"].dt.year.astype("int32"),
                    "window_end_date": group["date"],
                    "tmean_5d_avg_c": (
                        group["tmean_c"]
                        .rolling(5, min_periods=5)
                        .mean()
                    ),
                    "tmin_5d_avg_c": (
                        group["tmin_c"]
                        .rolling(5, min_periods=5)
                        .mean()
                    ),
                    "tmax_5d_avg_c": (
                        group["tmax_c"]
                        .rolling(5, min_periods=5)
                        .mean()
                    ),
                    "precip_5d_total_mm": (
                        group["precip_mm"]
                        .rolling(5, min_periods=5)
                        .sum()
                    ),
                    # Column names are retained for portal compatibility.
                    # Scientific operation: 5-day MEAN.
                    "srad_5d_total_mj_m2": (
                        group["srad_mj_m2_day"]
                        .rolling(5, min_periods=5)
                        .mean()
                    ),
                    "vpd_5d_avg_kpa": (
                        group["vpd_kpa"]
                        .rolling(5, min_periods=5)
                        .mean()
                    ),
                    # Portal-compatible legacy names; scientific operation:
                    # 5-day MEAN for ET rate.
                    "eto_5d_total_mm": (
                        group["eto_mm_day"]
                        .rolling(5, min_periods=5)
                        .mean()
                    ),
                    "eta_5d_total_mm": (
                        group["eta_mm_day"]
                        .rolling(5, min_periods=5)
                        .mean()
                    ),
                }
            )
        )

    result = pd.concat(frames, ignore_index=True)

    result = result.dropna(
        subset=["tmean_5d_avg_c"]
    )

    result["Field_ID"] = result["Field_ID"].astype("int64")
    result["window_end_date"] = pd.to_datetime(
        result["window_end_date"]
    )

    return result[columns]


def build_current_card_table(
    daily: pd.DataFrame,
) -> pd.DataFrame:
    columns = [
        "Field_ID",
        "current_date",
        "tmin_c",
        "tmax_c",
        "tmean_c",
        "precip_mm",
        "srad_mj_m2_day",
        "vpd_kpa",
        "eto_mm_day",
        "eta_mm_day",
        "p_minus_eto_7d_mm",
    ]

    if daily.empty:
        return pd.DataFrame(columns=columns)

    latest = daily["date"].max()
    first = latest - pd.Timedelta(days=6)

    # Current cards use values from the latest available day.
    last_day = daily.loc[
        daily["date"].eq(latest),
        [
            "Field_ID",
            "date",
            "tmin_c",
            "tmax_c",
            "tmean_c",
            "precip_mm",
            "srad_mj_m2_day",
            "vpd_kpa",
            "eto_mm_day",
            "eta_mm_day",
        ],
    ].rename(
        columns={"date": "current_date"}
    )

    # Only climate-water balance uses a 7-day accumulation.
    window = daily.loc[
        daily["date"].between(first, latest)
    ]

    # Require a COMPLETE 7-day window for the water-balance card.
    # pandas sum() normally turns an all-NULL group into 0, which can create
    # a scientifically false "0 mm" balance. Here we explicitly require all
    # seven daily values for both precipitation and ETo.
    balance = (
        window
        .groupby("Field_ID", as_index=False)
        .agg(
            precip_7d_total_mm=(
                "precip_mm",
                lambda s: s.sum(min_count=7),
            ),
            eto_7d_total_mm=(
                "eto_mm_day",
                lambda s: s.sum(min_count=7),
            ),
            valid_dates_7d=("date", "nunique"),
        )
    )

    complete_7d = (
        balance["valid_dates_7d"].eq(7)
        & balance["precip_7d_total_mm"].notna()
        & balance["eto_7d_total_mm"].notna()
    )

    balance["p_minus_eto_7d_mm"] = pd.NA
    balance.loc[
        complete_7d,
        "p_minus_eto_7d_mm",
    ] = (
        balance.loc[complete_7d, "precip_7d_total_mm"]
        - balance.loc[complete_7d, "eto_7d_total_mm"]
    )

    # Keep the portal schema unchanged.
    balance = balance[
        [
            "Field_ID",
            "precip_7d_total_mm",
            "eto_7d_total_mm",
            "p_minus_eto_7d_mm",
        ]
    ]

    cards = last_day.merge(
        balance[["Field_ID", "p_minus_eto_7d_mm"]],
        on="Field_ID",
        how="left",
        validate="one_to_one",
    )

    cards["Field_ID"] = cards["Field_ID"].astype("int64")
    cards["current_date"] = pd.to_datetime(
        cards["current_date"]
    )

    # p_minus_eto_7d_mm may be NULL only when a complete 7-day weather window
    # is genuinely unavailable. It must never be manufactured as zero because
    # precipitation/ETo were missing.
    cards["p_minus_eto_7d_mm"] = pd.to_numeric(
        cards["p_minus_eto_7d_mm"],
        errors="coerce",
    )

    return cards[columns]


# ============================================================
# Main
# ============================================================

def main() -> None:
    validate_openet_token()
    ensure_ee()

    hist_start, hist_end, curr_start, curr_end = selected_dates()

    log(f"Historical period: {hist_start} to {hist_end}")
    log(f"Current period: {curr_start} to {curr_end}")
    log(f"TEST_MODE = {cfg.TEST_MODE}")

    fields = load_fields()

    if cfg.TEST_MODE:
        fields = fields.head(cfg.TEST_FIELD_COUNT).copy()
        log(
            f"TEST_MODE active: using only {len(fields)} fields."
        )

    # --------------------------
    # Historical
    # --------------------------
    log("Running GRIDMET historical stage...")

    gridmet_hist = run_gridmet_stage(
        fields,
        hist_start,
        hist_end,
        cfg.GRIDMET_HIST_STAGE_DIR,
        cfg.GRIDMET_HIST_CHECKPOINT,
        "hist",
    )

    validate_gridmet_output(
        gridmet_hist,
        "Historical",
    )

    gridmet_hist.to_parquet(
        cfg.GRIDMET_HIST_PARQUET,
        index=False,
    )

    log("Running OpenET historical ASSET stage...")

    openet_hist = run_openet_asset_stage(
        hist_start,
        hist_end,
        cfg.OPENET_HIST_STAGE_DIR,
        cfg.OPENET_HIST_CHECKPOINT,
        "hist",
    )

    openet_hist.to_parquet(
        cfg.OPENET_HIST_PARQUET,
        index=False,
    )

    log("Building historical 5-day chart table...")

    daily_hist = build_daily_table(
        gridmet_hist,
        openet_hist,
    )

    build_5d_chart_table(
        daily_hist
    ).to_parquet(
        cfg.CHART_HIST_5D_PARQUET,
        index=False,
    )

    # --------------------------
    # Current
    # --------------------------
    log("Running GRIDMET current stage...")

    gridmet_current = run_gridmet_stage(
        fields,
        curr_start,
        curr_end,
        cfg.GRIDMET_CURR_STAGE_DIR,
        cfg.GRIDMET_CURR_CHECKPOINT,
        "curr",
    )

    validate_gridmet_output(
        gridmet_current,
        "Current",
    )

    gridmet_current.to_parquet(
        cfg.GRIDMET_CURR_PARQUET,
        index=False,
    )

    log("Running OpenET current ASSET stage...")

    openet_current = run_openet_asset_stage(
        curr_start,
        curr_end,
        cfg.OPENET_CURR_STAGE_DIR,
        cfg.OPENET_CURR_CHECKPOINT,
        "curr",
    )

    openet_current.to_parquet(
        cfg.OPENET_CURR_PARQUET,
        index=False,
    )

    log("Building current daily table...")

    daily_current = build_daily_table(
        gridmet_current,
        openet_current,
    )

    daily_current.to_parquet(
        cfg.DAILY_CURR_PARQUET,
        index=False,
    )

    log("Building current 5-day chart table...")

    build_5d_chart_table(
        daily_current
    ).to_parquet(
        cfg.CHART_CURR_5D_PARQUET,
        index=False,
    )

    log("Building current card table...")

    build_current_card_table(
        daily_current
    ).to_parquet(
        cfg.CARD_CURR_PARQUET,
        index=False,
    )

    log("Weather pipeline completed successfully.")


if __name__ == "__main__":
    main()
