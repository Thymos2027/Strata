# 本机 Qwen3.8 四量化 benchmark

2026-11-16 状态：本轮已阶段性收尾，以下“下一步”和启动记录保留为历史。已完成、失败、未测及恢复条件以 [阶段归档](README.md) 和 [综合复核](COMPREHENSIVE_REVIEW.md) 为准；不自动执行原计划中的剩余项。

2026-11-14。使用已校验的 ISTA-DASLab 原版 Q2_0、IQ2_XS、IQ3_XXS、IQ3_S，在同一 RTX 5060 Ti 16GB / i7-12700 / 128GB RAM 上运行。下载证据见 `../../tobeo-20261112/qwen38-four-quants/`。固定引擎为本机已构建的 0.1.58 CUDA `c4d90462`。报告将按量化区分完整配置，不把不同布局的差异解释成量化本身的影响。

## 准备与门槛

1. 三种新量化用 `tools/iq_pack.py` 分别生成原生 pack，不生成完整 `experts.bin`；保留转换日志并检查 `index.txt`、`native_experts.txt`、`tokenizer` 和 `conversions.json`。IQ3_S 使用已验证的现有 pack。
2. 各模型独立启动，在 loopback 18194 端口进行真实 HTTP 请求：关闭思考的 `17×19` 和 I1 JSON，均须得到正确正文、usage 与 engine timings。记录实际专家槽、显存余量及引擎日志。预检失败即停，保留此前模型结果；后台任务清理自己的服务，保留现有 8080 服务。
3. 预检通过后，冻结各量化的长上下文配置及请求矩阵。性能：128、512、1024、4096、32K、64K、128K、260K prompt，每格 3 次、256 输出上限；每条保存输入长度、复用数、prefill/decode、TTFT、总耗时与完整答复。每个上下文档在先导请求检查显存、commit 与输出质量；不满足门槛则记录失败并跳过该档。各量化分别做深度 recall、语言/工具/代码评测、MTP/缓存与并发、超上下文和取消恢复。至少一小时混合请求 soak 只在资源安全和短请求质量通过后执行。
4. 标准协议草案单列，不能与上面关闭思考的社区矩阵混合。2026-11-08 IQ3_S 的思考模式曾 0/12 正确，见 `../../tobeo-20261108/comprehensive-benchmark/`；必须保留正确性失败，不用速度数字掩盖。

长时间步骤使用独立后台进程，状态、原始响应和错误日志留在本目录。阶段结束后人工核对，未完成项保持未完成。

## 2026-11-14 首次准备结果

`preparation-runs/` 中 Q2_0 pack 和两条短请求已通过。IQ2_XS pack 成功生成、服务正常启动，实际 1558 个专家槽，预检后余 6624 MiB 显存；但两条短请求都生成乱码式正文并达到 96-token 上限，未通过质量门槛。流程按计划停止，IQ3_XXS 尚未转换，IQ3_S 尚未在这一轮复核。IQ2_XS 服务日志的 MTP 草稿接受分别为 0/65、0/41，只是线索，尚不能归因于 MTP。

有界诊断由 `diagnose_iq2.py` 在后台进行：重新核验 IQ2_XS 两个分片的 SHA-256，依次去掉 MTP 路径、关闭 route-tail skip、关闭短提示 CPU share；每档独立启动并保存两条完整响应，遇到两题均正确即停。诊断只用于定位问题，不把不同配置混入同一 benchmark 表。

诊断已按计划结束，见[IQ2_XS 诊断复核](IQ2_DIAGNOSTIC_REVIEW.md)：两份分片 SHA-256 匹配，三档都未恢复正确回答。IQ2_XS 保留为质量失败项。`resume_other_quants.py` 从 IQ3_XXS 和 IQ3_S 继续准备及短请求预检，写入独立的 `remaining-preparation-runs/`，不覆盖首次失败记录。长矩阵仍未启动。

独立续跑在 IQ3_XXS 的质量门槛停止，见[失败复核](IQ3XXS_FAILURE.md)。IQ3_XXS pack 和服务启动均成功，两条短答无关且夹杂乱码，余 4809 MiB 显存；未到 IQ3_S。IQ3_S 已转到单独的 `iq3s-preparation-runs/` 流程。IQ2_XS、IQ3_XXS 不能进入有效回答的速度比较；在定位前保留为失败项。

IQ3_S 的独立预检已[复核](IQ3S_SMOKE_REVIEW.md)：`323` 正确；I1 的 JSON 键值正确，但加了 Markdown 代码围栏，未通过预先规定的严格格式门槛。该流程保留为失败，不修改原判定。以后若同时统计语义正确与格式正确，应预先定义两项并并列报告。

## 2026-11-15 全矩阵启动

用户明确要求在已知质量失败的情况下继续做四量化全面测量。新流程见 `run_comprehensive.py`，结果写入独立的 `comprehensive-runs/`，不覆盖上述失败记录。质量失败保留为失败，性能行只说明完成请求时的速度，不作为模型可用或正确的证明。

每个量化依次运行：131,072 context 下的 128、512、1024、4096、32768、64000、127999-token 目标输入，每格三次、256-token 输出上限；262,144 context 下的 260000-token 三次；短问答、英日语言、三深度 needle、四请求并发、标准协议草案套件、MTP 关闭/缓存开启/CPU share 关闭配置对照。IQ3_S 增加一小时混合请求 soak。记录实际 prompt tokens、usage、engine timings、TTFT、输出正文、资源和配置。输入长度由短请求校准，偏离目标 4% 的行单独标注；不把未达到输出上限的行当作同等工作量。长上下文和单项错误按模型隔离记录；剩余步骤继续。内存少于 8 GiB 或显存少于 850 MiB 时停止该档请求，保留失败证据。

这次脚本尚未覆盖 HumanEval 0–39 的正式 EvalPlus 判分、工具调用正确性、取消/超上下文恢复和完整的多配置并发吞吐；这些在结果复核后继续执行并明确列为未测。标准套件仍按 `docs/BENCHMARK_PROTOCOL.md` 的草案状态报告，不将其称为正式通过。

后台 PID 45176，于 11:09:45 CST 启动；状态和日志见 `comprehensive-runs/status.json`、`runner.stdout.log`、`runner.stderr.log`。11:10:38 CST 短检已进入 Q2_0 校准：新服务报告 1500 个实际专家槽，加载后余 6618 MiB 显存、43.28 GiB 可用系统内存。首个真实请求返回 `7`，39 prompt tokens、0 reused、2 output tokens，客户端 TTFT 0.554 秒、总耗时 0.629 秒，usage 与 engine timings 均存在。上述只验证启动和短请求，不代表任何长输入或质量评测完成。
