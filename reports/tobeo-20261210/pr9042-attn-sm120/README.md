# PR #9042 (`STRATA_ATTN_SM120_EXACT`) Independent Windows 11 36-SM `sm_120` Verification (2026-12-10)

- PR: [Niko1221/Strata#9042](https://github.com/Niko1221/Strata/pull/9042) head `7520e32f4` (base `3c18849d1`, `strata 0.1.78`, `q4_lite` geometry)
- Hardware / OS: RTX 5060 Ti 16 GB (`sm_120`, **36 SMs**, display on same card), driver `610.88`, Windows 11, Intel Core i7-12700, 128 GB DDR4, MSVC `14.42`, CUDA `13.2.51`

## Results

### 1. Build, Bitwise Unit Parity & Resource Usage (Windows MSVC 14.42 + CUDA 13.2.51)
- `cmake --build build --target strata qsa_merge_daily_parity` (`q4_lite`, `sm_120`): clean build (`[179/179]`)
- `qsa_merge_daily_parity.exe` on `NVIDIA GeForce RTX 5060 Ti (12.0)` (`1,168` cases, `14,159,360` nonzero output values across `fp16`, `int8`, `q4_0`, `k8v4`):
  - Unset default: **PASS** (`0` differ)
  - `STRATA_ATTN_SM120_EXACT=1 STRATA_ATTN_MERGE_V2=1`: **PASS** (`0` differ)
  - `STRATA_ATTN_SM120_EXACT=1 STRATA_ATTN_MERGE_V2=0`: **PASS** (`0` differ)
- `cuobjdump --dump-resource-usage qsa_merge_daily_parity.exe` (`attn_chunk_hs2_kernel<0..3, false|true>`):
  - All 8 instantiations: **`STACK:0 LOCAL:0 SHARED:2560`** (`REG:64` for `<0>`, `REG:71` for `<1>`, `REG:72` for `<2>`, `REG:70` for `<3>`).

### 2. End-to-End Interleaved ABBA on 36-SM `sm_120` (`Qwen4-35B-A3B-UD-IQ3_XXS` + DFlash2)
Settings: `--kv int8 --kv-resident 32768 --max-context 131072 --prefill 4096 --vram-reserve-mib 1280 --prompt-cache 0 --conversation-cache-mib 0 --draft dflash2 --spec 6 --draft-conf 0.35`, `max_tokens=256`, `temperature=0`, `enable_thinking=False`, fresh starts (`off, on, on, off`), all `cache_n = 0`.
Actual resident expert slots: `off` `6,751` / `6,749`; `on` `6,739` / `6,745` (`on` ran with 4–12 fewer slots).

| Prompt | `prompt_n` | `STRATA_ATTN_SM120_EXACT=0` (`ab_01`, `ab_04`) | `STRATA_ATTN_SM120_EXACT=1` (`ab_02`, `ab_03`) | Mean delta |
| --- | ---: | --- | --- | ---: |
| `code` | `47` | `223.2`, `218.6` (mean `220.9 tok/s`) | **`236.6`, `227.9`** (mean **`232.3 tok/s`**) | **`+5.1%`** |
| `json` | `58` | `243.3`, `243.5` (mean `243.4 tok/s`) | **`249.7`, `243.5`** (mean **`246.6 tok/s`**) | **`+1.3%`** |
| `ctx_16k` (actual 37.5K) | `37,551` | `141.2`, `160.4` (mean `150.8 tok/s`) | **`160.7`, `169.7`** (mean **`165.2 tok/s`**) | **`+9.5%`** |

Note: `ab_01_off` and `ab_02_on` produced identical SHA-256 (`eab941514b767983`) on `code` (`223.2 -> 236.6 tok/s`, `+6.0%`); other pairs differed in greedy SHA due to partial-VRAM (`66%` resident) CPU/GPU expert boundary + adaptive cache drift across starts, not from QSA attention (which passed 1,168/1,168 bitwise `0-ULP` in `qsa_merge_daily_parity`).

## Limits / Not Run
- `qwen35` (`G=12`) geometry, `B > 1` batched multi-slot path, `Q4_0`/`K8V4` end-to-end model runs (covered in `qsa_merge_daily_parity`, not in `strata` serving), and 100%-resident end-to-end token-SHA parity (partial-VRAM 16 GB card).
