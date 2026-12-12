# DSO model library

Containerized models for the DSO model catalog. Each model folder holds the code, tests, a Dockerfile, the Tapis
app definition (`app.json`), its entry point (`run.sh`) and its catalog record (`model.yaml`).

| Model | What it does | Readiness |
|---|---|---|
| [debris-volume](models/debris-volume) | Labels pre-fire houses burned, standing or unclear from a post-fire surface survey and pre-fire lidar; measures volumes | runs on sample; checked locally on the Marshall Fire survey (51 burned, 59 standing, 5 unclear) |
| [incore-dislocation](models/incore-dislocation) | Households dislocated by building damage, with IN-CORE's housing unit allocation and population dislocation (pyincore, offline) | runs on sample (synthetic tables) |

`debris-volume`'s `buildings.geojson` is `incore-dislocation`'s `buildings` input, so the two chain directly.

## Run the tests

Each model's tests use only synthetic data and Python's `unittest`:

```
cd models/debris-volume && PYTHONPATH=src python -m unittest discover -s tests
cd models/incore-dislocation/tests && HOME=$(mktemp -d) PYTHONPATH=../src python -m unittest test_dislocation
```

The first needs `numpy` and `rasterio`; the second needs `pyincore==1.23.0` and `requests`. The exact versions and
hashes the images use are in each model's `requirements.lock`.

## Build an image

Images target `ls6` (x86-64 Linux):

```
docker build --platform linux/amd64 -t dso-debris-volume:local models/debris-volume
```

## Register in the DYNAMO catalog

`tools/register.py` reads each `model.yaml` and `registry/standard_variables.yaml` and writes the catalog calls, in
order, to `register-plan/` (one JSON file each). It sends nothing: the calls are made through the DYNAMO MCP server
(`create_standard_variable`, `create_model`, `create_etl_app_piece`), which dry-runs by default. Needs PyYAML.

```
python tools/register.py            # all models
python tools/register.py --only debris-volume
```

Each model gets a catalog entry (`create_model`) and a pipeline step bound to its Tapis app
(`create_etl_app_piece`). No flow is registered: the models are linked by shared standard variables, and DYNAMO
proposes the chain from a target variable (`propose_for_flow`). `registry/manifest.json` lists what has been
created in the catalog, for rollback.

## Data rule

Survey data, lidar products and household-level data never go into this repository or an image. Tests use
synthetic data only; real inputs are staged on the system where the job runs.

## License

MIT (see `LICENSE`). Third-party code in the images keeps its own license; each model's `NOTICE` lists it
(`incore-dislocation` runs pyincore, MPL-2.0). Building footprints used as job inputs, such as Microsoft's US
Building Footprints, carry their own license (ODbL) and are not stored here.
