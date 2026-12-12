"""incore-dislocation: households dislocated by building damage, using IN-CORE's housing unit allocation and
population dislocation analyses (pyincore, offline) on debris-volume's buildings.

Burned buildings are given complete damage and standing buildings none; unclear buildings are left out and counted.
Every input is a local file: no IN-CORE account or network access is used.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile

import pandas as pd

from . import __version__
from .prepare import address_points, assign_blocks, building_damage, load_buildings, units_in_blocks

VALUE_LOSS_TYPE = "incore:valuLossParam"  # spelled this way in pyincore's PopulationDislocation spec
# Bai, Hueste and Gardoni (2009) Table 9 as Beta parameters; see params/README.md for the derivation.
DEFAULT_VALUE_LOSS = os.environ.get("INCORE_DISLOCATION_VALUE_LOSS") or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "..", "params", "value_loss_bai2009.csv")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="incore-dislocation", description=__doc__.splitlines()[0])
    p.add_argument("--buildings", required=True, help="buildings.geojson from debris-volume")
    p.add_argument("--blocks", required=True, help="Census block polygons (GeoJSON/shapefile) of the same decade "
                                                   "as the housing unit inventory")
    p.add_argument("--block-id-field", default=None, help="block id column in --blocks (default: detected)")
    p.add_argument("--housing-units", required=True, help="housing unit inventory CSV (incore:housingUnitInventory)")
    p.add_argument("--block-groups", required=True, help="block group data CSV (incore:blockGroupData)")
    p.add_argument("--value-loss", default=DEFAULT_VALUE_LOSS,
                   help="value loss parameters CSV (incore:valueLossParam); default: Bai et al. 2009 Table 9")
    p.add_argument("--seed", type=int, default=1111)
    p.add_argument("--iterations", type=int, default=10, help="allocation and dislocation draws, seed, seed+1, ...")
    p.add_argument("--output-dir", default=os.environ.get("_tapisExecSystemOutputDir", "output"))
    return p


def run_iteration(client, seed: int, work: str, bld_path: str, hu_path: str, ap_path: str, dmg_path: str,
                  bg_path: str, vl_path: str) -> pd.DataFrame:
    from pyincore import Dataset
    from pyincore.analyses.housingunitallocation import HousingUnitAllocation
    from pyincore.analyses.populationdislocation import PopulationDislocation

    hua = HousingUnitAllocation(client)
    hua.set_input_dataset("buildings", Dataset.from_file(bld_path, "ergo:buildingInventoryVer6"))
    hua.set_input_dataset("housing_unit_inventory", Dataset.from_file(hu_path, "incore:housingUnitInventory"))
    hua.set_input_dataset("address_point_inventory", Dataset.from_file(ap_path, "incore:addressPoints"))
    hua.set_parameter("result_name", os.path.join(work, "hua"))
    hua.set_parameter("seed", seed)
    hua.set_parameter("iterations", 1)
    hua.run_analysis()
    alloc = hua.get_output_dataset("result").get_dataframe_from_csv(low_memory=False)
    alloc = alloc[alloc["guid"].notna()].copy()
    if "bgid" not in alloc.columns:  # pyincore would otherwise read the 15-digit block id as the block group id
        alloc["bgid"] = (alloc["blockid"].astype("Int64") // 1000).astype("Int64")
    alloc_path = os.path.join(work, f"hua_{seed}_allocated.csv")
    alloc.to_csv(alloc_path, index=False)

    pd_ = PopulationDislocation(client)
    pd_.set_input_dataset("building_dmg", Dataset.from_file(dmg_path, "ergo:buildingDamageVer6"))
    pd_.set_input_dataset("housing_unit_allocation", Dataset.from_file(alloc_path, "incore:housingUnitAllocation"))
    pd_.set_input_dataset("block_group_data", Dataset.from_file(bg_path, "incore:blockGroupData"))
    pd_.set_input_dataset("value_loss_param", Dataset.from_file(vl_path, VALUE_LOSS_TYPE))
    pd_.set_parameter("result_name", os.path.join(work, f"dislocation_{seed}"))
    pd_.set_parameter("seed", seed)
    pd_.run_analysis()
    return pd_.get_output_dataset("result").get_dataframe_from_csv(low_memory=False)


def occupied(df: pd.DataFrame) -> pd.Series:
    """Occupied housing units: IN-CORE inventories mark vacancy 0 for occupied units."""
    return df["vacancy"].fillna(0).astype(int) == 0 if "vacancy" in df.columns else pd.Series(True, index=df.index)


def run(args: argparse.Namespace) -> dict:
    from pyincore import IncoreClient

    os.makedirs(args.output_dir, exist_ok=True)
    buildings, unclear = load_buildings(args.buildings)
    buildings = assign_blocks(buildings, args.blocks, args.block_id_field)
    no_block = int(buildings["blockid"].isna().sum())
    buildings = buildings[buildings["blockid"].notna()].reset_index(drop=True)
    status = dict(zip(buildings["guid"], buildings["status"]))

    units = units_in_blocks(pd.read_csv(args.housing_units, low_memory=False), buildings["blockid"])
    client = IncoreClient(offline=True)
    per_seed, tables = [], []
    with tempfile.TemporaryDirectory(dir=args.output_dir) as work:
        bld_path = os.path.join(work, "buildings.gpkg")
        buildings[["guid", "strctid", "status", "geometry"]].to_file(bld_path, driver="GPKG")
        hu_path, ap_path, dmg_path = (os.path.join(work, n) for n in ("units.csv", "addresses.csv", "damage.csv"))
        units.to_csv(hu_path, index=False)
        address_points(buildings).to_csv(ap_path, index=False)
        building_damage(buildings).to_csv(dmg_path, index=False)
        for seed in range(args.seed, args.seed + args.iterations):
            df = run_iteration(client, seed, work, bld_path, hu_path, ap_path, dmg_path, args.block_groups,
                               args.value_loss)
            df = df[occupied(df)].copy()
            df["status"] = df["guid"].map(status)
            df["dislocated"] = df["dislocated"].astype(str).str.lower() == "true"
            people = df["numprec"].fillna(0) if "numprec" in df.columns else pd.Series(0, index=df.index)
            df["persons"], df["persons_dislocated"] = people, people.where(df["dislocated"], 0)
            g = df.groupby(["bgid", "status"]).agg(households=("guid", "size"),
                                                   households_dislocated=("dislocated", "sum"),
                                                   persons=("persons", "sum"),
                                                   persons_dislocated=("persons_dislocated", "sum")).reset_index()
            g["seed"] = seed
            tables.append(g)
            burned = df[df["status"] == "burned"]
            per_seed.append({"seed": seed, "households_dislocated": int(df["dislocated"].sum()),
                             "households_in_burned": int(len(burned)),
                             "burned_households_dislocated": int(burned["dislocated"].sum()),
                             "persons_dislocated": float(df["persons_dislocated"].sum())})

    table = pd.concat(tables, ignore_index=True)
    table.to_csv(os.path.join(args.output_dir, "dislocation_by_block_group.csv"), index=False)
    disl = [s["households_dislocated"] for s in per_seed]
    in_burned = [s["households_in_burned"] for s in per_seed]
    summary = {
        "model": "incore-dislocation",
        "version": __version__,
        "buildings": {"burned": int((buildings["status"] == "burned").sum()),
                      "standing": int((buildings["status"] == "standing").sum()),
                      "unclear_left_out": unclear, "outside_blocks_left_out": no_block},
        "housing_units_in_blocks": int(len(units)),
        "iterations": args.iterations,
        "households_dislocated": {"mean": sum(disl) / len(disl), "min": min(disl), "max": max(disl)},
        # Upper bound: every occupied unit allocated to a burned building is dislocated.
        "households_in_burned_buildings": {"mean": sum(in_burned) / len(in_burned), "min": min(in_burned),
                                           "max": max(in_burned)},
        "per_seed": per_seed,
        "note": "IN-CORE's dislocation model (Lin, Peacock, Lu and Zhang 2008, a logistic regression on value loss) "
                "was not developed or validated for wildfire. For burned buildings the upper bound (all "
                "households) is the more defensible figure.",
    }
    with open(os.path.join(args.output_dir, "summary.json"), "w") as f:
        json.dump(summary, f, indent=2)
    return summary


def main(argv=None) -> int:
    json.dump(run(build_parser().parse_args(argv)), sys.stdout, indent=2)
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
