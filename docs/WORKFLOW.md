# Workflow — AgFieldWeather-US

1. Load and validate field boundaries.
2. Reproject field polygons to EPSG:4326.
3. Select test or production date windows.
4. Process gridMET by field batch and date chunk.
5. Validate required gridMET values.
6. Save intermediate gridMET Parquet.
7. Validate OpenET Earth Engine asset.
8. Query OpenET by date chunk.
9. Follow Earth Engine result URLs using authenticated EE credentials.
10. Standardize OpenET response schema.
11. Join gridMET and OpenET on `Field_ID + date`.
12. Check ETa join coverage.
13. Build daily output table.
14. Build rolling 5-day chart table.
15. Build latest-date current card.
16. Compute 7-day P − ETo only for complete windows.
17. Save Parquet products.
18. Optionally export portal tables to an ArcGIS geodatabase.
