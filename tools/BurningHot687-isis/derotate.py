"""
Differentially derotate map-projected ISIS cubes to a reference cube's timestamp
using a selectable planetary atmospheric rotation model.

Usage:
  uv run --project BurningHot687-isis BurningHot687-isis/derotate.py checkertest ./checker_test/checker_base.cub ./checker_derot ./checker_test/
"""

import argparse
import math
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Callable

import kalasiris as isis
import numpy as np
import rasterio
from scipy.ndimage import map_coordinates

ISIS_NULL = np.float32(-3.4028234663852886e38)
NULL_THRESHOLD = -1e30

ShiftModelFn = Callable[[np.ndarray, float], np.ndarray]

def model_checkertest(lat_deg: np.ndarray, dt_seconds: float) -> np.ndarray:
    """Linear period from 10.0 hr at equator to 5.0 hr at +/-90 deg (westward for dt > 0)."""
    period_hours = 10.0 - 5.0 * (np.abs(lat_deg) / 90.0)
    omega_deg_per_sec = -360.0 / (period_hours * 3600.0)
    return omega_deg_per_sec * dt_seconds

def model_mdisvenus(lat_deg: np.ndarray, dt_seconds: float) -> np.ndarray:
    """Venus cloud-top super-rotation (~65 km altitude, equatorial speed -92.0 m/s, solid-body angular rate)."""
    r_cloud_m = (6051.8 + 65.0) * 1000.0
    u_eq_mps = -92.0
    omega_deg_per_sec = (u_eq_mps / r_cloud_m) * (180.0 / math.pi)
    return np.full_like(lat_deg, omega_deg_per_sec * dt_seconds, dtype=np.float64)

MODELS: dict[str, ShiftModelFn] = {
    "checkertest": model_checkertest,
    "mdisvenus": model_mdisvenus,
}

def shift_deg(model: str, lat_deg: np.ndarray, dt_seconds: float) -> np.ndarray:
    """Return forward atmospheric angular displacement (deg, PositiveEast) after dt_seconds."""
    return MODELS[model](lat_deg, dt_seconds)

def read_start_time(cub: Path) -> datetime:
    """Read Instrument/StartTime from an ISIS cube and parse ISO timestamp."""
    res = isis.getkey(from_=cub, grpname="Instrument", keyword="StartTime")
    raw = (res.stdout if hasattr(res, "stdout") else str(res)).strip().strip('"').strip("'")
    return datetime.fromisoformat(raw.replace("Z", "+00:00"))

def read_scale_ppd(cub: Path) -> float:
    """Read Mapping/Scale (pixels/degree) from a projected ISIS cube."""
    res = isis.getkey(from_=cub, grpname="Mapping", keyword="Scale")
    raw = (res.stdout if hasattr(res, "stdout") else str(res)).strip()
    return float(raw)

def collect_cubes(paths: list[Path], pattern: str = "*.cub") -> list[Path]:
    """Collect matching cubes from files or directories."""
    cubes: list[Path] = []
    for p in paths:
        if not p.exists():
            print(f"[WARN] Path not found: {p}", file=sys.stderr)
            continue
        if p.is_file():
            cubes.append(p)
        elif p.is_dir():
            for child in sorted(p.rglob(pattern)):
                if child.is_file():
                    cubes.append(child)
    return sorted(set(cubes), key=lambda x: str(x).lower())

def derotate_cube(
    src: Path,
    dst: Path,
    model: str,
    ref_time: datetime,
    min_dt: float,
) -> str:
    """Derotate src to ref_time and write to dst. Returns status label."""
    src_time = read_start_time(src)
    dt_seconds = (src_time - ref_time).total_seconds()

    dst.unlink(missing_ok=True)
    # Clone cube structure + all ISIS labels (Mapping, Instrument, BandBin, History)
    isis.cubeatt(from_=src, to=dst)

    if abs(dt_seconds) < min_dt:
        return f"copied (dt={dt_seconds:+.1f}s < {min_dt:.0f}s)"

    ppd = read_scale_ppd(dst)
    with rasterio.open(dst, "r+") as ds:
        isis_null = np.float32(ds.nodata if ds.nodata is not None else np.finfo(np.float32).min)
        band = ds.read(1).astype(np.float32)
        height, width = band.shape

        y_idx = np.arange(height, dtype=np.float64)
        lat_deg = 90.0 - (y_idx + 0.5) / ppd

        # Forward displacement over dt_seconds; to rewind back to ref_time, sample at (x + dx)
        dx_pixels = shift_deg(model, lat_deg, dt_seconds) * ppd

        valid_mask = (band > NULL_THRESHOLD).astype(np.float32)
        clean_data = np.where(valid_mask > 0.5, band, np.float32(0.0))

        yy, xx = np.meshgrid(
            np.arange(height, dtype=np.float64),
            np.arange(width, dtype=np.float64),
            indexing="ij",
        )
        sample_x = np.mod(xx + dx_pixels[:, None], width)

        shifted_data = map_coordinates(clean_data, [yy, sample_x], order=1, mode="wrap")
        shifted_mask = map_coordinates(valid_mask, [yy, sample_x], order=1, mode="wrap")

        out = np.where(
            shifted_mask > 0.5,
            (shifted_data / np.maximum(shifted_mask, 1e-6)).astype(np.float32),
            isis_null,
        )
        ds.write(out, 1)


    return f"derotated (dt={dt_seconds:+.1f}s)"

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Differentially derotate projected ISIS cubes to a reference cube timestamp."
    )
    parser.add_argument("model", choices=sorted(MODELS.keys()), help="Atmospheric rotation model")
    parser.add_argument("ref_cub", type=Path, help="Reference .cub whose StartTime defines target epoch")
    parser.add_argument("out_dir", type=Path, help="Output directory for *.derot.cub files")
    parser.add_argument("inputs", nargs="+", type=Path, help="Input projected .cub files or directories")
    parser.add_argument(
        "--min-dt",
        type=float,
        default=60.0,
        help="Skip resampling and copy directly if |dt| < min-dt seconds (default: 60.0)",
    )
    parser.add_argument("--overwrite", action="store_true", help="Re-process existing outputs")
    args = parser.parse_args()

    if not args.ref_cub.is_file():
        print(f"Reference cube not found: {args.ref_cub}", file=sys.stderr)
        sys.exit(1)

    try:
        ref_time = read_start_time(args.ref_cub)
    except Exception as e:
        print(f"[ERROR] Could not read Instrument/StartTime from {args.ref_cub}: {e}", file=sys.stderr)
        sys.exit(1)

    print(f"Model: {args.model} | Reference: {args.ref_cub.name} ({ref_time.isoformat()})\n")

    args.out_dir.mkdir(parents=True, exist_ok=True)
    files = collect_cubes(args.inputs)
    if not files:
        print("No matching input cubes found.", file=sys.stderr)
        sys.exit(1)

    ok = failed = skipped = 0
    for src in files:
        dst = args.out_dir / f"{src.stem}.derot.cub"
        if dst.exists() and not args.overwrite:
            skipped += 1
            print(f"[SKIP] {src.name}")
            continue
        try:
            detail = derotate_cube(src, dst, args.model, ref_time, args.min_dt)
            ok += 1
            print(f"[OK]   {src.name} -> {detail}")
        except subprocess.CalledProcessError as e:
            failed += 1
            err = (e.stderr or str(e)).strip()
            print(f"[FAIL] {src.name}: {err}", file=sys.stderr)
        except Exception as e:
            failed += 1
            print(f"[FAIL] {src.name}: {e}", file=sys.stderr)

    print(f"\nDone: {ok} succeeded, {failed} failed, {skipped} skipped.")
    if failed:
        sys.exit(1)

if __name__ == "__main__":
    main()

