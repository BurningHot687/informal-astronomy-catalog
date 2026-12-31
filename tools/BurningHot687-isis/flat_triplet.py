"""
Flatten large-scale illumination gradients across a filter triplet by dividing each cube
by a lowpass-filtered base cube (typically the middle/green channel of the triplet).

Usage:
  uv run --project BurningHot687-isis BurningHot687-isis/flat_triplet.py green.proj.cub ./04_flat red.proj.cub green.proj.cub blue.proj.cub
"""

import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

import kalasiris as isis


def get_scale_ppd(cub: Path) -> float:
    """Read pixel scale (pixels/degree) from the Mapping group of a projected cube."""
    res = isis.getkey(from_=cub, grpname="Mapping", keyword="Scale")
    val = (res.stdout if hasattr(res, "stdout") else str(res)).strip()
    return float(val)


def collect_cubes(paths: list[Path], pattern: str = "*.proj.cub") -> list[Path]:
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


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Divide input cubes by a lowpass-filtered base cube to flatten illumination while preserving color ratios."
    )
    parser.add_argument("base_cub", type=Path, help="Reference cube to lowpass-blur (e.g., green channel of triplet)")
    parser.add_argument("out_dir", type=Path, help="Output directory for *.flat.cub files")
    parser.add_argument("inputs", nargs="+", type=Path, help="Input .proj.cub files (e.g., R, G, B triplet)")
    parser.add_argument(
        "--deg",
        type=float,
        default=15.0,
        help="Lowpass boxcar width in degrees (default: 15.0, scaled automatically via map Scale)",
    )
    parser.add_argument("--overwrite", action="store_true", help="Re-process existing outputs")
    args = parser.parse_args()

    if not args.base_cub.is_file():
        print(f"Base cube not found: {args.base_cub}", file=sys.stderr)
        sys.exit(1)

    try:
        ppd = get_scale_ppd(args.base_cub)
    except Exception as e:
        print(f"[ERROR] Could not read Mapping/Scale from {args.base_cub}: {e}", file=sys.stderr)
        sys.exit(1)

    box = max(3, int(round(args.deg * ppd)))
    if box % 2 == 0:
        box += 1
    print(f"Base: {args.base_cub.name} | Scale: {ppd:.4f} px/deg | Lowpass boxcar: {box}x{box} ({args.deg} deg)\n")

    args.out_dir.mkdir(parents=True, exist_ok=True)
    files = collect_cubes(args.inputs)
    if not files:
        print("No matching input cubes found.", file=sys.stderr)
        sys.exit(1)

    ok = failed = skipped = 0
    with tempfile.TemporaryDirectory() as tmpdir:
        lowpass_cub = Path(tmpdir) / "base_lowpass.cub"
        try:
            isis.lowpass(
                from_=args.base_cub,
                to=lowpass_cub,
                samples=box,
                lines=box,
                filter="inside",
                null=False,
            )
        except subprocess.CalledProcessError as e:
            err = (e.stderr or str(e)).strip()
            print(f"[FAIL] lowpass on {args.base_cub.name}: {err}", file=sys.stderr)
            sys.exit(1)

        for src in files:
            dst = args.out_dir / f"{src.stem}.flat.cub"
            if dst.exists() and not args.overwrite:
                skipped += 1
                print(f"[SKIP] {src.name}")
                continue
            try:
                dst.unlink(missing_ok=True)
                isis.fx(f1=src, f2=lowpass_cub, to=dst, equation="f1 / f2")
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

