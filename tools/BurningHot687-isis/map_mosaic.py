"""
Group projected/derotated ISIS cubes by target and filter, sort from highest to lowest
emission angle, and stack each group into a global mosaic via ISIS automos.

Usage:
  uv run --project BurningHot687-isis BurningHot687-isis/map_mosaic.py ./mosaics ./derotated/
"""

import argparse
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

import kalasiris as isis

def sanitize(text: str) -> str:
    """Turn PVL keyword text into a clean lowercase filename token."""
    cleaned = re.sub(r"[^a-zA-Z0-9._-]+", "_", text.strip().strip('"').strip("'"))
    return cleaned.strip("_").lower() or "unknown"

def try_getkey(cub: Path, grpname: str, keyword: str) -> str | None:
    """Safely read a PVL keyword via getkey, returning None if missing."""
    try:
        res = isis.getkey(from_=cub, grpname=grpname, keyword=keyword)
        val = (res.stdout if hasattr(res, "stdout") else str(res)).strip().strip('"').strip("'")
        return val if val else None
    except Exception:
        return None

def get_emission_angle(cub: Path) -> float:
    """Extract center/mean emission angle (degrees) for sorting oblique -> nadir."""
    # Check Instrument/EmissionAngle first
    val = try_getkey(cub, "Instrument", "EmissionAngle")
    if val is not None:
        try:
            return float(val)
        except ValueError:
            pass

    # Fallback: check if a matching unprojected cube exists in sibling folders for camstats
    stem_base = cub.name.split(".")[0]
    for candidate_dir in [cub.parent.parent / "photometr", cub.parent.parent / "calib"]:
        if candidate_dir.is_dir():
            matches = sorted(candidate_dir.glob(f"{stem_base}*.cub"))
            if matches:
                try:
                    res = isis.camstats(from_=matches[0])
                    text = res.stdout if hasattr(res, "stdout") else str(res)
                    m = re.search(r"EmissionAverage\s*=\s*([0-9.eE+-]+)", text)
                    if m:
                        return float(m.group(1))
                except Exception:
                    pass

    return 0.0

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

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Auto-group ISIS map cubes by target & filter, sort by emission angle, and mosaic via automos."
    )
    parser.add_argument("out_dir", type=Path, help="Output directory for .lis and .mosaic.cub files")
    parser.add_argument("inputs", nargs="+", type=Path, help="Input .derot.cub (or .proj.cub) files or directories")
    parser.add_argument("--overwrite", action="store_true", help="Overwrite existing .mosaic.cub outputs")
    args = parser.parse_args()

    files = collect_cubes(args.inputs)
    if not files:
        print("No matching input cubes found.", file=sys.stderr)
        sys.exit(1)

    buckets: dict[str, list[tuple[float, Path]]] = defaultdict(list)
    for cub in files:
        target = sanitize(try_getkey(cub, "Instrument", "TargetName") or "target")
        filt = try_getkey(cub, "BandBin", "FilterName")
        center = try_getkey(cub, "BandBin", "Center")
        if filt and center:
            band_tag = f"{sanitize(filt)}_{sanitize(center)}"
        elif filt:
            band_tag = sanitize(filt)
        elif center:
            band_tag = sanitize(center)
        else:
            band_tag = "band1"

        emission = get_emission_angle(cub)
        key = f"{target}_{band_tag}"
        buckets[key].append((emission, cub))

    args.out_dir.mkdir(parents=True, exist_ok=True)
    ok = failed = skipped = 0

    for key, items in sorted(buckets.items()):
        # Highest emission angle first -> lowest emission angle last (so nadir sits ONTOP)
        items.sort(key=lambda pair: (-pair[0], pair[1].name.lower()))

        lis_path = args.out_dir / f"{key}.lis"
        mosaic_path = args.out_dir / f"{key}.mosaic.cub"

        lis_lines = [str(cub.resolve()) for _, cub in items]
        lis_path.write_text("\n".join(lis_lines) + "\n", encoding="utf-8")

        print(f"Group [{key}] ({len(items)} frames, highest -> lowest emission):")
        for em, cub in items:
            print(f"  emission={em:6.2f} deg | {cub.name}")

        if mosaic_path.exists() and not args.overwrite:
            skipped += 1
            print(f"[SKIP] {mosaic_path.name}\n")
            continue

        try:
            mosaic_path.unlink(missing_ok=True)
            isis.automos(fromlist=lis_path, mosaic=mosaic_path, priority="ontop")
            ok += 1
            print(f"[OK]   {mosaic_path.name}\n")
        except subprocess.CalledProcessError as e:
            failed += 1
            err = (e.stderr or str(e)).strip()
            print(f"[FAIL] {mosaic_path.name}: {err}\n", file=sys.stderr)
        except Exception as e:
            failed += 1
            print(f"[FAIL] {mosaic_path.name}: {e}\n", file=sys.stderr)

    print(f"Done: {ok} succeeded, {failed} failed, {skipped} skipped.")
    if failed:
        sys.exit(1)

if __name__ == "__main__":
    main()

