"""Building status and debris volume from co-registered elevation grids (numpy only).

All arrays share one analysis grid. Heights are metres; ``post_rel`` is the post-fire surface minus the
pre-fire ground, so a burned-out lot sits near 0 and a standing house keeps its roof height.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view


@dataclass(frozen=True)
class Params:
    min_area_m2: float = 60.0  # smallest footprint treated as a house
    max_area_m2: float = 600.0  # largest footprint treated as a house
    min_coverage: float = 0.8  # share of a footprint the post-fire survey must cover
    burned_max_m: float = 1.5  # mean post-fire height below this: burned
    standing_min_m: float = 3.0  # mean post-fire height at or above this: standing
    edge_window_px: int = 21  # footprints this close to the survey edge are dropped
    clean_window_px: int = 3  # opening that removes specks from the building mask
    roof_min_height_m: float = 2.0  # cells this tall before the fire count as roof
    roof_tolerance_m: float = 1.0  # a roof cell is kept if its post-fire height is within this of pre-fire
    standing_min_roof_share: float = 0.5  # share of roof cells kept needed to call a house standing


def max_filter(mask: np.ndarray, window: int) -> np.ndarray:
    """Square-window maximum of a boolean grid; cells outside the grid count as False."""
    p = window // 2
    a = sliding_window_view(np.pad(mask, ((p, p), (0, 0))), window, axis=0).max(-1)
    return sliding_window_view(np.pad(a, ((0, 0), (p, p))), window, axis=1).max(-1)


def min_filter(mask: np.ndarray, window: int) -> np.ndarray:
    """Square-window minimum of a boolean grid; cells outside the grid count as True."""
    return ~max_filter(~mask, window)


def label(mask: np.ndarray) -> np.ndarray:
    """Four-connected components. Returns 0 outside ``mask`` and 1..n inside."""
    big = np.iinfo(np.int64).max
    lab = np.where(mask, np.arange(mask.size, dtype=np.int64).reshape(mask.shape), big)
    while True:
        n = lab.copy()
        n[1:] = np.minimum(n[1:], lab[:-1])
        n[:-1] = np.minimum(n[:-1], lab[1:])
        n[:, 1:] = np.minimum(n[:, 1:], lab[:, :-1])
        n[:, :-1] = np.minimum(n[:, :-1], lab[:, 1:])
        n = np.where(mask, n, big)
        if (n == lab).all():
            break
        lab = n
    out = np.zeros(mask.shape, dtype=np.int32)
    _, dense = np.unique(lab[mask], return_inverse=True)
    out[mask] = dense.astype(np.int32) + 1
    return out


def shift(a: np.ndarray, rows: int, cols: int, fill=np.nan) -> np.ndarray:
    """Move a grid by whole cells (positive rows: down, positive cols: right); vacated cells get ``fill``."""
    out = np.full_like(a, fill)
    h, w = a.shape
    src_r = slice(max(0, -rows), min(h, h - rows))
    dst_r = slice(max(0, rows), min(h, h + rows))
    src_c = slice(max(0, -cols), min(w, w - cols))
    dst_c = slice(max(0, cols), min(w, w + cols))
    out[dst_r, dst_c] = a[src_r, src_c]
    return out


def estimate_offset(post_surface, pre_ground, pre_height, buildings, buffer_px: int = 21,
                    max_pre_height_m: float = 0.3) -> tuple[float, int]:
    """Vertical offset (add to the post surface) from open ground away from buildings.

    Uses cells where the pre-fire surface was bare (height below ``max_pre_height_m``) and no building lies
    within ``buffer_px``. Returns the median of pre ground minus post surface and the number of cells used.
    """
    near = max_filter(buildings, buffer_px)
    ok = (np.isfinite(post_surface) & np.isfinite(pre_ground) & np.isfinite(pre_height)
          & (pre_height < max_pre_height_m) & ~near)
    n = int(ok.sum())
    if n == 0:
        raise ValueError("no open ground to estimate the vertical offset; pass it explicitly")
    return float(np.median(pre_ground[ok] - post_surface[ok])), n


@dataclass
class Result:
    labels: np.ndarray  # 0 outside footprints, else building number
    ids: np.ndarray  # building numbers kept as houses
    status: np.ndarray  # "burned" | "standing" | "unclear", per kept building
    area_m2: np.ndarray
    pre_mean_height_m: np.ndarray
    post_mean_height_m: np.ndarray
    pre_volume_m3: np.ndarray  # pre-fire building volume above pre-fire ground
    above_grade_m3: np.ndarray  # post-fire material above pre-fire ground inside the footprint
    below_grade_m3: np.ndarray  # open space below pre-fire ground (basements, pits) inside the footprint
    roof_kept_share: np.ndarray  # share of pre-fire roof cells still at their pre-fire height


def classify(post_rel: np.ndarray, pre_height: np.ndarray, buildings: np.ndarray, cell_area_m2: float,
             params: Params = Params()) -> Result:
    """Find pre-fire houses and label each burned, standing or unclear from the post-fire height."""
    valid = np.isfinite(post_rel)
    inner = min_filter(valid, params.edge_window_px)
    w = params.clean_window_px
    bld = max_filter(min_filter(buildings.astype(bool), w), w) & inner
    labels = label(bld)
    n = int(labels.max())
    if n == 0:
        empty = np.zeros(0)
        return Result(labels, empty.astype(np.int32), empty.astype(str), *([empty] * 7))
    lab = labels[bld]
    cnt = np.bincount(lab, minlength=n + 1)[1:].astype(float)
    area = cnt * cell_area_m2
    ph = np.nan_to_num(pre_height[bld])
    pre_sum = np.bincount(lab, weights=ph, minlength=n + 1)[1:]
    pv = np.where(valid, post_rel, np.nan)[bld]
    ok = np.isfinite(pv)
    okc = np.bincount(lab, weights=ok, minlength=n + 1)[1:]
    post_mean = np.bincount(lab, weights=np.nan_to_num(pv), minlength=n + 1)[1:] / np.maximum(okc, 1)
    above = np.bincount(lab, weights=np.clip(np.nan_to_num(pv), 0, None), minlength=n + 1)[1:] * cell_area_m2
    below = np.bincount(lab, weights=np.clip(-np.nan_to_num(pv), 0, None), minlength=n + 1)[1:] * cell_area_m2
    # Burned houses can keep walls and chimneys (mean height above the standing cutoff) but lose the roof.
    roof = ok & (ph > params.roof_min_height_m)
    kept = roof & (np.abs(np.nan_to_num(pv) - ph) < params.roof_tolerance_m)
    roof_n = np.bincount(lab, weights=roof, minlength=n + 1)[1:]
    roof_share = np.bincount(lab, weights=kept, minlength=n + 1)[1:] / np.maximum(roof_n, 1)

    house = (area >= params.min_area_m2) & (area <= params.max_area_m2) & (okc / cnt > params.min_coverage)
    standing = (post_mean >= params.standing_min_m) & (roof_share >= params.standing_min_roof_share)
    status = np.where(post_mean < params.burned_max_m, "burned", np.where(standing, "standing", "unclear"))
    keep = np.flatnonzero(house)
    return Result(
        labels=labels,
        ids=(keep + 1).astype(np.int32),
        status=status[keep],
        area_m2=area[keep],
        pre_mean_height_m=(pre_sum / cnt)[keep],
        post_mean_height_m=post_mean[keep],
        pre_volume_m3=(pre_sum * cell_area_m2)[keep],
        above_grade_m3=above[keep],
        below_grade_m3=below[keep],
        roof_kept_share=roof_share[keep],
    )


# Debris-volume rule of thumb used by the U.S. Army Corps of Engineers for burned structures:
# debris is about a third of the pre-fire building volume. Reported alongside the measured terms.
USACE_FRACTION = 0.33


def summarize(res: Result) -> dict:
    burned = res.status == "burned"
    return {
        "houses": int(res.ids.size),
        "burned": int(burned.sum()),
        "standing": int((res.status == "standing").sum()),
        "unclear": int((res.status == "unclear").sum()),
        "burned_footprint_m2": round(float(res.area_m2[burned].sum()), 1),
        "burned_pre_fire_volume_m3": round(float(res.pre_volume_m3[burned].sum()), 1),
        "burned_above_grade_m3": round(float(res.above_grade_m3[burned].sum()), 1),
        "burned_below_grade_void_m3": round(float(res.below_grade_m3[burned].sum()), 1),
        "usace_rule_debris_m3": round(float(res.pre_volume_m3[burned].sum()) * USACE_FRACTION, 1),
    }
