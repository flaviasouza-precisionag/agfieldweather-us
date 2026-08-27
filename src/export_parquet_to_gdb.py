from pathlib import Path
import tempfile

import arcpy
import pandas as pd

import config as cfg


TABLES = [
    (cfg.CARD_CURR_PARQUET, "us_ms_weather_card_2026_current"),
    (cfg.CHART_HIST_5D_PARQUET, "us_ms_weather_chart_2021_2025_5d"),
    (cfg.CHART_CURR_5D_PARQUET, "us_ms_weather_chart_2026_5d"),
    (cfg.DAILY_CURR_PARQUET, "us_ms_weather_chart_2026_daily"),
]


def prepare_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    result = df.copy()

    if "Field_ID" in result.columns:
        # ArcGIS portal compatibility: Field_ID must be DOUBLE in the GDB.
        result["Field_ID"] = pd.to_numeric(
            result["Field_ID"],
            errors="raise",
        ).astype("float64")

    if "year" in result.columns:
        result["year"] = pd.to_numeric(
            result["year"],
            errors="raise",
        ).astype("int32")

    for column in ("date", "current_date", "window_end_date"):
        if column in result.columns:
            result[column] = pd.to_datetime(result[column], errors="raise")

    excluded = {
        "Field_ID",
        "year",
        "date",
        "current_date",
        "window_end_date",
    }
    for column in result.columns:
        if column not in excluded:
            result[column] = pd.to_numeric(
                result[column],
                errors="coerce",
            ).astype("float64")

    return result


def replace_table(csv_path: Path, table_name: str) -> None:
    destination = str(cfg.GDB_PATH / table_name)

    if arcpy.Exists(destination):
        arcpy.management.Delete(destination)

    arcpy.conversion.TableToTable(
        str(csv_path),
        str(cfg.GDB_PATH),
        table_name,
    )


def main() -> None:
    arcpy.env.overwriteOutput = True

    if not arcpy.Exists(str(cfg.GDB_PATH)):
        raise FileNotFoundError(f"Geodatabase not found: {cfg.GDB_PATH}")

    with tempfile.TemporaryDirectory() as temp:
        temp_dir = Path(temp)

        for parquet_path, table_name in TABLES:
            if not parquet_path.exists():
                raise FileNotFoundError(
                    f"Required final parquet not found: {parquet_path}"
                )

            print(f"Exporting {table_name}...")
            dataframe = prepare_dataframe(pd.read_parquet(parquet_path))
            csv_path = temp_dir / f"{table_name}.csv"
            dataframe.to_csv(csv_path, index=False)
            replace_table(csv_path, table_name)

    print("All weather tables were exported successfully.")


if __name__ == "__main__":
    main()
