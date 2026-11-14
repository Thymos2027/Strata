# Community benchmark on NVIDIA GeForce RTX 5060 Ti

Measured on 2026-11-08 with `tools/strata_bench.py` (suite 1, 3 runs per test, medians with ranges). Speeds are the engine's own timings; first-token times are measured by the client over HTTP. Speed only: no correctness check was run.

## Hardware and software

- GPU and VRAM: NVIDIA GeForce RTX 5060 Ti, 16 GiB VRAM
- CPU: 12th Gen Intel(R) Core(TM) i7-12700 (12 cores, 20 threads); installed RAM: 127.7 GiB; storage: Micron MTFDKBA512TFK SSD/NVMe; KINGSTON SA400S37960G SSD/SATA; ZHITAI TiPro9000 4TB SSD/NVMe
- OS: Windows 11 (10.0.26200); GPU driver: 610.88; CUDA (driver supports up to): 13.3
- Strata: project 0.1.58, commit 79364cec; engine 0.1.58
- GPU detail (after the run, near idle): power_limit_w=180.00, power_draw_w=95.39, pcie=gen5 x8, pstate=P0, temp_c=52
- Background workloads: not recorded (GPU power limit/draw read above)

## Model and configuration

- Model and quantization: qwen3.8-flash-next-iq3_s
- Context: 32768 tokens; parallel slots: 1
- Settings: the install's own configuration, unchanged (cuda backend); thinking off for the suite; temperature 0

```text
strata.exe --pack strata-pack --native Qwen3.8-Flash-Next-GSQ-RCO-IQ3_S-00001-of-00002.gguf --ple-gguf Qwen3.8-Flash-Next-GSQ-RCO-IQ3_S-00002-of-00002.gguf --expert-profile expert-profile.bin --expert-cache 1500 --prefill auto --spec 4 --spec-min-p 0.5 --mtp rt --max-context 32768 --kv int8 --kv-resident 32768 --vram-reserve-mib 1024 --pool-affinity p-cores
```

## Method

Run by `python tools/strata_bench.py --clients 4 --long` against the HTTP API of a Strata server (started by the benchmark from the install configuration); model loading is not timed. One warm-up chat and a 1K prompt are discarded first. Every prompt starts with a unique tag, so the conversation cache cannot help the fresh-prompt tests.

- short chat: the three questions of `tools/ab_engine.py`, up to 100 new tokens, 3 runs
- 4K / 16K prompts: generated word lists sized by a calibration request, 24 new tokens, 3 fresh prompts each
- agent session: system prompt and four tools, then 5 turns that each add about 1500 words of a project file and continue from the model's own earlier answers (the way agent clients resend a conversation), 64 new tokens per turn, 3 sessions; the cache numbers come from the answer's usage (`cached_tokens`) and timings (`prompt_n`)
- concurrency (when run): N requests sent at the same moment, total tokens over the wall time of the burst, latency over all requests

## Results

| Configuration | Actual prompt tokens | Reused tokens | Generated tokens | Runs | Prompt tok/s median and range | Decode tok/s median and range | TTFT seconds median and range |
| --- | ---: | ---: | ---: | ---: | --- | --- | --- |
| short chat | 46 (43-51) | 0 | 100 (100-100) | 9 | not measured | 36.2 (33.6-50.5) | 0.86 (0.73-1.14) |
| 4K prompt, fresh | 4019 (4019-4019) | 0 (0-0) | 24 cap | 3 | 1112.3 (1097.4-1142.1) | not measured | 3.65 (3.56-3.70) |
| 16K prompt, fresh | 16058 (16058-16058) | 0 (0-0) | 24 cap | 3 | 1387.9 (1378.4-1400.2) | not measured | 11.61 (11.50-11.70) |
| agent session, follow-up turns | 13571 (13548-13615) at the last turn | see below | up to 64 | 3 | see below | 44.3 (39.7-71.1) | 3.12 (2.31-3.35) |

Ranges are the lowest and highest of the runs; `Runs` counts requests that returned a token.

### Agent session (conversation cache)

Cache hit over the follow-up turns: 69.8 % (69.7-69.8); earlier-turn tokens read again per session: 4 (3-74) (earlier turns that the cache did not hold; the 12723 (12716-12723) new tokens of the files are read once); first turn (nothing cached) first token: 2.13 s (1.98-2.25).

| Turn (run 1) | Prompt tokens | Reused | Read | Prompt tok/s | First token (s) | Decode tok/s |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0 | 609 | 0 | 609 | 315.8 | 1.98 | 25.7 |
| 1 | 3817 | 612 | 3205 | 1038.3 | 3.119 | 43.3 |
| 2 | 5350 | 3880 | 1470 | 640.9 | 2.347 | 71.1 |
| 3 | 8594 | 5419 | 3175 | 997.0 | 3.241 | 65.5 |
| 4 | 10798 | 8634 | 2164 | 811.8 | 2.759 | 50.8 |
| 5 | 13548 | 10843 | 2705 | 873.1 | 3.131 | 52.9 |

### Concurrency: 4 clients

Total 31.4 tok/s (30.8-32.9); first token p50 7.286 s, p95 13.823 s; request latency p50 10.256 s, p95 16.446 s; errors 0. Server parallel slots: 1 (requests beyond that wait their turn).

### Skipped and failed

- skipped 32K: the context is 32768 tokens

Per-request data: `results.json`. Engine log lines from the start: `engine-log-excerpt.txt` (when this run started the server).

## Correctness and limitations

Not measured: this is a speed suite. The conversation uses the model's own replies, so token counts differ a little between runs. Machine details come from the server, `nvidia-smi`/`rocm-smi` and the OS; background load is not recorded. Total time of the suite: 211 s.
