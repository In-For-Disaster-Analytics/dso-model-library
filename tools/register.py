"""Turn the models' catalog records into the DYNAMO catalog calls that register them.

Reads registry/standard_variables.yaml and models/<name>/model.yaml and writes one JSON file per catalog call, in
the order they must run, to the plan folder (default register-plan/). Each file is {"tool", "args", "creates"}:
`tool` is a DYNAMO tool server tool and `args` its arguments without dry_run, confirm or token.

Each model is registered twice, for two readers:
  * create_model: the catalog entry people and the agent find when they search for models;
  * create_etl_app_piece: the pipeline step a flow runs, bound to the model's Tapis app (catalog ETL process,
    runtime_kind tapis_app). The catalog does not let signed-in users bind a model configuration to a Tapis app
    (tapis_app_id is select-only for them), so the step, not the configuration, carries the binding.
No flow is registered here. Joining the steps is DYNAMO's job: from a problem's target variable, propose_for_flow
finds the step that produces it and what its inputs need, and so on back to data (the shared standard variables are
the links); whoever runs it builds, checks and plans that flow.

This script sends nothing. The calls go through the DYNAMO tool server, which dry-runs by default and writes only
with confirm=true and catalog writes switched on; each create reports an entry that already exists and changes
nothing, so the whole plan can be re-run.

Usage: python tools/register.py [--plan-dir DIR] [--only debris-volume]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

ROOT = Path(__file__).resolve().parents[1]
ID_PREFIX = "https://w3id.org/okn/i/mint/"
ETL_PREFIX = ID_PREFIX + "etl/"
REPO_URL = "https://github.com/In-For-Disaster-Analytics/dso-model-library"
MODELS = ["debris-volume", "incore-dislocation"]
FORMATS = {"GeoTIFF": "tif", "GeoJSON": "geojson", "JSON": "json", "CSV": "csv"}


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "item"


def load_yaml(path: Path) -> Any:
    with path.open() as handle:
        return yaml.safe_load(handle)


def data_type(value: Any) -> str:
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "int"
    if isinstance(value, float):
        return "float"
    return "string"


SCHEMA_TYPES = {"boolean": "boolean", "int": "integer", "float": "number", "string": "string"}


def one_line(text: Any) -> str:
    return " ".join(str(text).split())


def usage_notes(record: Dict[str, Any]) -> str:
    app = record["tapis_app"]
    lines = [f"Readiness: {record['readiness']}.",
             f"Tapis app {app['id']} {app['version']} on {app['system']}, queue {app['queue']}; in a flow it runs "
             f"as the pipeline step {step_id(record)}."]
    for case in record.get("validation") or []:
        when = f" ({one_line(case['date'])})" if case.get("date") else ""
        lines.append(f"Checked: {case['case']}{when}: {one_line(case['result'])}")
    return " ".join(lines)


def step_id(record: Dict[str, Any]) -> str:
    return ETL_PREFIX + record["tapis_app"]["id"]


def flow_inputs(record: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The inputs the pipeline step takes: every input but optional ones a flow never supplies."""
    return [item for item in record["inputs"] if item.get("in_flow", True)]


def io_spec(item: Dict[str, Any], kind: str) -> Dict[str, Any]:
    name = item["app_input_name"] if kind == "input" else item["archived_file"]
    description = f"Unit: {item['unit']}."
    if item.get("source"):
        description += " Source: " + one_line(item["source"])
    spec = {"label": name, "format": FORMATS[item["format"]], "description": description,
            "standard_variable_id": item["standard_variable"]}
    if kind == "input":
        spec["app_input_name"] = item["app_input_name"]
        spec["is_optional"] = bool(item.get("optional", False))
    else:
        spec["archived_file"] = item["archived_file"]
    return spec


def model_call(folder: str, record: Dict[str, Any]) -> Dict[str, Any]:
    upstream = record["upstream"]
    params = []
    for p in record.get("parameters") or []:
        param = {"label": p["name"], "default_value": p.get("default"), "data_type": data_type(p.get("default"))}
        bits = [p.get("description"), f"Unit: {p['unit']}." if p.get("unit") else None]
        if any(bits):
            param["description"] = " ".join(b for b in bits if b)
        params.append(param)
    commit = upstream.get("commit", "main") if upstream.get("source", "").startswith("this repository") else "main"
    args = {
        "label": record["label"],
        "description": one_line(record["description"]),
        "version_label": f"{record['label']} {record['version']}",
        "license": record["license"],
        "website": REPO_URL,
        "container_image": f"{record['container']['image']}@{record['container']['digest']}",
        "component_location": f"{REPO_URL}/tree/{commit}/models/{folder}",
        "inputs": [io_spec(i, "input") for i in record["inputs"]],
        "outputs": [io_spec(o, "output") for o in record["outputs"]],
        "parameters": params,
        "keywords": record.get("keywords") or [],
        "usage_notes": usage_notes(record),
    }
    slug = slugify(record["label"])
    creates = [ID_PREFIX + slug, ID_PREFIX + f"{slug}-1", ID_PREFIX + f"{slug}-cfg"]
    creates += [ID_PREFIX + f"{slug}-input-{slugify(i['label'])}" for i in args["inputs"]]
    creates += [ID_PREFIX + f"{slug}-output-{slugify(o['label'])}" for o in args["outputs"]]
    return {"tool": "create_model", "model": folder, "args": args, "creates": creates}


def step_call(folder: str, record: Dict[str, Any]) -> Dict[str, Any]:
    app = record["tapis_app"]
    properties = {}
    for p in record.get("parameters") or []:
        prop = {"type": SCHEMA_TYPES[data_type(p.get("default"))], "default": p.get("default")}
        bits = [p.get("description"), f"Unit: {p['unit']}." if p.get("unit") else None]
        if any(bits):
            prop["description"] = " ".join(b for b in bits if b)
        properties[p["name"]] = prop
    args = {
        "label": f"{record['label']} (Tapis app {app['id']})",
        "description": one_line(record["description"]),
        "tapis_app_id": app["id"],
        "tapis_app_version": app["version"],
        "process_id": step_id(record),
        "version": record["version"],
        "inputs": [{"standard_variable_uri": ID_PREFIX + i["standard_variable"], "format": FORMATS[i["format"]],
                    "app_input": i["app_input_name"]} for i in flow_inputs(record)],
        "outputs": [{"standard_variable_uri": ID_PREFIX + o["standard_variable"], "format": FORMATS[o["format"]],
                     "archived_file": o["archived_file"]} for o in record["outputs"]],
        # The app's own argument names double as the run arguments (Tapis appArgs by name).
        "app_args": {name: name for name in properties},
        "parameters": {"properties": properties},
        "container_image": f"{record['container']['image']}@{record['container']['digest']}",
        "source_code_url": f"{REPO_URL}/tree/{record['upstream'].get('commit', 'main')}/models/{folder}",
    }
    return {"tool": "create_etl_app_piece", "model": folder, "args": args, "creates": [step_id(record)]}


def build(only: Optional[List[str]]) -> List[Dict[str, Any]]:
    variables = load_yaml(ROOT / "registry" / "standard_variables.yaml")
    records = {m: load_yaml(ROOT / "models" / m / "model.yaml") for m in MODELS}
    chosen = only or MODELS
    used: List[str] = []
    for folder in chosen:
        for item in records[folder]["inputs"] + records[folder]["outputs"]:
            sv = item["standard_variable"]
            if sv not in variables:
                sys.exit(f"{folder}: standard variable {sv} is not defined in registry/standard_variables.yaml")
            if sv not in used:
                used.append(sv)
    calls: List[Dict[str, Any]] = []
    for sv in used:
        entry = variables[sv]
        if entry.get("existing"):
            calls.append({"tool": "check_exists", "args": {"variable_id": ID_PREFIX + sv}, "creates": []})
        else:
            calls.append({"tool": "create_standard_variable", "args": {
                "label": sv, "variable_id": sv, "description": one_line(entry["description"])},
                "creates": [ID_PREFIX + sv]})
    calls += [model_call(folder, records[folder]) for folder in chosen]
    calls += [step_call(folder, records[folder]) for folder in chosen]
    return calls


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--plan-dir", type=Path, default=ROOT / "register-plan")
    parser.add_argument("--only", action="append", choices=MODELS, help="plan only these models (repeatable)")
    args = parser.parse_args()
    calls = build(args.only)
    args.plan_dir.mkdir(parents=True, exist_ok=True)
    for old in args.plan_dir.glob("*.json"):
        old.unlink()
    for number, call in enumerate(calls, start=1):
        name = call["tool"] + (f"-{call['model']}" if call.get("model") else "")
        if call["tool"] in ("create_standard_variable", "check_exists"):
            name += "-" + call["args"]["variable_id"].rsplit("/", 1)[-1]
        (args.plan_dir / f"{number:02d}-{name}.json").write_text(json.dumps(call, indent=2) + "\n")
        print(f"{number:02d} {call['tool']:<26} {', '.join(call['creates']) or '-'}")


if __name__ == "__main__":
    main()
