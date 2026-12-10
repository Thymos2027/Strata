# Qwen4-35B-A3B (`UD-IQ3_XXS`) Decode Tuning & DFlash2 A/B on RTX 5060 Ti 16 GB

Measured on **2026-12-09** on Windows 11, NVIDIA GeForce RTX 5060 Ti 16 GB (`sm_120`, PCIe 5.0 x8, driver `610.88`), Intel Core i7-12700, 128 GB DDR4.

## Provenance & Setup

- Strata commit: `db3e3e8f6` (synced to `upstream/main` `3c18849d1`, Strata 0.2.29 / engine **`strata 0.1.78`**)
- Engine binary: `build-native-baseline/build-q4lite-3c18849d1-cuda132-sm120/strata.exe` (CUDA 13.2.51, MSVC 19.42, `-DSTRATA_GEOMETRY=q4_lite -DCMAKE_CUDA_ARCHITECTURES=120`)
- Model: Unsloth `Qwen4-35B-A3B-UD-IQ3_XXS` (`trunk40.gguf`, `pack-trunk40`, shard 2 IQ4_NL PLE, calibrated profile `terminal/data/qwen4_strp_ranks.bin`)
- Drafters compared:
  - In-file `blk.40` MTP (`mtp-rt-blk40`, `native Q4_K/Q4_K`, `542 MiB` VRAM)
  - Official `RadixArk/Qwen4-35B-A3B-Dflash2` (`e2d573467f835d61d460885e34eb2b0fdd52f187`, packed to `qwen4-35b-a3b-dflash2.q4_0-selq4.pack`, `222,655,488 B`, SHA-256 `5998c27230a728413d0011a3f9522ea9f856b1ccd8d7f078c4a3335b62ff008b`)
- Common controlled flags: `--max-context 131072 --kv int8 --kv-resident 32768 --prefill 4096 --prompt-cache 0 --conversation-cache-mib 0 --expert-cache auto`
- Workload: 1 warm-up + 2 repeats × 3 prompts (`code`, `prose`, `json`, each `max_tokens=256`, `temperature=0`, `enable_thinking=false`, verified `cache_n == 0`).
- Harness: [`run_decode_ab.py`](run_decode_ab.py)

## Results

### Sweep 1: MTP Tuning (`sweep-20261209-125508/summary.json`)

Note: Windows WDDM enforces a minimum `1280 MiB` VRAM reserve floor in `serve.server` when `--vram-reserve-mib 512` is passed.

| Arm | Key settings | Resident slots / free VRAM | `code` (tok/s) | `prose` (tok/s) | `json` (tok/s) | Overall median | vs `mtp_base` |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| `mtp_base` | reserve `1536`, `--spec 3 --spec-min-p 0.5`, no draft vocab | `6,535` / `1,663 MiB` | 152.7 | 127.9 | 153.5 | **149.2** | baseline |
| `mtp_lowres` | reserve `1280` + `--mtp-draft-vocab draft_vocab.bin` | `6,603` / `1,413 MiB` | 162.4 | 134.9 | 169.4 | **160.4** | **+7.5%** |
| `mtp_tuned` | + `--spec 4 --spec-min-p 0.45 --pcie-frac 0.50 --pool-affinity p-cores`, `STRATA_ADAPT_OVERLAP=1` | `6,631` / `1,373 MiB` | 162.1 | 139.2 | 182.9 | **162.1** | **+8.6%** |
| `mtp_tuned_cost` | `mtp_tuned` + `STRATA_SPEC_COST=1` | `6,626` / `1,387 MiB` | 167.4 | 138.2 | 176.4 | **167.4** | **+12.2%** |

### Sweep 2: DFlash2 vs Best MTP Anchor (`sweep-20261209-125841/summary.json`)

| Arm | Key settings | Resident slots / free VRAM | `code` (tok/s) | `prose` (tok/s) | `json` (tok/s) | Overall median | vs `mtp_tuned_cost` |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| `mtp_tuned_cost` | anchor (same as Sweep 1) | `6,616` / `1,361 MiB` | 164.1 | 149.9 | 180.7 | **164.1** | anchor |
| **`df2_c035`** | `--draft dflash2 --draft-tap block-input --mtp-draft-vocab draft_vocab.bin --spec 6 --draft-conf 0.35` | **`6,738`** / `1,464 MiB` | **226.8** | **162.6** | **247.2** | **226.8** | **+38.2%** (+52.0% vs `mtp_base`) |
| **`df2_c050`** | same with `--draft-conf 0.5` | `6,714` / `1,534 MiB` | **230.7** (peak 247.3) | 152.8 | **249.9** (peak 260.0) | **226.9** | **+38.3%** (+52.1% vs `mtp_base`) |
| `df2_c035_tuned` | `df2_c035` + `--pcie-frac 0.50 --pool-affinity p-cores`, `STRATA_ADAPT_OVERLAP=1` | `6,741` / `1,460 MiB` | 216.5 | 156.1 | 237.9 | **214.6** | +30.8% |
| `df2_c050_tuned` | `df2_c050` + `--pcie-frac 0.50 --pool-affinity p-cores`, `STRATA_ADAPT_OVERLAP=1` | `6,722` / `1,509 MiB` | 224.0 | **165.6** | 243.1 | **224.0** | +36.5% |

## Takeaways & Deployed Production Config

1. **Biggest win: switching MTP -> DFlash2 (`q4_0-selq4`, `--spec 6 --draft-conf 0.35`)**: jumps overall decode from `149.2` -> **`226.8 tok/s` (+52.0%)** (code `226.8`, prose `162.6`, JSON `247.2`), while simultaneously freeing ~100–200 MiB of VRAM and fitting ~120–200 more resident experts (`6,738` slots vs `6,535`).
2. **Best zero-download MTP win**: adding `--mtp-draft-vocab draft_vocab.bin` (+7.5% alone) plus `--spec 4 --spec-min-p 0.45 --pcie-frac 0.50 --pool-affinity p-cores`, `STRATA_ADAPT_OVERLAP=1`, `STRATA_SPEC_COST=1` (+12.2% total to `164.1–167.4 tok/s`).
3. **Why extra pool/overlap overrides were dropped for DFlash2**: on DFlash2's 6-token verify windows, fixing `--pcie-frac 0.50` / `p-cores` + `STRATA_ADAPT_OVERLAP=1` slightly reduced code/JSON throughput compared to engine defaults.
4. **Deployed on `http://127.0.0.1:8080`**: `df2_c035` (`--vram-reserve-mib 1280 --draft dflash2 --draft-model ...q4_0-selq4.pack --draft-tap block-input --draft-fallback none --mtp-draft-vocab draft_vocab.bin --spec 6 --draft-conf 0.35`).

## Scope & Limits

- **Measured:** Short-prompt 256-token greedy decode (`enable_thinking: false`, `cache_n = 0`) across 3 task types, 2 repeats per arm. Note that greedy output hashes varied across arms and repeats (expected with `STRATA_ADAPT_FETCH=2` on <= 16 GB cards and partial GPU/CPU rounding differences).
- **Not measured:** Long-context (32K–128K) decode throughput, thinking-on generations, multi-slot concurrency, or quality/needle recall parity.
