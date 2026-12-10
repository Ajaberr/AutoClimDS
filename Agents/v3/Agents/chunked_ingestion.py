"""Shared single-year sub-query decomposition and memory-bounded climate ingestion helpers."""

from __future__ import annotations

import gc
import os
import re
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple


def decompose_year_range(start_year: int, end_year: int) -> List[Dict[str, Any]]:
    """Decompose an inclusive multi-year span into sequential single-year sub-queries."""
    lo, hi = int(min(start_year, end_year)), int(max(start_year, end_year))
    return [
        {
            "year": y,
            "start_date": f"{y}-01-01",
            "end_date": f"{y}-12-31",
            "label": str(y),
        }
        for y in range(lo, hi + 1)
    ]


def extract_years_from_query(text: str) -> List[int]:
    """Extract sorted unique 4-digit years (1850-2100) from a query string."""
    years = sorted({int(y) for y in re.findall(r"\b(18[5-9]\d|19\d{2}|20\d{2}|2100)\b", text or "")})
    return years


def memory_usage_pct() -> Optional[float]:
    """Return current host/container virtual memory usage % if psutil is installed."""
    try:
        import psutil  # type: ignore

        return float(psutil.virtual_memory().percent)
    except Exception:
        return None


def _is_zarr_source(source: str) -> bool:
    low = (source or "").lower().rstrip("/")
    return low.startswith("s3://") or low.endswith(".zarr") or low.endswith(".zmetadata") or "cmip6-pds" in low


def open_dataset_chunked(
    source: str,
    *,
    chunks: Optional[Dict[str, Any]] = None,
    bbox: Optional[Tuple[float, float, float, float]] = None,
    variables: Optional[List[str]] = None,
    time_slice: Optional[Tuple[str, str]] = None,
):
    """
    Open a NetCDF, GRIB, OPeNDAP, or cloud Zarr store lazily with chunking
    and immediately slice variables / spatial bbox / time window before `.load()`.
    `bbox` follows `(south_lat, north_lat, west_lon, east_lon)` or `(N, W, S, E)`.
    """
    import xarray as xr

    chunk_arg = chunks if chunks is not None else {"time": 365}
    src = str(source).strip()
    if _is_zarr_source(src):
        if src.endswith("/.zmetadata"):
            src = src[: -len("/.zmetadata")]
        storage_opts = {"anon": True} if src.startswith("s3://") else None
        ds = xr.open_zarr(src, consolidated=True, storage_options=storage_opts)
    else:
        ds = xr.open_dataset(src, chunks=chunk_arg)

    if variables:
        keep = [v for v in variables if v in ds.data_vars]
        if keep:
            ds = ds[keep]

    if time_slice and "time" in ds.coords:
        ds = ds.sel(time=slice(time_slice[0], time_slice[1]))

    if bbox and len(bbox) == 4:
        lat_name = next((c for c in ("lat", "latitude") if c in ds.coords), None)
        lon_name = next((c for c in ("lon", "longitude") if c in ds.coords), None)
        if lat_name and lon_name:
            # Handle either (south, north, west, east) or CDS [north, west, south, east]
            b0, b1, b2, b3 = [float(x) for x in bbox]
            if b0 > b2 and b1 < b3:  # CDS [N, W, S, E]
                lat_lo, lat_hi, lon_lo, lon_hi = b2, b0, b1, b3
            else:  # (S, N, W, E)
                lat_lo, lat_hi, lon_lo, lon_hi = min(b0, b1), max(b0, b1), b2, b3
            lat_vals = ds[lat_name].values
            if len(lat_vals) >= 2 and lat_vals[0] > lat_vals[-1]:
                ds = ds.sel({lat_name: slice(lat_hi, lat_lo)})
            else:
                ds = ds.sel({lat_name: slice(lat_lo, lat_hi)})
            ds = ds.sel({lon_name: slice(lon_lo, lon_hi)})

    return ds


def run_yearly_pipeline(
    years: Iterable[int],
    step_fn: Callable[[int], Any],
    *,
    checkpoint_csv: Optional[str] = None,
    max_memory_pct: float = 85.0,
) -> Dict[str, Any]:
    """
    Execute a multi-year analysis/download one year at a time, releasing RAM
    and calling `gc.collect()` after every single-year sub-query.
    """
    year_list = sorted({int(y) for y in years})
    done_years: set[int] = set()
    records: List[Any] = []
    failed: List[Dict[str, Any]] = []

    if checkpoint_csv and Path(checkpoint_csv).exists():
        try:
            import pandas as pd

            prev_df = pd.read_csv(checkpoint_csv)
            if "year" in prev_df.columns:
                done_years = {int(y) for y in prev_df["year"].dropna().unique()}
            elif "date" in prev_df.columns:
                done_years = {int(y) for y in pd.to_datetime(prev_df["date"]).dt.year.dropna().unique()}
            records.append(prev_df)
        except Exception:
            done_years = set()

    for yr in year_list:
        if yr in done_years:
            continue
        mem = memory_usage_pct()
        if mem is not None and mem >= max_memory_pct:
            failed.append({"year": yr, "error": f"Memory guard triggered ({mem:.1f}% >= {max_memory_pct}%)"})
            break
        try:
            res = step_fn(yr)
            records.append(res)
            done_years.add(yr)
            if checkpoint_csv and hasattr(res, "to_csv"):
                import pandas as pd

                dfs = [r for r in records if hasattr(r, "to_csv")]
                if dfs:
                    Path(checkpoint_csv).parent.mkdir(parents=True, exist_ok=True)
                    pd.concat(dfs, ignore_index=True).to_csv(checkpoint_csv, index=False)
        except Exception as exc:
            failed.append({"year": yr, "error": f"{type(exc).__name__}: {exc}"})
        finally:
            gc.collect()

    succeeded_count = len(done_years)
    return {
        "success": len(failed) == 0 and succeeded_count == len(year_list),
        "subqueries_total": len(year_list),
        "subqueries_succeeded": succeeded_count,
        "subqueries_failed": len(failed),
        "years_completed": sorted(done_years),
        "failures": failed,
        "checkpoint_csv": checkpoint_csv,
        "records": records,
    }
