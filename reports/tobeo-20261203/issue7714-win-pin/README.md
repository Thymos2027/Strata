# Issue #7714 (Windows `pin by need` 29 GiB Cap) — 128 GB RAM + NVIDIA CUDA Comparison

Measured on **2026-12-03** on Windows 11, NVIDIA GeForce RTX 5060 Ti 16 GB (`sm_120`, PCIe 5.0 x8, measured HtoD `24.9–25.0 GB/s`, driver `610.88`), Intel Core i7-12700, **128 GB DDR4** (`127.7 GiB` usable; DXGI WDDM shared-memory budget ~64 GiB).

## Build & Setup

- Engine: `0.1.72` (`03bb4f48bad58361bd44a3a5b360fa20ab0de6a8`), local CUDA 13.2.51 `sm_120` build (`build-native-baseline/build-main-03bb4f48b-cuda132-sm120/strata.exe`)
- Model: `Qwen3.8-Flash-Next-GSQ-RCO-IQ3_S` (native experts, arena ~46.9 GiB / `50,352,619,520 B` padded under `ByNeed`), `--max-context 131072 --kv int8 --kv-resident 32768 --prefill auto --spec 2 --vram-reserve-mib 1536 --prompt-cache 0 --conversation-cache-mib 0 --ple-io direct --expert-profile terminal/data/expert-profile.bin`
- Harness: [`run_issue7714.py`](run_issue7714.py); raw sweep data in `sweep-20261203-121721/` (failed initial preflight without `--prefill`/`--spec` preserved in `preflight-20261203-121517/`; valid preflight in `preflight-20261203-121557/`).
- Note on Windows CUDA default: in `engine/src/program/generate.cpp` (`pn_wddm_hip_default`), `STRATA_PIN_BY_NEED` is enabled by default **only on Windows HIP**; on Windows CUDA it is off by default and registers the full 46.84 GiB arena in one `cudaHostRegister PORTABLE` call (`cuda_default` arm below). To exercise the exact `PinnedArena::ByNeed` path from #7714 on Windows CUDA, the three `pbn1_*` arms set `STRATA_PIN_BY_NEED=1`.

## Mirrored 8-Instance Sweep Results (`sweep-20261203-121721/`)

Order: `pbn1_unset`, `pbn1_auto`, `pbn1_44`, `cuda_default`, `cuda_default`, `pbn1_44`, `pbn1_auto`, `pbn1_unset` (2 fresh instances per arm, 1 warm-up + 2 fresh prompts per size per instance = 4 measured prompts per cell, all `cache_n == 0`, `temperature: 0`, `enable_thinking: false`).

### Startup Pinning & Ring State

| Arm | Env | Registered / Pinned | Non-resident % | Holes locked | Expert cache | Prompt ring |
| --- | --- | --- | ---: | ---: | --- | --- |
| `pbn1_unset` | `STRATA_PIN_BY_NEED=1` (cap unset -> 29 GiB) | 1,999 ranges (`29,692 MiB`, cap reached) | 75.0% (`28.96 GiB`) | `18,326 MiB` (1,999 regions) | 3,910–3,915 slots | **96-slot ring** |
| `pbn1_44` | `STRATA_PIN_BY_NEED=1`, `STRATA_ARENA_PIN_GIB=44` | 5,640 ranges (`45,055 MiB`, cap reached) | 100.0% (`38.60 GiB`) | `2,963 MiB` (1,408 regions) | 3,919 slots | **512-slot ring** |
| `pbn1_auto` | `STRATA_PIN_BY_NEED=1`, `STRATA_ARENA_PIN_GIB=auto` | 7,047 ranges (`48,016 MiB`, no cap hit) | 100.0% (`38.60 GiB`) | `2 MiB` (1 region) | 3,919 slots | **512-slot ring** |
| `cuda_default` | unset (`STRATA_PIN_BY_NEED=0` default on CUDA) | whole arena (`cudaHostRegister PORTABLE ok`) | 100% | 0 | 3,919 slots | **512-slot ring** |

### Prompt Read Time (`prompt_ms`, median of 4 fresh prompts across 2 mirrored instances)

| Target size (actual tokens) | `pbn1_unset` (29 GiB) | `pbn1_auto` (48,016 MiB) | `pbn1_44` (45,055 MiB) | `cuda_default` (whole arena) |
| --- | ---: | ---: | ---: | ---: |
| `650` (628–634 tok) | `2,369.6 ms` | `2,259.4 ms` (**-4.7%**) | `2,273.2 ms` (**-4.1%**) | `2,193.0 ms` (**-7.5%**) |
| `2560` (2,502–2,505 tok) | `3,350.9 ms` | `3,038.9 ms` (**-9.3%**) | `3,145.2 ms` (**-6.1%**) | `3,016.1 ms` (**-10.0%**) |
| `5200` (5,113–5,121 tok)* | `4,585.1 ms` | `4,142.5 ms` (**-9.7%**) | `3,869.1 ms`* | `4,098.4 ms` (**-10.6%**) |
| `10800` (10,624–10,631 tok) | `8,546.0 ms` | `7,068.6 ms` (**-17.3%**) | `7,946.4 ms` (**-7.0%**) | `6,850.2 ms` (**-19.8%**) |

*\*Confounder caught at `5200`:* The engine's automatic CPU-share cutoff for this setup is **`5,120` tokens** (`chunks up to 5120 tokens take the share`). Due to the arm-name nonce length, `pbn1_unset` (`5,117`), `pbn1_auto` (`5,116`), and `cuda_default` (`5,113`) all stayed `<= 5120` (with CPU share), whereas `pbn1_44` landed at `5,119` on `i03 rep1` (`4,403.8 ms`) and **`5,121`** (`> 5,120`, skipping CPU share) on the other 3 prompts (`3,849.2 / 3,859.9 / 3,878.2 ms`). Do not compare `pbn1_44` at `5200` directly against the `<= 5120` arms.

## Key Findings for Issue #7714

1. With `STRATA_PIN_BY_NEED=1` and `STRATA_ARENA_PIN_GIB` unset, this CUDA host reached the 29 GiB cap (`28.96 GiB`, `75.0%` non-resident pinned) and used a 96-slot prompt ring. The other arms used 512 slots. At 10.6K tokens, `auto` and whole-arena CUDA registration cut prompt read time by 17.3% and 19.8% versus the 29 GiB arm.
2. `auto` registered 48,016 MiB in both reports, with a 17.3% reduction in 10.6K prompt read time here and an 8.8% increase on the reporter's 96 GB HIP host. Shared-memory headroom is one possible factor. The backend, GPU, and host link also differ, so these runs cannot establish the cause or the effective `auto` cap on the HIP host.
3. At 10.6K tokens, `pbn1_44` took 7,946 ms and `pbn1_auto` took 7,069 ms. The `44` arm had 2,963 MiB of unregistered holes despite covering all initially non-resident experts, and the prompt path borrowed 1,860 GPU cache slots (3.53 GiB). Whether that explains the timing gap remains unverified.
4. **Whole-arena CUDA default wins slightly over `pbn1_auto`:** On 128 GB Windows CUDA where `cudaHostRegister` of the full 46.8 GiB arena succeeds in one call, `cuda_default` (`6,850 ms`) edges out `pbn1_auto` (`7,069 ms`, 7,047 ranges) by ~3% at 10.6K.

## Scope & Limitations

- **Passed:** All 8 mirrored instances, 64 measured fresh prompts (`cache_n == 0`), 0 errors, 0 OOMs.
- **Not tested:** 64 GB or 96 GB RAM hosts; Windows AMD HIP; arenas larger than ~60 GiB (WDDM shared-budget saturation on 128 GB RAM); decode-heavy long sessions.
