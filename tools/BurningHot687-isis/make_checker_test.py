"""
Generate a synthetic 1800x900 baseline checkerboard .cub and two forward-sheared test .cubs
to verify differential atmospheric derotation in qview.

Usage:
  uv run --project BurningHot687-isis BurningHot687-isis/make_checker_test.py ./checker_test
"""

import argparse
import sys
import tempfile
from pathlib import Path

import kalasiris as isis
import numpy as np
import rasterio
from scipy.ndimage import map_coordinates

WIDTH = 1800
HEIGHT = 900
PPD = WIDTH / 360.0  # 5.0 px/deg

def checkertest_shift_deg(lat_deg: np.ndarray, dt_seconds: float) -> np.ndarray:
    """
    Angular displacement (degrees, PositiveEast) of the 'checkertest' atmosphere after dt_seconds.
    Period varies linearly from 10.0 hr at the equator (lat=0) to 5.0 hr at +/-90 deg.
    Negative sign = westward (retrograde) motion for dt > 0.
    """
    period_hours = 10.0 - 5.0 * (np.abs(lat_deg) / 90.0)
    omega_deg_per_sec = -360.0 / (period_hours * 3600.0)
    return omega_deg_per_sec * dt_seconds

def build_checkerboard() -> np.ndarray:
    """15-degree grey/light-grey global checkerboard (1800x900, float32)."""
    y_idx, x_idx = np.indices((HEIGHT, WIDTH), dtype=np.float64)
    lat = 90.0 - (y_idx + 0.5) / PPD
    lon = (x_idx + 0.5) / PPD
    cell_lat = np.floor((lat + 90.0) / 15.0).astype(int)
    cell_lon = np.floor(lon / 15.0).astype(int)
    board = np.where((cell_lat + cell_lon) % 2 == 0, 0.8, 0.3).astype(np.float32)
    return board

def shear_forward(base: np.ndarray, dt_seconds: float) -> np.ndarray:
    """Advect base checkerboard forward in time by +dt_seconds."""
    if dt_seconds == 0.0:
        return base.copy()
    y_idx = np.arange(HEIGHT, dtype=np.float64)
    lat = 90.0 - (y_idx + 0.5) / PPD
    dx = checkertest_shift_deg(lat, dt_seconds) * PPD  # pixels shifted after +dt

    # Inverse lookup: pixel at x came from (x - dx)
    yy, xx = np.meshgrid(np.arange(HEIGHT, dtype=np.float64), np.arange(WIDTH, dtype=np.float64), indexing="ij")
    src_x = np.mod(xx - dx[:, None], WIDTH)
    warped = map_coordinates(base, [yy, src_x], order=1, mode="wrap")
    return warped.astype(np.float32)

def write_cub(array: np.ndarray, dst: Path, start_time: str, tmpdir: Path) -> None:
    """Convert 2D float32 array into an ISIS .cub with Mapping + Instrument StartTime labels."""
    dst.unlink(missing_ok=True)
    # Normalize to 0..255 uint8 for std2isis, then inject exact Mapping & StartTime PVL
    u8 = np.clip(np.round(array * 255.0), 0, 255).astype(np.uint8)
    tif_path = tmpdir / f"{dst.stem}.tif"
    with rasterio.open(
        tif_path,
        "w",
        driver="GTiff",
        height=HEIGHT,
        width=WIDTH,
        count=1,
        dtype="uint8",
    ) as ds:
        ds.write(u8, 1)

    isis.std2isis(from_=tif_path, to=dst, mode="grayscale")

    pvl_path = tmpdir / f"{dst.stem}.pvl"
    pvl_text = (
        "Group = Instrument\n"
        "  SpacecraftName = CHECKERTEST\n"
        "  InstrumentId   = SYNTH\n"
        "  TargetName     = CHECKERTEST\n"
        f"  StartTime      = {start_time}\n"
        "End_Group\n"
        "Group = BandBin\n"
        "  FilterName = GRAY\n"
        "  Center     = 550.0\n"
        "End_Group\n"
        "Group = Mapping\n"
        "  ProjectionName     = SimpleCylindrical\n"
        "  CenterLongitude    = 180.0\n"
        "  TargetName         = CHECKERTEST\n"
        "  EquatorialRadius   = 6051800.0 <meters>\n"
        "  PolarRadius        = 6051800.0 <meters>\n"
        "  LatitudeType       = Planetocentric\n"
        "  LongitudeDirection = PositiveEast\n"
        "  LongitudeDomain    = 360\n"
        "  MinimumLatitude    = -90.0\n"
        "  MaximumLatitude    = 90.0\n"
        "  MinimumLongitude   = 0.0\n"
        "  MaximumLongitude   = 360.0\n"
        f"  PixelResolution    = {6051800.0 * 2.0 * np.pi / WIDTH:.6f} <meters/pixel>\n"
        f"  Scale              = {PPD:.6f} <pixels/degree>\n"
        "End_Group\n"
    )
    pvl_path.write_text(pvl_text, encoding="utf-8")
    isis.editlab(from_=dst, options="addtemp", tempfile=pvl_path)

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Create baseline + sheared 1800x900 checkerboard .cub files for testing derotation."
    )
    parser.add_argument("out_dir", type=Path, help="Output directory for synthetic test cubes")
    args = parser.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    base = build_checkerboard()

    cases = [
        ("checker_base.cub", 0.0, "2026-01-01T00:00:00.000"),
        ("checker_dt30m.cub", 1800.0, "2026-01-01T00:30:00.000"),
        ("checker_dt60m.cub", 3600.0, "2026-01-01T01:00:00.000"),
    ]

    with tempfile.TemporaryDirectory() as tmpdir_str:
        tmpdir = Path(tmpdir_str)
        for name, dt, ts in cases:
            arr = shear_forward(base, dt)
            out_path = args.out_dir / name
            write_cub(arr, out_path, ts, tmpdir)
            print(f"[OK] {out_path} (dt={dt:+.0f}s, StartTime={ts})")

if __name__ == "__main__":
    main()

