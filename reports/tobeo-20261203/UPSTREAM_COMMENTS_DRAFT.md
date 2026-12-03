# Draft GitHub Comments (2026-12-03)

Drafts for the three upstream threads. Measurements below come from the local runs unless attributed to the issue reporter.

---

## 1. Comment for PR #7709 (`STRATA_HC_FAST`)

Tested on **RTX 5060 Ti 16 GB** (`sm_120`, 36 SMs, PCIe 5.0 x8), Windows 11, driver 610.88, CUDA 13.2.51, MSVC 19.42, built from PR head `0559a423a` (`-DCMAKE_CUDA_ARCHITECTURES=120`, idle desktop GPU, no model loaded):

- **`hc_fast_parity`**: `3072 cases compared, 0 differing` (exit 0).
- **`STRATA_BENCH_HCF=1 fused_gr_bench 200 1 8`** (3 runs, all `bitwise equal`, `0 differing`):

| `T` (`apply 1 inject 1`) | old median (range), us | fast median (range), us | delta |
| ---: | --- | --- | ---: |
| 1 | 33.3 (32.9–33.3) | 26.6 (26.4–27.4) | -20.1% |
| 2 | 38.5 (38.3–39.0) | 29.8 (29.5–31.1) | -22.6% |
| 3 | 47.4 (47.4–50.9) | 34.7 (34.5–35.1) | -26.8% |
| 4 | 59.9 (59.9–60.1) | 39.3 (37.4–39.5) | -34.4% |
| 5 | 76.5 (76.4–79.0) | 44.5 (44.5–46.1) | -41.8% |
| 6 | 88.3 (88.3–88.8) | 45.2 (44.4–47.1) | -48.8% |
| 7 | 88.8 (88.6–88.9) | 54.9 (54.8–57.7) | -38.2% |
| 8 | 102.0 (99.4–102.1) | 57.7 (57.6–59.8) | -43.4% |

- **Cold weights (`STRATA_BENCH_HCF=1 fused_gr_bench 200 1 8 16`)**: `fast 1` took less time than `fast 0` at every `T = 1..8` across three runs. In run 1, the CUDA event timings were `51.8 → 48.1 µs` at `T=1`, `61.1 → 55.3 µs` at `T=3`, and `108.6 → 64.6 µs` at `T=8`. At `T=2..3`, `up` took about 2 µs longer while `down` saved more than that. At `T=4..8`, both stages took less time.

Not tested: end-to-end model decode A/B.

---

## 2. Comment for Issue #7702 (`STRATA_PF_FUSED=1` on `sm_120`, 0.1.72)

Second Windows 11 `sm_120` data point on engine **0.1.72** (`03bb4f48b`, local CUDA 13.2.51 `sm_120` build) to help narrow the trigger:

- **Hardware / OS**: RTX 5060 Ti 16 GB (`sm_120`, 36 SMs, display on same card), driver **610.88** (CUDA UMD 13.3), Windows 11, i7-12700, 128 GB RAM. In the runs with automatic expert cache sizing, `nvidia-smi` reported 610–838 MiB free after server startup.
- **Settings**: `STRATA_MMQ_KQ=1 STRATA_HC_Q8=1 STRATA_EXCHANGE_ROTATE=1 STRATA_PF_FUSED=1`, `--kv int8 --kv-resident 32768 --max-context 131072 --spec 4 --mtp <rt> --adapt-async 1 --vram-reserve-mib 1536 --prompt-cache 0 --conversation-cache-mib 0 --ple-io direct --expert-profile <expert-profile.bin>`. Prefill was `8192` except where noted below.
- **Workload**: 2 × ~1.15K needle + 1 × ~42.5K needle per round in the main matrix. All prompts were fresh (`cache_n = 0`).

All **35/35 requests** passed across **seven fresh starts**, including two requests in one preflight start. The main matrix was 33/33 across six starts (22 short and 11 long).
- `UD-IQ4_XS-v31` (`IQ4_XS`/`IQ3_XXS`/`IQ3_S` gate/up + `Q5_0`/`IQ4_NL`/`Q2_0` down), `--prefill 8192` (auto expert cache 2,702–2,787 slots). The ~1.15K prompts used the staged fused entry, and the ~42.5K prompts reached `strata: prompt experts on the fused int8 kernels (STRATA_PF_FUSED=1, #136)`. **12/12 passed across two starts**, with no crashes or unstaged fallbacks (42.5K at 1,575–1,635 tok/s).
- Same `UD-IQ4_XS-v31` with **`STRATA_PF_FUSED_TILE=128 STRATA_PF_TILE_DEBUG=1 STRATA_PF_SYNC_DEBUG=1`**: **3/3 passed (2×1.15K + 1×42.5K), 0 crashes, 0 sync-debug faults** (42.5K at 1,619 tok/s).
- `GSQ-RCO-IQ3_S` (`IQ3_S`/`IQ3_XXS`/`IQ2_S` + `IQ4_NL`/`Q2_0`), `--prefill 8192` (3,576 slots; confirmed full 48/48 fused int8 on 42.5K): **1 start × 6 req = 6/6 passed, 0 crashes** (42.5K at 1,734–1,741 tok/s).
- Earlier `UD-IQ4_XS-v31` runs capped at `--expert-cache 1500`: **12/12** with `--prefill 8192` reduced to 4096, plus **2/2** preflight requests (56 and 3,397 tokens) with `--prefill auto:32768` reduced to 6144. Both used the staged fused entry.

I did not reproduce the crash on these two model packs, including the run with 128-row weight staging. The RTX 5090, `UD-Q4_K_XL`, driver `621.40`, effective 32K chunk, 512K context, `--resident-budget-gib 64`, `--vision`, and `--conversation-cache-mib 8192` are outside this test. If the crash also reproduces with `STRATA_PF_SYNC_DEBUG=1`, the synchronized native fused launch can log its stage, quant pair, tile, and blob memory types.

---

## 3. Comment for Issue #7714 (Windows `pin by need` 29 GiB cap)

I ran a comparable four-arm sweep on **128 GB RAM + Windows 11 + NVIDIA CUDA** (RTX 5060 Ti 16 GB, PCIe 5.0 x8 at 25.0 GB/s HtoD, i7-12700, driver 610.88, engine **0.1.72** `03bb4f48b`, `Qwen3.8-Flash-Next-GSQ-RCO-IQ3_S` native, `--max-context 131072 --kv int8 --kv-resident 32768 --prefill auto --spec 2 --vram-reserve-mib 1536 --prompt-cache 0 --conversation-cache-mib 0 --ple-io direct --expert-profile <expert-profile.bin>`).

Note: on Windows CUDA, `STRATA_PIN_BY_NEED` is off by default (`pn_wddm_hip_default` is Windows HIP only), so `cuda_default` registers the whole 46.84 GiB arena in one `cudaHostRegister PORTABLE` call. To exercise `PinnedArena::ByNeed`, the three `pbn1_*` arms set `STRATA_PIN_BY_NEED=1`.

Mirrored 8-instance sweep (`pbn1_unset`, `pbn1_auto`, `pbn1_44`, `cuda_default`, reversed), 2 fresh prompts per size per instance (`n = 4` per cell, all `cache_n = 0`):

| Arm | Pinning log | Prompt ring | ~631 tok | ~2,503 tok | ~5,117 tok* | ~10,625 tok |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| `pbn1_unset` (29 GiB cap) | 1,999 ranges, `28.96 GiB` (75.0%), `29,692 MiB` cap reached, `18,326 MiB` holes | 96-slot | 2,369.6 ms | 3,350.9 ms | 4,585.1 ms | 8,546.0 ms |
| `pbn1_auto` (`=auto`) | 7,047 ranges, `38.60 GiB` (100%), `48,016 MiB` registered, `2 MiB` holes | 512-slot | -4.7% (2,259.4) | -9.3% (3,038.9) | -9.7% (4,142.5) | **-17.3% (7,068.6)** |
| `pbn1_44` (`=44`) | 5,640 ranges, `38.60 GiB` (100%), `45,055 MiB` cap reached, `2,963 MiB` holes | 512-slot | -4.1% (2,273.2) | -6.1% (3,145.2) | *(crossed 5,120 cutoff)*\* | -7.0% (7,946.4) |
| `cuda_default` (whole arena) | `cudaHostRegister PORTABLE ok` (1 call, 0 holes) | 512-slot | -7.5% (2,193.0) | -10.0% (3,016.1) | -10.6% (4,098.4) | **-19.8% (6,850.2)** |

*\*At the ~5,120 size, the automatic CPU-share cutoff was 5,120 tokens; `pbn1_44` had 3 of 4 prompts at 5,121 tokens (> 5,120, skipping CPU share, 3,849–3,878 ms) while the other three arms stayed at 5,113–5,117 (`<= 5,120`), so `pbn1_44` at ~5.1K is not apples-to-apples.*

`auto` registered the same 48,016 MiB as in your report. Here it cut the 10.6K prompt read time by 17.3% versus the 29 GiB arm. The extra shared-memory headroom on this host is one possible factor. The GPU, backend, and host link differ too, so this sweep cannot isolate the cause of the HIP slowdown or determine its effective `auto` cap.

The `44` arm covered all initially non-resident experts but still had 2,963 MiB of unregistered holes. The logs also show that prefill borrowed 1,860 GPU cache slots. Whether these two observations explain the gap between `44` and `auto` is unverified.

Your follow-up reports alias rejections in 3 of 12 HIP starts at 44 GiB and 0 of 38 at the unset cap. I'd be happy to send a small logging patch that prints the effective pin-by-need cap and its source, including the reason `sliced_pin_limit` returns for `auto` when available. Would that scope be useful as a first step?

Not tested: 64/96 GB RAM hosts, Windows AMD HIP, or arenas near or above this host's WDDM shared-memory budget.
