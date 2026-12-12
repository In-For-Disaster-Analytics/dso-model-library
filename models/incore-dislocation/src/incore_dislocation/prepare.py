"""Turn debris-volume's buildings.geojson and Census blocks into IN-CORE inputs (pandas / geopandas)."""
from __future__ import annotations

import uuid

import geopandas as gpd
import pandas as pd

# Damage state probabilities fed to IN-CORE per building status. Unclear buildings are left out and counted.
DAMAGE = {
    "burned": {"DS_0": 0.0, "DS_1": 0.0, "DS_2": 0.0, "DS_3": 1.0},  # complete damage
    "standing": {"DS_0": 1.0, "DS_1": 0.0, "DS_2": 0.0, "DS_3": 0.0},  # no damage
}
GUID_NAMESPACE = uuid.UUID("6d7c2f1e-5a3b-4e8f-9c0d-1b2a3c4d5e6f")  # fixed so a building keeps its guid across runs
BLOCK_ID_FIELDS = ("GEOID20", "GEOID10", "GEOID", "BLOCKID10", "blockid")


def load_buildings(path: str) -> tuple[gpd.GeoDataFrame, int]:
    """Burned and standing buildings with guid and strctid; returns them and the count of unclear ones left out."""
    b = gpd.read_file(path)
    if "status" not in b.columns or "id" not in b.columns:
        raise ValueError(f"{path}: expected debris-volume output with 'id' and 'status' properties")
    unclear = int((~b["status"].isin(list(DAMAGE))).sum())
    b = b[b["status"].isin(list(DAMAGE))].copy()
    b["strctid"] = "ST" + b["id"].astype(int).astype(str).str.zfill(6)
    b["guid"] = [str(uuid.uuid5(GUID_NAMESPACE, s)) for s in b["strctid"]]
    return b.reset_index(drop=True), unclear


def assign_blocks(buildings: gpd.GeoDataFrame, blocks_path: str, id_field: str | None = None) -> gpd.GeoDataFrame:
    """Add the Census block id (int) of the block holding each building's representative point."""
    blocks = gpd.read_file(blocks_path)
    field = id_field or next((f for f in BLOCK_ID_FIELDS if f in blocks.columns), None)
    if field is None:
        raise ValueError(f"{blocks_path}: no block id column; pass --block-id-field (looked for {BLOCK_ID_FIELDS})")
    pts = buildings.copy()
    pts["geometry"] = buildings.to_crs(blocks.crs).representative_point()
    joined = gpd.sjoin(pts, blocks[[field, "geometry"]], how="left", predicate="within")
    joined = joined[~joined.index.duplicated(keep="first")]
    out = buildings.copy()
    out["blockid"] = pd.to_numeric(joined[field], errors="coerce").astype("Int64").values
    return out


def address_points(buildings: gpd.GeoDataFrame) -> pd.DataFrame:
    """One residential address point per house (single-family assumption), in the house's block."""
    return pd.DataFrame({
        "addrptid": buildings["strctid"] + "AP000000",
        "strctid": buildings["strctid"],
        "blockid": buildings["blockid"],
        "huestimate": 1,
        "residential": 1,
    })


def building_damage(buildings: gpd.GeoDataFrame) -> pd.DataFrame:
    rows = [{"guid": g, **DAMAGE[s]} for g, s in zip(buildings["guid"], buildings["status"])]
    return pd.DataFrame(rows, columns=["guid", "DS_0", "DS_1", "DS_2", "DS_3"])


def units_in_blocks(housing_units: pd.DataFrame, blockids) -> pd.DataFrame:
    """Housing units in the blocks that hold surveyed buildings."""
    keep = set(int(b) for b in pd.Series(blockids).dropna())
    return housing_units[housing_units["blockid"].astype("Int64").isin(keep)].copy()
