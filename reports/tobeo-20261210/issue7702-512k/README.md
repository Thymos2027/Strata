# Issue #7702 512K + `--resident-budget-gib 64` Follow-Up (2026-12-10)

Follow-up requested by `@parn118-del` on [Issue #7702](https://github.com/Niko1221/Strata/issues/7702#issuecomment-7372871933) to test our IQ4_XS pack with `512K` context + `--resident-budget-gib 64` + `--conversation-cache-mib 8192` + `--prefill auto:32768`.

- Engine: unmodified `upstream/main` `03bb4f48b` (`strata 0.1.72`, CUDA `13.2.51`, `sm_120`), matching our prior `#7702` run and `@parn118-del`'s `0.1.72` run.
- Hardware / OS: RTX 5060 Ti 16 GB (`sm_120`, 36 SMs), driver `610.88`, Windows 11, i7-12700, 128 GB DDR4.
- Model & settings: `Qwen3.8-Flash-Next-Unsloth-UD-IQ4_XS-v31`, `--max-context 524288 --kv int8 --kv-resident 32768 --resident-budget-gib 64 --conversation-cache-mib 8192 --prefill auto:32768 --spec 4 --mtp ... --vram-reserve-mib 1536 --prompt-cache 0 --ple-io direct --expert-profile expert-profile.bin`, `STRATA_PF_FUSED=1 STRATA_PF_SYNC_DEBUG=1`.
- Observed layout: `6.19 GiB` pinned streaming KV, `FileExpertSource` resident RAM mode (`55.36–55.37 GiB` page-locked & mapped in RAM), `2,453–2,459` GPU expert slots (`5.65–5.66 GiB`), `2,082` lend slots, effective prefill chunk `10,496` (`ring 96`), `1,598–1,604 MiB` VRAM free after load (`nvidia-smi` `1,369–1,564 MiB` free).
- Result: **6/6 requests passed across 2 fresh starts** (`4× 1,199 tok` on staged fused entry + `2× 43,580–43,581 tok` reaching `strata: prompt experts on the fused int8 kernels (STRATA_PF_FUSED=1, #136)` at `1,255–1,276 tok/s`, all `cache_n = 0`, `6/6` needle hit, `0` crashes, `0` `STRATA_PF_SYNC_DEBUG` faults).
- Outside this test: `--vision` (no mmproj installed locally for Qwen3.8-Flash-Next), `UD-Q4_K_XL` (Q4_K/Q5_K quant family), RTX 5090 (`grid 170`), driver `621.40`, and an effective `32,768` prefill chunk.
