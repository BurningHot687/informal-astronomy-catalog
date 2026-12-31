# Contributing & Architecture Notes (`BurningHot687-isis`)

This repo is a collection of small, single-purpose, Unix-style Python scripts wrapping USGS ISIS 10 via `kalasiris` (managed with `uv` + `pyproject.toml`). Each script does **one job**, reads its own inputs, and writes deterministic cumulative-suffix outputs (`stem.cal.pho.proj.flat.derot.cub`) into a target directory.

---

## 1. Core Script Conventions

- **Flat root, unnumbered names:** Scripts live directly in `BurningHot687-isis/` and are invoked from any working data folder via:
  ```bash
  uv run --project BurningHot687-isis BurningHot687-isis/<script>.py <frontloaded_args...> <out_dir> <inputs...>
  ```
- **Frontloaded positional CLI (`argparse`):** Mode/reference/dimension arguments come first, followed by `<out_dir>`, followed by `nargs="+"` `<inputs...>` (files and/or directories). Keep CLI flags minimal—only add flags when they generalize across missions or resolutions.
- **Directory auto-creation & safe skipping:** Always `out_dir.mkdir(parents=True, exist_ok=True)`. Skip existing outputs by default (`[SKIP]`) unless `--overwrite` is passed, and always `dst.unlink(missing_ok=True)` before invoking an ISIS binary (ISIS aborts if `to=` already exists).
- **Batch fault isolation:** Never let one corrupt frame or failed SPICE lookup abort a batch. Catch `subprocess.CalledProcessError` (printing `e.stderr`) and `Exception`, log `[FAIL] <filename>: <reason>` to `stderr`, continue, and print `Done: X succeeded, Y failed, Z skipped.` at the end.
- **Approved dependencies only:** Python stdlib (`argparse`, `pathlib`, `subprocess`, `re`, `math`, `datetime`, `tempfile`), `kalasiris`, and—only when pixel math is required—`numpy`, `scipy`, and `rasterio`.

---

## 2. Hard-Won USGS ISIS 10 Survival Rules

- **Detached PDS labels (`.LBL` vs `.IMG`):** When both exist in a directory (e.g., Cassini ISS), feed **only** `.LBL` to `*2isis`—passing `.IMG` fails.
- **Inspecting history vs. labels:** `catlab` prints PVL labels (`Instrument`, `BandBin`, `Mapping`), whereas **`cathist`** prints the `History` object (used by `match_photomet.py` to clone tuned `photomet` parameters from a reference cube).
- **`cam2map` requires a `.map` file:** Never pass a raw projection string to `map=`; write a temporary PVL `Group = Mapping` file (`ProjectionName = SimpleCylindrical`, `CenterLongitude = 180.0` for `0..360` or `0.0` for `-180..180`) and pass `pixres="ppd"`, `resolution = width / 360.0`, `defaultrange="map"`.
- **`lowpass` edge safety:** Always pass `filter="inside"` and `null=False` when blurring planetary disks so `ISIS_NULL` sky pixels stay `NULL` and do not pull limb edges dark.
- **Never use `std2isis` on scientific float32 cubes:** `std2isis` goes through Qt image readers and strips float32 `ISIS_NULL` and PVL metadata. Instead, clone the source cube with `isis.cubeatt(from_=src, to=dst)` (preserving `Mapping`, `Instrument`, `BandBin`, and `History`) and edit pixel values in-place via `rasterio.open(dst, "r+")`.
- **`ISIS_NULL` in `rasterio`:** Do **not** hardcode `-3.4028234663852886e38` when writing back to an ISIS3 `.cub` via `rasterio`—GDAL can misinterpret it and inflate the histogram min to `-1.79769e+308` (`DBL_MAX`). Always read `isis_null = np.float32(ds.nodata)` directly from the opened `rasterio` dataset, and mask valid pixels with `band > -1e30`.
- **Zero-halo interpolation across `NULL`s:** Shift both `clean_data` (`0` where `NULL`) and `valid_mask` (`1.0` where valid, `0.0` where `NULL`) using `scipy.ndimage.map_coordinates(..., order=1, mode="wrap")`, then divide `shifted_data / shifted_mask` where `shifted_mask > 0.5`.
- **Mosaicking order (`automos`):** With `priority="ontop"`, `automos` paints files in `.lis` order (last file sits on top). Always sort `.lis` files from **highest emission angle -> lowest emission angle** so oblique limb views go down first and sharpest nadir frames sit on top.
- **Consistent multi-band export (`gray_output.py`):** Always compute a shared `0.0 -> ceiling` stretch across all filter mosaics before running `isis2std` (`mode="grayscale"`, `format="tiff"`, `bittype="u16bit"`, `stretch="manual"`), otherwise per-band auto-stretching wrecks color balance.

---

## 3. Verification Checklist Before Trusting New Changes

1. **Photometry (`match_photomet.py`):** Confirm printed cloned parameters match `cathist` of the template cube and check limb cutoff (`MAXEMISSION`) in `qview`.
2. **Projection (`eqrt_project.py`):** Verify exact `width x (width / 2)` dimensions and longitude domain (`--lon360` vs `-180..180`) in `qview` so all frames share an identical grid.
3. **Derotation (`derotate.py`):** Before adding or editing any planetary model in `MODELS`, run `make_checker_test.py` + `derotate.py checkertest` and blink the outputs in `qview` to verify sign convention (`PositiveEast`), `0/360` seam wrapping, and `ds.nodata` preservation.

---

## 4. Known Quirks & Future Improvements (JIT Backlog)

- **New missions in `ingest.py`:** Add entries to `MISSIONS` as needed (e.g., Voyager ISS `"voy"` with `voy2isis` + `voycal`, plus optional `findrx`/`rmrx` reseau removal; Cassini ISS `"ciss"` with `ciss2isis` + `cisscal`).
- **New atmospheric models in `derotate.py`:** Add pure latitude-dependent functions `fn(lat_deg, dt_seconds) -> shift_deg` to `MODELS` (e.g., `cissjupiter`, `cisssaturn_<epoch>`) rather than adding per-planet CLI flags.
- **Cropped regional maps in `derotate.py`:** Currently `lat_deg` assumes `MaximumLatitude = 90.0`; reading `Mapping/MaximumLatitude` via `getkey` will allow derotating partial-latitude crops too.
- **Auto-triplet grouping in `flat_triplet.py`:** Add an optional `--auto-triplets` mode that groups chronologically sorted frames by timestamp proximity and picks the middle index (usually green) as the base cube automatically.
- **High-solar-elevation / terminator tuning:** On low-phase/high-illumination views where `lunarlambert` + lowpass division still leaves bright limb steps (like the overlapping `231C` frame), experiment with tighter `--deg` boxcar sizes, higher `MAXINCIDENCE` trimming in `photomet`, or `automos` blending/feathering options.

