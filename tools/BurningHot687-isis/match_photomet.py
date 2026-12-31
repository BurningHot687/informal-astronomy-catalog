"""
Replay the exact ISIS photomet settings from a manually-tuned template .cub onto a batch of *.cal.cub files.

Usage:
  uv run --project BurningHot687-isis BurningHot687-isis/photomet.py ./02_pho/template.pho.cub ./02_pho ./01_cal/
"""

import argparse
import re
import subprocess
import sys
from pathlib import Path

import kalasiris as isis

def extract_photomet_params(template_cub: Path) -> dict[str, str]:
    """Read the last `photomet` execution parameters from an ISIS cube's history via catlab."""
    res = isis.cathist(from_=template_cub)
    text = res.stdout if hasattr(res, "stdout") else str(res)

    # Find the last photomet history block
    blocks = re.findall(r"Object\s*=\s*photomet\b(.*?)End_Object", text, flags=re.DOTALL | re.IGNORECASE)
    if not blocks:
        raise ValueError(f"No 'photomet' entry found in history of {template_cub}")

    last_block = blocks[-1]
    # Extract the UserParameters group inside that photomet block
    user_grp = re.search(r"Group\s*=\s*UserParameters\b(.*?)End_Group", last_block, flags=re.DOTALL | re.IGNORECASE)
    param_text = user_grp.group(1) if user_grp else last_block

    params: dict[str, str] = {}
    for line in param_text.splitlines():
        line = line.strip()
        if "=" not in line or line.startswith("#"):
            continue
        k, v = [part.strip() for part in line.split("=", 1)]
        k_lower = k.lower()
        # Skip per-file I/O keys and unset defaults
        if k_lower in {"from", "to"} or v.lower() in {"null", "none", ""}:
            continue
        params[k_lower] = v.strip('"').strip("'")

    if not params:
        raise ValueError(f"Could not parse any photomet parameters from {template_cub}")
    return params


def collect_cal_cubes(paths: list[Path]) -> list[Path]:
    """Collect *.cal.cub files, ignoring raw *.cub and downstream files."""
    cubes: list[Path] = []
    for p in paths:
        if not p.exists():
            print(f"[WARN] Path not found: {p}", file=sys.stderr)
            continue
        if p.is_file():
            cubes.append(p)
        elif p.is_dir():
            for child in sorted(p.rglob("*.cal.cub")):
                if child.is_file():
                    cubes.append(child)
    return sorted(set(cubes), key=lambda x: str(x).lower())


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Apply photomet settings cloned from a template .cub to a batch of *.cal.cub files."
    )
    parser.add_argument("template_cub", type=Path, help="Manually processed .cub to copy photomet settings from")
    parser.add_argument("out_dir", type=Path, help="Output directory for *.pho.cub files")
    parser.add_argument("inputs", nargs="+", type=Path, help="Input .cal.cub files or directories")
    parser.add_argument("--overwrite", action="store_true", help="Re-process existing outputs")
    args = parser.parse_args()

    if not args.template_cub.is_file():
        print(f"Template cube not found: {args.template_cub}", file=sys.stderr)
        sys.exit(1)

    try:
        pho_params = extract_photomet_params(args.template_cub)
    except Exception as e:
        print(f"[ERROR] {e}", file=sys.stderr)
        sys.exit(1)

    print("Cloned photomet parameters:")
    for k, v in pho_params.items():
        print(f"  {k} = {v}")
    print()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    files = collect_cal_cubes(args.inputs)
    if not files:
        print("No *.cal.cub files found.", file=sys.stderr)
        sys.exit(1)

    ok = failed = skipped = 0
    for src in files:
        dst = args.out_dir / f"{src.stem}.pho.cub"
        if dst.exists() and not args.overwrite:
            skipped += 1
            print(f"[SKIP] {src.name}")
            continue
        try:
            dst.unlink(missing_ok=True)
            isis.photomet(from_=src, to=dst, **pho_params)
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

