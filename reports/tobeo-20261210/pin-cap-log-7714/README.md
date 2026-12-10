# Issue #7714 Pin-by-Need Cap Logging Patch & Live Windows Verification (2026-12-10)

## Scope

Follow-up to [Issue #7714](https://github.com/Niko1221/Strata/issues/7714) after `@qweqweewqe7-create` confirmed that logging the effective `PinnedArena::ByNeed` cap and its source (including `sliced_pin_limit`'s value and budget string for `STRATA_ARENA_PIN_GIB=auto`) would be a useful first step.

- Base revision: `upstream/main` `3c18849d1` (`Strata 0.2.29` / engine `0.1.78`)
- Branch: `fix/win-pin-by-need-cap-log`
- Files changed:
  - `engine/include/strata/core/pin_by_need_cap.hpp` (pure cap-resolution & formatting helper)
  - `engine/src/core/pin_by_need_cap_test.cpp` (CPU unit test covering all cap sources and fallbacks)
  - `engine/cmake/backends/cpu.cmake` (registers `pin_by_need_cap_test`)
  - `engine/src/core/pinned.cu` (wires helper into `PinnedArena::ByNeed`, preserves exact cap semantics, populates `why` when `total_physical_memory()` fails)

## Live Windows 11 Verification

Hardware / build: Windows 11, Intel Core i7-12700, 128 GB DDR4 (`127.7 GiB` usable), RTX 5060 Ti 16 GB (`sm_120`), driver `610.88`, CUDA `13.2.51` + MSVC `14.42`, `Qwen3.8-Flash-Next-GSQ-RCO-IQ3_S` native (`48,016 MiB` padded arena), `STRATA_PIN_BY_NEED=1`.

Observed startup log lines (`verify_pin_cap_log.py`, raw summary in `summary.json`):

- **Unset** (`STRATA_PIN_BY_NEED=1`):
  `pin by need: 1996 ranges registered (29695 MiB; cap 29.0 GiB (unset default)), the cap was reached`
- **`STRATA_ARENA_PIN_GIB=auto`**:
  `pin by need: 7041 ranges registered (48016 MiB; cap 94.7 GiB (STRATA_ARENA_PIN_GIB=auto: the GPU's shared-memory budget 101.4 GiB - 2.7 GiB in use - 4 GiB))`
  (followed by 1 smoke request: `OK.`, `cache_n=0`, `35.0 tok/s`, `0.487s`)
- **`STRATA_ARENA_PIN_GIB=44`**:
  `pin by need: 5633 ranges registered (45055 MiB; cap 44.0 GiB (STRATA_ARENA_PIN_GIB=44)), the cap was reached`
- **`STRATA_ARENA_PIN_GIB=0`**:
  `pin by need: 7041 ranges registered (48016 MiB; no cap (STRATA_ARENA_PIN_GIB=0))`

### Key Finding

On this 128 GB Windows 11 host, DXGI `DXGI_MEMORY_SEGMENT_GROUP_NON_LOCAL` reported a **101.4 GiB** shared-memory budget (~79% of physical RAM, not `RAM/2` ≈ 64 GiB), so `STRATA_ARENA_PIN_GIB=auto` yielded a **94.7 GiB** cap (`101.4 - 2.7 - 4 GiB`), well above the 46.89 GiB arena. This directly explains why `auto` registered all 48,016 MiB without hitting a cap on this host and gives a concrete hypothesis to check on the 96 GB Windows HIP machine in `#7714`.

## Validation Summary

- **Passed:**
  - `pin_by_need_cap_test.exe` (MSVC `14.42`, CPU): `pin_by_need_cap_test: ok`
  - `python tools/check --only docs`: 7/7 passed
  - `python tools/check_no_ggml.py --sources` and `strata.exe`: CLEAN
  - `python tools/check_no_mmq.py strata.exe`: CLEAN
  - Windows CUDA `13.2.51` (`sm_120`, `flash_next`) build of `strata.exe`: `[150/150]` succeeded
  - Live 4-arm Windows startup log verification (`unset`, `auto`, `44`, `0`) + smoke request on `auto`
- **Failed (pre-existing on `upstream/main` `3c18849d1`, unrelated to this patch):**
  - Full `tools/check --only cmake-cpu` stopped at `engine/tests/core/nv8211_rule_test.cpp(27)` under MSVC 14.42 (missing `#include <initializer_list>`).
- **Not run:**
  - AMD HIP build/run (no ROCm/HIP toolchain on this host; PR opened as Draft per `CONTRIBUTING.md`)
  - Linux / macOS / SYCL builds
  - `py-tools` / `py-tests` (`pytest` not installed in local `.venv`)
