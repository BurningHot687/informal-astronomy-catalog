"""
Ingest raw PDS planetary images into SPICE-initialized, calibrated ISIS cubes.

Prerequisites:
  - Active USGS ISIS environment (ISISROOT and ISISDATA set)
  - uv installed (`uv run --project BurningHot687-isis BurningHot687-isis/ingest.py ...`)

Usage:
  uv run --project BurningHot687-isis BurningHot687-isis/ingest.py mdis ./01_cal ./raw_data/
"""

import argparse
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import kalasiris as isis


@dataclass(frozen=True)
class MissionSpec:
    ingest: Callable[..., object]
    calibrate: Callable[..., object] | None
    extensions: tuple[str, ...] = (".lbl", ".img")


# Add future missions here (e.g., "ciss": MissionSpec(isis.ciss2isis, isis.cisscal, (".lbl",)))
MISSIONS: dict[str, MissionSpec] = {
    "mdis": MissionSpec(
        ingest=isis.mdis2isis,
        calibrate=isis.mdiscal,
        extensions=(".lbl", ".img"),
    ),
}


def collect_inputs(paths: list[Path], extensions: tuple[str, ...]) -> list[Path]:
    """Expand files/directories into sorted PDS inputs, preferring .LBL over .IMG pairs."""
    raw_files: list[Path] = []
    for p in paths:
        if not p.exists():
            print(f"[WARN] Path not found: {p}", file=sys.stderr)
            continue
        if p.is_file():
            raw_files.append(p)
        elif p.is_dir():
            for child in sorted(p.rglob("*")):
                if child.is_file() and child.suffix.lower() in extensions:
                    raw_files.append(child)

    # Deduplicate detached label pairs: if both foo.lbl and foo.img exist, keep only foo.lbl
    by_stem: dict[tuple[Path, str], Path] = {}
    for f in raw_files:
        key = (f.parent.resolve(), f.stem.lower())
        existing = by_stem.get(key)
        if existing is None or (f.suffix.lower() == ".lbl" and existing.suffix.lower() != ".lbl"):
            by_stem[key] = f

    return sorted(by_stem.values(), key=lambda x: str(x).lower())


def process_file(src: Path, out_dir: Path, spec: MissionSpec, overwrite: bool) -> str:
    """Run ingest -> spiceinit -> calibrate for one file. Returns 'ok' or 'skip'."""
    raw_cub = out_dir / f"{src.stem}.cub"
    final_cub = out_dir / f"{src.stem}.cal.cub" if spec.calibrate else raw_cub

    if final_cub.exists() and not overwrite:
        return "skip"

    raw_cub.unlink(missing_ok=True)
    spec.ingest(from_=src, to=raw_cub)
    isis.spiceinit(from_=raw_cub, web="yes")

    if spec.calibrate is not None:
        final_cub.unlink(missing_ok=True)
        spec.calibrate(from_=raw_cub, to=final_cub)

    return "ok"


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Ingest raw PDS images into SPICE-initialized, calibrated ISIS cubes."
    )
    parser.add_argument("mission", choices=sorted(MISSIONS.keys()), help="Mission key")
    parser.add_argument("out_dir", type=Path, help="Output directory for .cub and .cal.cub files")
    parser.add_argument("inputs", nargs="+", type=Path, help="Input PDS files or directories")
    parser.add_argument("--overwrite", action="store_true", help="Re-process existing outputs")
    args = parser.parse_args()

    spec = MISSIONS[args.mission]
    args.out_dir.mkdir(parents=True, exist_ok=True)

    files = collect_inputs(args.inputs, spec.extensions)
    if not files:
        print("No matching input files found.", file=sys.stderr)
        sys.exit(1)

    ok = failed = skipped = 0
    for src in files:
        try:
            status = process_file(src, args.out_dir, spec, args.overwrite)
            if status == "skip":
                skipped += 1
                print(f"[SKIP] {src.name}")
            else:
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

