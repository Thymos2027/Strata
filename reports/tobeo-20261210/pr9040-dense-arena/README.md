# PR #9040 (`STRATA_NATIVE_DENSE_ARENA`) Independent Windows 11 16 GB `sm_120` Verification (2026-12-10)

- PR: [Niko1221/Strata#9040](https://github.com/Niko1221/Strata/pull/9040) head `17d224346` (base `3c18849d1`, `strata 0.1.78`, `q4_lite` geometry)
- Hardware / OS: RTX 5060 Ti 16 GB (`sm_120`, 36 SMs, display on same card), driver `610.88`, Windows 11, Intel Core i7-12700, 128 GB DDR4, MSVC `14.42`, CUDA `13.2.51`
- Model: `Qwen4-35B-A3B-UD-IQ3_XXS` + official `RadixArk/Qwen4-35B-A3B-Dflash2` (`q4_0-selq4.pack`, `--spec 6 --draft-conf 0.35`, `--kv int8 --kv-resident 32768 --max-context 131072 --prefill 4096 --vram-reserve-mib 1280 --prompt-cache 0 --conversation-cache-mib 0`)

## Results

### 1. Build & CPU Unit Test (Windows MSVC 14.42 + CUDA 13.2.51)
- `cmake --build build --target strata dense_arena_test`: `[179/179]` passed
- `dense_arena_test.exe`: **19/19 checks passed** (`dense_arena_test: all passed`)
- Confirmed the `17d2243` `tensor_count_` fix on GPU: both `STRATA_NATIVE_DENSE_ARENA=0` and `=1` report `strata generate: 492 native projection matrices, 1596.28 MiB of weights` (and `=1` logs `native dense: STRATA_NATIVE_DENSE_ARENA=1: 492 matrices packed into 1 arena (1596.3 MiB slab, 1598.0 MiB actual free drop)`).

### 2. Fixed-Slot Exact VRAM Reclaim (`--expert-cache 4000`, `4,934` actual slots)
| Build / Setting | Actual expert slots | Free VRAM after load (`cudaMemGetInfo`) | Delta vs stock |
| --- | ---: | ---: | ---: |
| Stock `3c18849d1` (unset) | `4,934` | `4,388 MiB` | baseline |
| PR `#9040` `17d224346` (unset) | `4,934` | `4,388 MiB` | **`0 MiB`** (identical across all 8 graph captures) |
| PR `#9040` `17d224346` (`STRATA_NATIVE_DENSE_ARENA=1`) | `4,934` | **`4,956 MiB`** | **`+568 MiB` reclaimed** |

### 3. Auto-Sized 16 GB Interleaved ABBA (`off, on, on, off`, fresh starts, `cache_n=0`, 256 greedy tokens × 3 prompts)
| Metric | `STRATA_NATIVE_DENSE_ARENA=0` (`ab_01`, `ab_04`) | `STRATA_NATIVE_DENSE_ARENA=1` (`ab_02`, `ab_03`) | Delta |
| --- | --- | --- | --- |
| Free VRAM before expert cache | `11.01 GiB`, `11.01 GiB` | **`11.57 GiB`, `11.57 GiB`** | **`+0.56 GiB` (~`+573 MiB`)** |
| Auto-planned slots | `7,170`, `7,170` | **`7,601`, `7,601`** | **`+431` slots** |
| Actual resident expert slots | `6,739` / `6,777` (mean `6,758`, `66.0%`) | **`7,176` / `7,199` (mean `7,187.5`, `70.2%`)** | **`+429.5` slots (`+4.2 pp`)** |
| Resident expert VRAM | `8.66` / `8.71 GiB` | **`9.22` / `9.25 GiB`** | **`+0.55 GiB`** |
| Decode cache hit rate (`code` / `prose` / `json`) | `93.7–94.6%` / `95.8–96.7%` / `96.4–97.6%` | **`95.3%` / `97.4–97.6%` / `98.0%`** | **`+1.0 to +1.3 pp`** |
| Mean decode tok/s (3 prompts × 2 passes) | `205.6 tok/s` (`210.4`, `200.8`) | `209.1 tok/s` (`210.5`, `207.6`) | `+1.7%` (within run-to-run partial-VRAM variance) |

## Limits / Not Run
- Partial-VRAM (`66–70%` resident) runs with adaptive cache and CPU-pool misses are not expected to be token-SHA-identical across starts, so `0-ULP` token-level parity was not verified on a 100%-resident pack on this 16 GB card.
- Multi-GPU splits, `STRATA_Q8_PACKED=1` / `STRATA_Q8_INPLACE=1`, and non-CUDA backends were not tested.
