# Issue #7702 (`STRATA_PF_FUSED=1` on `sm_120`, Engine 0.1.72) — Second Windows `sm_120` Data Point

Measured on **2026-12-03** on Windows 11, NVIDIA GeForce RTX 5060 Ti 16 GB (`sm_120`, 36 SMs, display on same GPU, driver `610.88`, CUDA UMD `13.3`), Intel Core i7-12700, 128 GB DDR4.

## Build & Provenance

- Source commit: `03bb4f48bad58361bd44a3a5b360fa20ab0de6a8` (Strata 0.2.24 / engine `0.1.72`)
- Local build: `build-native-baseline/build-main-03bb4f48b-cuda132-sm120/strata.exe` (`strata 0.1.72`, CUDA 13.2.51, MSVC 19.42, `-DCMAKE_CUDA_ARCHITECTURES=120`)
- Harness: [`run_issue7702.py`](run_issue7702.py)
- Common flags: `--ple-io direct --expert-profile terminal/data/expert-profile.bin --max-context 131072 --kv int8 --kv-resident 32768 --vram-reserve-mib 1536 --prompt-cache 0 --conversation-cache-mib 0 --adapt-async 1 --spec 4 --mtp <rt>`
- Common env: `STRATA_MMQ_KQ=1 STRATA_HC_Q8=1 STRATA_EXCHANGE_ROTATE=1 STRATA_PF_FUSED=1`

## Matrix & Results

All prompts were fresh (`cache_n == 0`) with a mid-context verification code needle (`enable_thinking: false`, `temperature: 0`).

| Run dir | Model / quant pairs | Expert cache / chunk | Extra env | Starts × Req | Path confirmed in `engine.log` | Crashes | Needle hits | 42.5K prefill (tok/s) |
| --- | --- | --- | --- | --- | --- | ---: | ---: | --- |
| `preflight-20261203-120035` | `UD-IQ4_XS-v31` (`IQ4_XS`/`IQ3_XXS`/`IQ3_S` + `Q5_0`/`IQ4_NL`/`Q2_0`) | 1,737 slots / `auto:32768 -> 6144` | none | 1 × 2 (56, 3.4K) | staged fused entry (`< 6912`) | **0** | 2/2 | — |
| `repro-s1/s2-20261203-120330` | `UD-IQ4_XS-v31` | 1,737 slots / `8192 -> 4096` | none | 2 × 6 (8×1.15K, 4×42.5K) | staged fused entry (`< 6912`) | **0** | 12/12 | 1,000–1,058 |
| `repro-s1/s2-20261203-120828` | `UD-IQ4_XS-v31` | auto 2,702–2,787 slots / `8192` | none | 2 × 6 (8×1.15K, 4×42.5K) | **both**: 1.15K staged fused entry + 42.5K `48/48` fused int8 (`STRATA_PF_FUSED=1, #136`) | **0** | 12/12 | 1,575–1,635 |
| `tile128_debug-s1-20261203-121217` | `UD-IQ4_XS-v31` | auto 2,787 slots / `8192` | `STRATA_PF_FUSED_TILE=128` + `STRATA_PF_TILE_DEBUG=1` + `STRATA_PF_SYNC_DEBUG=1` | 1 × 3 (2×1.15K, 1×42.5K) | **both** + forced 128-row staged tile + per-launch sync | **0** | 3/3 | 1,619 |
| `iq3s_repro-s1-20261203-121317` | `GSQ-RCO-IQ3_S` (`IQ3_S`/`IQ3_XXS`/`IQ2_S` + `IQ4_NL`/`Q2_0`) | auto 3,576 slots / `8192` | none | 1 × 6 (4×1.15K, 2×42.5K) | **both**: 1.15K staged fused entry + 42.5K `48/48` fused int8 (`STRATA_PF_FUSED=1, #136`) | **0** | 6/6 | 1,734–1,741 |

**Total:** 7 fresh starts, **35/35 requests passed**, **35/35 needle hits**, **0 crashes**, **0 `take the unstaged kernel` fallbacks**, **0 `STRATA_PF_SYNC_DEBUG` errors**. The main matrix contained 22 short and 11 long requests across six starts. The other start ran two preflight requests (56 and 3,397 tokens). In the four auto-cache starts, `nvidia-smi` reported 610–838 MiB free after server startup.

## Diagnostic Value & Scope Limits

- Neither model pack reproduced the crash on this Windows 11 `sm_120` system. The `UD-IQ4_XS-v31` run with explicit 128-row weight staging and `STRATA_PF_SYNC_DEBUG=1` also passed both the 1.15K staged-entry and 42.5K full-fused cases.
- **What was NOT tested (remaining unshared variables vs #7702):**
  1. `UD-Q4_K_XL` K-quant pairs (`Q4_K`/`Q5_K` gate/up + `Q5_1`/`Q8_0` down) — not present locally.
  2. NVIDIA driver `621.40` (this box is on `610.88`).
  3. 32K prompt chunk (`auto:32768` on 32 GB RTX 5090 / 170 SMs vs 8192 chunk on 16 GB RTX 5060 Ti / 36 SMs).
  4. `--resident-budget-gib 64`, `--vision`, and `--conversation-cache-mib 8192`.
