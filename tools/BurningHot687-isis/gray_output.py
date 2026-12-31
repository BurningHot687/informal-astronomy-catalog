"""
Export single-band ISIS cubes to 16-bit unsigned TIFFs using a shared manual stretch
from 0.0 up to a clean ceiling of the global maximum DN across all input cubes.

Usage:
  uv run --project BurningHot687-isis BurningHot687-isis/gray_output.py ./exports ./mosaics/*.mosaic.cub
"""

import argparse
import math
import re
import subprocess
import sys
from pathlib import Path

import kalasiris as isis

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

def get_cube_max(cub: Path) -> float:
    """Run ISIS stats on a cube and extract its valid Maximum DN."""
    res = isis.stats(from_=cub)
    text = res.stdout if hasattr(res, "stdout") else str(res)
    m = re.search(r"Maximum\s*=\s*([0-9.eE+-]+)", text)
    if not m:
        raise ValueError(f"Could not parse Maximum DN from stats output for {cub.name}")
    return float(m.group(1))

def nice_ceiling(val: float) -> float:
    """Round val up to a clean 2-significant-digit ceiling (e.g., 1.43 -> 1.5, 2.18 -> 2.2)."""
    if val <= 0.0:
        return 1.0
    exp = math.floor(math.log10(val))
    step = 10.0 ** (exp - 1)
    return round(math.ceil(val / step) * step, 10)

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Export ISIS cubes to 16-bit TIFFs stretched from 0.0 to a shared global ceiling."
    )
    parser.add_argument("out_dir", type=Path, help="Output directory for .tif files")
    parser.add_argument("inputs", nargs="+", type=Path, help="Input .cub files or directories")
    parser.add_argument(
        "--max",
        dest="manual_max",
        type=float,
        default=None,
        help="Override auto-computed global ceiling with an explicit maximum DN",
    )
    parser.add_argument("--overwrite", action="store_true", help="Overwrite existing .tif outputs")
    args = parser.parse_args()

    files = collect_cubes(args.inputs)
    if not files:
        print("No matching input cubes found.", file=sys.stderr)
        sys.exit(1)

    if args.manual_max is not None:
        ceiling = args.manual_max
        print(f"Using manual stretch ceiling: [0.0, {ceiling}]\n")
    else:
        max_vals: list[float] = []
        for cub in files:
            try:
                m = get_cube_max(cub)
                max_vals.append(m)
                print(f"  {cub.name}: max = {m:.6f}")
            except Exception as e:
                print(f"[WARN] stats failed on {cub.name}: {e}", file=sys.stderr)

        if not max_vals:
            print("Could not determine maximum DN from any input cube.", file=sys.stderr)
            sys.exit(1)

        raw_max = max(max_vals)
        ceiling = nice_ceiling(raw_max)
        print(f"\nGlobal max = {raw_max:.6f} -> Shared stretch ceiling = [0.0, {ceiling}]\n")

    args.out_dir.mkdir(parents=True, exist_ok=True)
    ok = failed = skipped = 0

    for src in files:
        dst = args.out_dir / f"{src.stem}.tif"
        if dst.exists() and not args.overwrite:
            skipped += 1
            print(f"[SKIP] {src.name}")
            continue
        try:
            dst.unlink(missing_ok=True)
            isis.isis2std(
                from_=src,
                to=dst,
                mode="grayscale",
                format="tiff",
                bittype="u16bit",
                stretch="manual",
                minimum=0.0,
                maximum=ceiling,
            )
            ok += 1
            print(f"[OK]   {src.name} -> {dst.name}")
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


