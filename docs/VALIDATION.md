# Validation

This repository reflects the logic used in a controlled 100-field technical
validation.

Checks include:
- no NULL required gridMET weather values;
- OpenET response schema validation;
- OpenET field/date join coverage checks;
- de-duplication of `Field_ID + date`;
- complete-window temporal statistics;
- no false zero generation from missing weather data.

The included examples demonstrate the output schema and are not a benchmark
dataset.
