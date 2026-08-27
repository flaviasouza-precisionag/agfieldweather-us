import time

import ee
import geopandas as gpd
import pandas as pd

import config as cfg


OPENET_READER = "group:openet@googlegroups.com"


def log(message: str) -> None:
    print(message, flush=True)


def ensure_ee() -> None:
    try:
        ee.Initialize(project=cfg.EE_PROJECT)
    except Exception:
        ee.Authenticate()
        ee.Initialize(project=cfg.EE_PROJECT)


def geometry_to_ee(geometry):
    import json

    geojson = json.loads(
        gpd.GeoSeries([geometry], crs="EPSG:4326").to_json()
    )["features"][0]["geometry"]

    return ee.Geometry(geojson)


def build_test_feature_collection():
    gdf = gpd.read_file(
        cfg.FIELDS_GDB,
        layer=cfg.FIELDS_LAYER,
    )

    if cfg.FIELD_ID_COLUMN not in gdf.columns:
        raise KeyError(
            f"{cfg.FIELD_ID_COLUMN} not found in field layer."
        )

    gdf = gdf.loc[
        gdf.geometry.notna() & ~gdf.geometry.is_empty
    ].copy()

    gdf[cfg.FIELD_ID_COLUMN] = pd.to_numeric(
        gdf[cfg.FIELD_ID_COLUMN],
        errors="raise",
    ).astype("int64")

    gdf = gdf.to_crs("EPSG:4326")

    # Must match weather_pipeline.py TEST_MODE selection exactly.
    gdf = gdf.head(cfg.TEST_FIELD_COUNT).copy()

    log(f"Preparing {len(gdf)} test fields...")

    features = []

    for _, row in gdf.iterrows():
        features.append(
            ee.Feature(
                geometry_to_ee(row.geometry),
                {
                    cfg.FIELD_ID_COLUMN:
                    int(row[cfg.FIELD_ID_COLUMN])
                },
            )
        )

    return ee.FeatureCollection(features)


def asset_exists(asset_id: str) -> bool:
    try:
        ee.data.getAsset(asset_id)
        return True
    except Exception:
        return False


def wait_for_task(task) -> None:
    task.start()
    log(f"Earth Engine task started: {task.id}")

    while True:
        status = task.status()
        state = status.get("state")

        log(f"Asset upload status: {state}")

        if state == "COMPLETED":
            return

        if state in ("FAILED", "CANCELLED"):
            raise RuntimeError(
                f"Earth Engine asset upload failed: {status}"
            )

        time.sleep(5)


def share_with_openet(asset_id: str) -> None:
    acl = ee.data.getAssetAcl(asset_id)

    readers = list(acl.get("readers", []))

    if OPENET_READER not in readers:
        readers.append(OPENET_READER)

    updated_acl = {
        "owners": acl.get("owners", []),
        "writers": acl.get("writers", []),
        "readers": readers,
        "all_users_can_read": acl.get(
            "all_users_can_read",
            False,
        ),
    }

    ee.data.setAssetAcl(
        asset_id,
        updated_acl,
    )

    log(
        "Asset shared READ-only with "
        "openet@googlegroups.com."
    )


def main() -> None:
    ensure_ee()

    asset_id = cfg.OPENET_TEST_ASSET_ID

    if asset_exists(asset_id):
        log(f"Test asset already exists: {asset_id}")
    else:
        fc = build_test_feature_collection()

        task = ee.batch.Export.table.toAsset(
            collection=fc,
            description="cropvista_weather_test100",
            assetId=asset_id,
        )

        wait_for_task(task)

        if not asset_exists(asset_id):
            raise RuntimeError(
                "Earth Engine reported completion, but the "
                "asset could not be found."
            )

        log(f"Asset created: {asset_id}")

    share_with_openet(asset_id)

    info = ee.data.getAsset(asset_id)

    log("READY.")
    log(f"Asset ID: {asset_id}")
    log(f"Asset type: {info.get('type')}")
    log(
        "Now run: python weather_pipeline.py"
    )


if __name__ == "__main__":
    main()
