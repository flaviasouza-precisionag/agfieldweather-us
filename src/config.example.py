from pathlib import Path
import os

# AgFieldWeather-US public configuration template
COUNTRY = os.getenv("AGFW_COUNTRY", "US")
STATE = os.getenv("AGFW_STATE", "MS")
EE_PROJECT = os.getenv("EE_PROJECT", "your-earth-engine-project")

FIELDS_GDB = Path(os.getenv("AGFW_FIELDS_GDB", r"./data/fields.gdb"))
FIELDS_LAYER = os.getenv("AGFW_FIELDS_LAYER", "fields")
FIELD_ID_COLUMN = os.getenv("AGFW_FIELD_ID_COLUMN", "Field_ID")

WEATHER_ROOT = Path(os.getenv("AGFW_OUTPUT_DIR", r"./outputs"))
GDB_PATH = WEATHER_ROOT / "agfieldweather_us.gdb"

PARQUET_DIR = WEATHER_ROOT / "parquet"
STAGING_DIR = WEATHER_ROOT / "staging"
CHECKPOINT_DIR = WEATHER_ROOT / "checkpoints"
LOG_DIR = WEATHER_ROOT / "logs"

GRIDMET_HIST_STAGE_DIR = STAGING_DIR / "gridmet_hist"
GRIDMET_CURR_STAGE_DIR = STAGING_DIR / "gridmet_current"
OPENET_HIST_STAGE_DIR = STAGING_DIR / "openet_asset_hist"
OPENET_CURR_STAGE_DIR = STAGING_DIR / "openet_asset_current"

for folder in (
    PARQUET_DIR, STAGING_DIR, CHECKPOINT_DIR, LOG_DIR,
    GRIDMET_HIST_STAGE_DIR, GRIDMET_CURR_STAGE_DIR,
    OPENET_HIST_STAGE_DIR, OPENET_CURR_STAGE_DIR,
):
    folder.mkdir(parents=True, exist_ok=True)

GRIDMET_HIST_PARQUET = PARQUET_DIR / "gridmet_daily_historical.parquet"
GRIDMET_CURR_PARQUET = PARQUET_DIR / "gridmet_daily_current.parquet"
OPENET_HIST_PARQUET = PARQUET_DIR / "openet_daily_historical.parquet"
OPENET_CURR_PARQUET = PARQUET_DIR / "openet_daily_current.parquet"

DAILY_CURR_PARQUET = PARQUET_DIR / "weather_chart_current_daily.parquet"
CHART_HIST_5D_PARQUET = PARQUET_DIR / "weather_chart_historical_5d.parquet"
CHART_CURR_5D_PARQUET = PARQUET_DIR / "weather_chart_current_5d.parquet"
CARD_CURR_PARQUET = PARQUET_DIR / "weather_card_current.parquet"

GRIDMET_HIST_CHECKPOINT = CHECKPOINT_DIR / "gridmet_hist_checkpoint.csv"
GRIDMET_CURR_CHECKPOINT = CHECKPOINT_DIR / "gridmet_current_checkpoint.csv"
OPENET_HIST_CHECKPOINT = CHECKPOINT_DIR / "openet_asset_hist_checkpoint.csv"
OPENET_CURR_CHECKPOINT = CHECKPOINT_DIR / "openet_asset_current_checkpoint.csv"

HIST_START = os.getenv("AGFW_HIST_START", "2021-01-01")
HIST_END = os.getenv("AGFW_HIST_END", "2025-12-31")
CURR_START = os.getenv("AGFW_CURR_START", "2026-01-01")
CURR_END = os.getenv("AGFW_CURR_END", "2026-12-31")

GRIDMET_COLLECTION = "IDAHO_EPSCOR/GRIDMET"
GRIDMET_NATIVE_SCALE = 4638.3
GRIDMET_REDUCTION_SCALE = 500
GRIDMET_TILE_SCALE = 4
DATE_CHUNK_DAYS = 7
FIELD_BATCH_SIZE = 100

OPENET_ENABLED = True
OPENET_API_TOKEN = os.getenv("OPENET_API_TOKEN", "")
OPENET_BASE_URL = "https://openet-api.org"
OPENET_TIMEOUT_SECONDS = 600
OPENET_SLEEP_SECONDS = 0.5
OPENET_MAX_RETRIES = 5
OPENET_RETRY_BACKOFF_SECONDS = [10, 20, 40, 80, 120]
OPENET_VERSION = 2.1

OPENET_TEST_ASSET_ID = os.getenv(
    "OPENET_TEST_ASSET_ID",
    f"projects/{EE_PROJECT}/assets/agfieldweather_{COUNTRY.lower()}_{STATE.lower()}_test100",
)
OPENET_FULL_ASSET_ID = os.getenv("OPENET_FULL_ASSET_ID", "")
OPENET_ASSET_ATTRIBUTE = FIELD_ID_COLUMN
OPENET_DATE_CHUNK_DAYS = 7
RESUME_STAGE = True

TEST_MODE = os.getenv("AGFW_TEST_MODE", "true").lower() == "true"
TEST_FIELD_COUNT = int(os.getenv("AGFW_TEST_FIELD_COUNT", "100"))
TEST_HIST_START = os.getenv("AGFW_TEST_HIST_START", "2021-01-01")
TEST_HIST_END = os.getenv("AGFW_TEST_HIST_END", "2021-01-14")
TEST_CURR_START = os.getenv("AGFW_TEST_CURR_START", "2026-01-01")
TEST_CURR_END = os.getenv("AGFW_TEST_CURR_END", "2026-01-14")
