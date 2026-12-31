"""
Map-project photometrically corrected ISIS cubes onto a fixed global Simple Cylindrical (equirectangular) grid.

Usage:
  uv run --project BurningHot687-isis BurningHot687-isis/eqrt_project.py 3600 ./03_proj ./02_pho/
"""

import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

import kalasiris as isis


def collect_cubes(paths: list[Path], pattern: str = "*.pho.cub") -> list[Path]:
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


def write_map_pvl(path: Path, lon360: bool) -> tuple[float, float, float]:
    """Write a minimal SimpleCylindrical PVL map file and return (center_lon, min_lon, max_lon)."""
    if lon360:
        center_lon, min_lon, max_lon, domain = 180.0, 0.0, 360.0, 360
    else:
        center_lon, min_lon, max_lon, domain = 0.0, -180.0, 180.0, 180

    pvl = (
        "Group = Mapping\n"
        "  ProjectionName     = SimpleCylindrical\n"
        f"  CenterLongitude    = {center_lon}\n"
        "  LatitudeType       = Planetocentric\n"
        "  LongitudeDirection = PositiveEast\n"
        f"  LongitudeDomain    = {domain}\n"
        "EndGroup\n"
    )
    path.write_text(pvl, encoding="utf-8")
    return center_lon, min_lon, max_lon


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Map-project ISIS cubes onto a fixed global Simple Cylindrical grid via cam2map."
    )
    parser.add_argument("width", type=int, help="Output global map width in pixels (height will be width / 2)")
    parser.add_argument("out_dir", type=Path, help="Output directory for *.proj.cub files")
    parser.add_argument("inputs", nargs="+", type=Path, help="Input .pho.cub (or .cal.cub) files or directories")
    parser.add_argument("--lon360", action="store_true", help="Use 0..360 longitude domain instead of -180..180")
    parser.add_argument("--overwrite", action="store_true", help="Re-process existing outputs")
    args = parser.parse_args()

    if args.width <= 0 or args.width % 2 != 0:
        print("Width must be a positive even integer (so height = width / 2 is exact).", file=sys.stderr)
        sys.exit(1)

    ppd = args.width / 360.0
    args.out_dir.mkdir(parents=True, exist_ok=True)
    files = collect_cubes(args.inputs)
    if not files:
        print("No matching input cubes found.", file=sys.stderr)
        sys.exit(1)

    with tempfile.TemporaryDirectory() as tmpdir:
        map_file = Path(tmpdir) / "eqrt.map"
        _, min_lon, max_lon = write_map_pvl(map_file, args.lon360)
        print(f"Target global grid: {args.width} x {args.width // 2} ({ppd:.6f} px/deg), lon=[{min_lon}, {max_lon}]\n")

        ok = failed = skipped = 0
        for src in files:
            dst = args.out_dir / f"{src.stem}.proj.cub"
            if dst.exists() and not args.overwrite:
                skipped += 1
                print(f"[SKIP] {src.name}")
                continue
            try:
                dst.unlink(missing_ok=True)
                isis.cam2map(
                    from_=src,
                    to=dst,
                    map=map_file,
                    pixres="ppd",
                    resolution=ppd,
                    defaultrange="map",
                    minlat=-90.0,
                    maxlat=90.0,
                    minlon=min_lon,
                    maxlon=max_lon,
                )
                ok += 1
                print(f"[OK]   {src.name}")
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

