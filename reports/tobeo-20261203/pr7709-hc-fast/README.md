# PR #7709 (`STRATA_HC_FAST=1`) on RTX 5060 Ti 16 GB (`sm_120`)

Measured on **2026-12-03** on Windows 11, NVIDIA GeForce RTX 5060 Ti 16 GB (`sm_120`, 36 SMs, PCIe 5.0 x8, driver 610.88), Intel Core i7-12700, 128 GB DDR4.

## Build & Provenance

- PR head commit: `0559a423ab2c628b4fa49a62165f309368f47a56` (`refs/pull/7709/head`, based on `03bb4f48b`)
- Isolated worktree: `build-native-baseline/src-pr7709-0559a423`
- Build: Release, Ninja, MSVC `19.42.34436.0`, CUDA `13.2.51`, `-DCMAKE_CUDA_ARCHITECTURES=120`, `-DSTRATA_BUILD_TESTS=ON`
- Targets built: `hc_fast_parity`, `fused_gr_bench` (idle desktop GPU, no model loaded)

## 1. Bitwise Parity (`hc_fast_parity.exe`)

- Result: **PASS** (`hc_fast_parity: 3072 cases compared, 0 differing`, exit 0).
- Raw output: [`hc_fast_parity.txt`](hc_fast_parity.txt)

## 2. Requested Warm Microbenchmark (`STRATA_BENCH_HCF=1 fused_gr_bench.exe 200 1 8`)

3 independent runs (`fused_gr_bench_warm_run1..3.txt`), all cases `bitwise equal`, `fused_gr_bench: 0 differing`.

| T (`apply 1 inject 1`) | old median (range), us | fast median (range), us | Delta | Bitwise |
| ---: | --- | --- | ---: | --- |
| 1 | 33.3 (32.9–33.3) | 26.6 (26.4–27.4) | -20.1% | equal (`b23b31a1ceea79ce`) |
| 2 | 38.5 (38.3–39.0) | 29.8 (29.5–31.1) | -22.6% | equal (`ba48430908e085be`) |
| 3 | 47.4 (47.4–50.9) | 34.7 (34.5–35.1) | -26.8% | equal (`5e70070e18362152`) |
| 4 | 59.9 (59.9–60.1) | 39.3 (37.4–39.5) | -34.4% | equal (`320297f9e5943262`) |
| 5 | 76.5 (76.4–79.0) | 44.5 (44.5–46.1) | -41.8% | equal (`35d080c2abf76272`) |
| 6 | 88.3 (88.3–88.8) | 45.2 (44.4–47.1) | -48.8% | equal (`10df575f8bc4f29f`) |
| 7 | 88.8 (88.6–88.9) | 54.9 (54.8–57.7) | -38.2% | equal (`c0516360f21f91cc`) |
| 8 | 102.0 (99.4–102.1) | 57.7 (57.6–59.8) | -43.4% | equal (`bd597fad3a221832`) |

## 3. Cold-Weight Stage Breakdown (`STRATA_BENCH_HCF=1 fused_gr_bench.exe 200 1 8 16`)

3 independent runs (`fused_gr_bench_cold16_run1..3.txt`, 16 rotating weight sets > L2). Values below are from Run 1 / Run 3 (all 3 runs consistent within ~2 us):

| T | `fast 0` (old bf16) read / norm / down / up (us) | `fast 1` (`STRATA_HC_FAST=1`) read / norm / down / up (us) | `fast 2` (`Q8_0`) read (us) | `fast 1` vs `fast 0` |
| ---: | --- | --- | ---: | ---: |
| 1 | 51.8 / 10.3 / 24.6 / 20.4 | 48.1 / 10.3 / 20.5 / 20.4 | 31.4 | -7.1% |
| 2 | 54.9 / 10.3 / 26.6 / 20.4 | 52.8 / 10.3 / 20.5 / 22.5 | 35.0 | -3.8% |
| 3 | 61.1 / 10.3 / 28.7 / 22.5 | 55.3 / 10.3 / 22.5 / 24.4 | 41.4 | -9.5% |
| 4 | 68.1 / 10.3 / 32.8 / 26.6 | 55.2 / 10.3 / 22.5 / 24.6 | 42.6 | -18.9% |
| 5 | 84.8 / 10.3 / 45.1 / 32.7 | 55.9 / 10.3 / 22.5 / 24.5 | 51.9 | -34.1% |
| 6 | 97.5 / 10.3 / 49.2 / 38.9 | 60.9 / 10.3 / 24.6 / 28.7 | 55.7 | -37.5% |
| 7 | 98.3 / 10.3 / 57.3 / 34.8 | 60.7 / 10.3 / 24.6 / 28.6 | 60.7 | -38.3% |
| 8 | 108.6 / 10.3 / 61.4 / 38.9 | 64.6 / 10.3 / 26.7 / 30.7 | 66.2 | -40.5% |

## Takeaways & Scope Limits

- **Passed:** `hc_fast_parity` (3072/3072 bitwise equal) and `fused_gr_bench` (warm and cold-16, all bitwise equal). `STRATA_HC_FAST=1` wins at every `T = 1..8` on this 36-SM `sm_120` GPU; on cold weights at `T = 2..3`, `up` is slightly slower (+2 us) while `down` wins enough for a net speedup, and at `T = 4..8` both `down` and `up` win substantially (even slightly faster than the non-bitwise Q8 read at `T = 8`).
- **Not run:** Full end-to-end model decode A/B with `STRATA_HC_FAST=1` (only the standalone parity + microbenchmark requested in PR #7709).
