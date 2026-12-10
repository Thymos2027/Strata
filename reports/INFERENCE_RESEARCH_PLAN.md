# Strata 推理研究计划

更新：2026-11-08。本文先列研究方向与当前工作，再列通用方法、依据和缺口；逐项证据见[研究状态](RESEARCH_STATUS.md)、[成果总结](RESEARCH_OUTCOMES.md)及下方清单。旧版阶段方案保留在[历史计划](archive/INFERENCE_RESEARCH_PLAN_LEGACY_20261107.md)。

## 1. 研究方向与交付目标

研究主题是 **资源受限硬件上的高性能 AI 推理**，以 Strata 为实践场景，服务社区正在遇到的真实问题。本机 Windows 11、i7-12700、RTX 5060 Ti 16GB、128GB DDR4 是主要验证环境。Qwen3.8-Flash-Next、Qwen3.6-35B-A3B、DeepSeek V4.1-Flash 三个已在本机短请求通过的模型家族都是可选研究对象；选题不预先绑定某一个模型、算子或优化手段。

目标是把一个具体问题做成社区可复核的贡献：独立验证已有方案、定位并修复问题、补充缺失硬件的数据，或提交有适用边界的性能改进。每项贡献都要能说明用户影响、实验条件、真实结果和限制；负结果也可以有价值。研究不以 trace 数量、构建成功或提交 PR 本身作为完成标准。

性能改进的完整证据链是：固定源码与模型 → 可重建 workload → 明确候选及作用机制 → 正确性门槛 → 同日、无 profiler 的配对测量 → 范围和限制 → 报告或原讨论中的贡献。功能问题和基准报告按各自所需的复现、验证与数据要求交付，不强行套同一性能矩阵。

## 2. 三个研究方向

三个方向是按**问题**分组，不是按模型家族分组。每项的实验边界与完成状态见[第 8 节清单](#8-执行与收尾清单)。

| 方向 | 要回答的问题 | 当前状态与下一步 |
| --- | --- | --- |
| **1. 连续请求漂移** | 固定单卡 IQ3_S 配置下，连续请求是否使可比请求的 decode 或用户可见耗时持续变差？ | [首轮](tobeo-20261108/request-drift/REVIEW.md)和[有效负载复核](tobeo-20261108/request-drift-valid/REVIEW.md)已按预设停止条件收尾；未触发持续下降门槛。结论仅限本机合成请求，不覆盖上游双卡、真实代理和超长上下文。 |
| **2. 16GB 显存下的分层与缓存取舍** | 专家驻留预算变化何时改善或损害实际请求性能与质量？ | **当前方向。**[短请求对照](tobeo-20261108/cache-budget/REVIEW.md)已完成有界分析；长提示输出异常，真实工作负载尚未验收。按[第 3 节](#3-当前执行第二方向)继续。 |
| **3. Qwen3.6 方案的独立验证** | [#5468 层优先预填充](https://github.com/Niko1221/Strata/pull/5468)和[#5467 Flash Attention](https://github.com/Niko1221/Strata/pull/5467)的模型、量化及执行路径是否匹配本机；匹配后收益和代价如何？ | **未启动。**先核对提案与本机文件及路径，再定正确性、显存和真实请求的配对实验；两项实现归原作者。 |

## 3. 当前执行：第二方向

本机 0.1.58、单卡 IQ3_S 的 1500/2300/2500 专家缓存预算对照，已测得实际槽位与一个同输出短合成请求的速度范围；2300 档自身波动较大。重复 CSV 长提示产生不相关内容和短错误回答，因此不能据此比较长请求的等价 decode，也不能推荐真实使用的预算。具体结果和失败项见[报告](tobeo-20261108/cache-budget/REVIEW.md)。

下一轮先冻结有来源、版本/记录 ID、使用条件和 SHA-256 的聊天及代码任务；记录完整请求体、实际 token 数、输出质量检查与筛选规则。跨预算使用相同请求，分别报告回答质量、TTFT、prefill、decode、总耗时、显存和专家状态。先做小规模输出稳定性检查；若输出跑题或差异超过门槛，保留质量结果并停止等价速度比较。现有数字序列只作为诊断探针。具体请求和停止条件应写入下一轮独立的 `experiment-plan.md`，不得事后按结果挑样本。

## 4. 通用选题与执行方法

三个已烟测的模型家族是可用验证对象，不是上面三个方向的对应关系。Qwen3.8 的缓存与客户端体验已有[亲和性起点](tobeo-20261029/flash-next-affinity/README.md)；Qwen3.6 的候选实现有[复制切片验证](tobeo-20261030/qwen36-copy3905/README.md)和[诊断边界](tobeo-20261101/qwen36-wpr-review/DECISION.md)；DeepSeek 的资源分层有[Windows 单卡案例](tobeo-20261029/deepseek41-case/REPORT.md)。跨模型研究共性问题时，分别核对各自的配置、量化和引擎路径。

选题先看社区需求、本机能否复现、现有讨论缺什么硬件证据，以及结果能否帮助维护者或用户决策。开跑前在独立日期目录写一页 `experiment-plan.md`：

1. **问题与价值**：哪个用户行为受影响，上游是否已有处理或讨论。
2. **可判定的结果**：预定指标、继续或停止门槛；性能与回答质量分开。
3. **最小实验范围**：固定请求、模型文件 SHA-256、源码/二进制、配置、采样、缓存、专家布局和后台负载；选与问题相符的长度和对照组。
4. **正确性门槛**：相关测试、输出检查、必要的数值容差及任务验收。
5. **性能与停止条件**：同机同日、无 profiler 的重复配对，保留逐次结果、波动、失败和环境状态；无法复现或差异在噪声内时有界收尾。

构建每个受影响的后端；编译与硬件运行分开报告。每轮结束恢复原服务并核对状态；长时间任务按本仓库 `AGENTS.md` 的后台流程执行。

## 5. 当前依据与缺口

以下是跨方向的证据边界总结，不构成新的待办清单或模型优先级。

| 已有依据 | 它能支持什么 | 仍缺什么 |
| --- | --- | --- |
| [0.1.58 本机三模型短请求](../build-native-baseline/merge-c4d90462/status.json) | CUDA 构建、加载及各一次短请求通过 | 新版长上下文、数值回归、并发和性能未验收 |
| [第一方向两轮结果](tobeo-20261108/request-drift-valid/REVIEW.md) | 固定 IQ3_S 合成负载下，预设持续下降门槛未触发 | 真实代理、双卡、超长上下文和根因对照 |
| [第二方向预算对照](tobeo-20261108/cache-budget/REVIEW.md) | 预算改变实际槽位；同输出短探针有有界速度数据 | 代表性请求、长提示质量稳定性和可归因的收益 |
| [Qwen3.6 既有验证与诊断](tobeo-20261030/qwen36-copy3905/README.md) | 旧版固定布局的复制切片收益与受控 trace 线索 | 不代表 #5468、#5467 或 0.1.58 的收益；[迟启动根因](tobeo-20261101/qwen36-wpr-review/DECISION.md)未知 |
| [Flash-Next 亲和性实验](tobeo-20261029/flash-next-affinity/README.md)与[DeepSeek Windows 案例](tobeo-20261029/deepseek41-case/REPORT.md) | 各自固定版本的 CPU 布局或资源预算边界 | 不证明新版及其他工作负载上的稳定收益 |

## 6. 暂不启动的方向

- **迟启动根因追踪**：原版无 profiler 根因未知。仅当有具体单因素改动、可区分的观测指标和停止条件时重开；不为了勾选旧清单继续采 ETW。
- **没有问题定义的 GQA、Flash Attention、MTP、缓存或 CUDA Graph 新实现**：先核对当前上游、用户影响与真实关键路径；大功能或默认变更前按[贡献规则](../CONTRIBUTING.md)讨论范围。旧版阶段设计仅供[历史追溯](archive/INFERENCE_RESEARCH_PLAN_LEGACY_20261107.md)。
- **Unsloth `UD-IQ3_XXS`**：下载按用户要求暂停，未全量校验或运行，不作为当前实验依赖。

## 7. 交付与记录

每次实验保留固定 revision、命令、模型与配置身份、逐次结果和失败项。报告把 Passed、Failed、Not run 分开；静态判断标为未实测。已有方案的验证交回原 issue/PR，说明实现归属。较大功能、重构或默认变更先按[CONTRIBUTING.md](../CONTRIBUTING.md)与维护者商定范围。标准 benchmark 协议仍按[当前文档](../docs/BENCHMARK_PROTOCOL.md)判断，不将本机专项实验自动称为标准结果。原始逐项历史见[执行记录](archive/EXECUTION_LOG.md)。

## 8. 执行与收尾清单

这里仅保留最近完成和明确暂停的事项。历史 `[ ]` 保留在[执行记录](archive/EXECUTION_LOG.md)，不自动成为当前待办。每次完成本仓库任务前核对本节，以真实结果标记日期、证据和验证范围。

### 已完成：第一方向（连续请求性能漂移）

- [x] 2026-11-08：完成 [IQ3_S 连续请求漂移有界实验](tobeo-20261108/request-drift/REVIEW.md)。第三次运行 46 条请求、20 条同输出固定探针；稳定基线 99.6–100.1 tok/s，末段三个检查点 104.5、97.2、95.2 tok/s，未满足预设持续下降条件。证据：结果报告及本机 `runs/status.json`、响应和日志。仅覆盖本机 0.1.58、单卡、IQ3_S，实际对话最长 2449 prompt token；24 轮中 21 轮短回答，未完成长代理会话验收。前两次脚本/质量门槛停机记录保留在 `runs-failed-01/02/`。
- [x] 2026-11-08：完成[IQ3_S 有效负载复核](tobeo-20261108/request-drift-valid/REVIEW.md)，本机第一方向按停止条件收尾。6 轮小试验通过结构门槛，随后 24 轮正式对话达到 8188 prompt token；13 条固定探针同输出，基线 102.1–105.9 tok/s，末段 98.0、94.3、89.9 tok/s，未触发预设三点均低至少 15% 的漂移/重启门槛。证据：报告及本机 `runs/status.json`、逐次响应与日志。仅覆盖本机 0.1.58、单卡 IQ3_S 和重复情境的合成对话；答复质量不等于结构性通过，未做重启或根因对照。#5490 的真实 OpenCode、双卡 IQ3_XXS 和 90K–300K 上下文仍未验证，不把本机结果当成原 issue 的未复现。

### 第二方向：当前实验

- [x] 2026-11-08：完成第二方向的[专家缓存预算短提示有界对照](tobeo-20261108/cache-budget/REVIEW.md)。1500/2300/2500 三档各两次，六条短提示同输入、同 384-token 输出和 288/288 草稿接受；实际槽位 1934/2975/3238。原流程第 5 档长提示异常停止，第六档短提示从 `runs-resume-06/` 独立补齐；原始状态在本机 `runs/`。仅支持一个短合成请求的资源取舍线索，2300 档内部波动大，不据此排序或改默认值。
- [ ] 第二方向的长提示端到端取舍和输出稳定性尚未验收：相同 2581-token 提示在独立启动中出现无关数学题、HTML 和 7-token 错误样式正文；同一 2500 预算也有不同输出。见[结果报告](tobeo-20261108/cache-budget/REVIEW.md)。它与第一方向的短答/跑题同属用户可见异常线索，但未证实同根因，也不重开已按停止条件收尾的持续 decode 漂移实验。现有提示是手写、重复的合成诊断负载；下一步需冻结可追溯的真实任务样本，并独立控制路由与自适应状态，核对输出身份后再评估实际请求收益。

### 第三方向：尚未启动

- [ ] 核对 #5468、#5467 的目标模型、量化、实现路径和本机现有文件是否匹配；匹配后另立实验计划，验证正确性、显存和请求收益。尚无本机运行结果，不标记完成。

### 已完成：PCIe 分工对照

- [x] 2026-11-07：只读核算 2026-10 TDR 后低 HtoD 会话的 Flash-Next 日常请求，补出同会话 7381/6550/8561-token 长回答、专家命中、PCIe 路由条目和未配对的限制。证据：[旧证据](tobeo-20261107/pcie-resilience/old-evidence.md)及其原日志入口。仅回顾既有日志，未新增正常/异常链路性能对照。
- [x] 2026-11-08 复核：按[实验计划](tobeo-20261107/pcie-resilience/experiment-plan.md)完成正常链路下 IQ3_S 的六次独立启动、十二条正式请求，记录模型/二进制 SHA-256、24.915755 GB/s 独立 HtoD、2975 个相同实际槽位及逐次输出。数字序列的六次输出相同；代码请求跨分工输出不同，已排除同输出速度配对。证据：[结果报告](tobeo-20261107/pcie-resilience/REVIEW.md)和本机 `runs/status.json`、响应与日志。仅覆盖 0.1.58、本机、正常链路、两个 384-token 合成请求；没有模拟 TDR 或验收慢链路因果效应。两次请求前失败保留在 `runs-failed-01/02/`。

### 暂停事项

- [ ] Unsloth Qwen3.8-Flash-Next Dynamic v3.1 `UD-IQ3_XXS` 四分片下载与校验。2026-11-09 应用户要求恢复后台下载后再次暂停；第一分片 10,946,618 字节已校验，第二分片保留 249,561,088 字节 `.part` 供断点续传，第三、四分片未下载。进程已停止，状态与日志位于 `D:\Models\Qwen\Qwen3.8-Flash-Next-Unsloth-UD-IQ3_XXS-v31`。未完成全量下载、校验或模型运行；详情见[原始清单](archive/EXECUTION_LOG.md)。

### 近期里程碑

- [x] 2026-11-07：合并上游 `146df3c46`，本地提交 `c4d90462`；随后在 RTX 5060 Ti 上完成 CUDA 0.1.58 的三个引擎目标构建和 Qwen3.8、Qwen3.6、DeepSeek V4.1 各一次短请求。证据：[构建与模型验证状态](../build-native-baseline/merge-c4d90462/status.json)。仅覆盖本机加载与短请求；长上下文、并发、性能和其他后端未验证。

### 文档维护

- [x] 2026-12-01：核对 ModelScope 的 Unsloth `UD-IQ4_XS-v31` 四分片大小与已有 SHA-256 下载验收记录，并用 Strata 生成本地 `strata-pack`。证据：模型目录的 `status.json`、`%LOCALAPPDATA%/Strata/qwen38-iq4xs-v31/attempt01-failed/launcher.stdout.log`。
- [x] 2026-12-01：在 RTX 5060 Ti 上运行 `UD-IQ4_XS-v31`，开放 Tailscale `100.125.109.37:8082`。本地 CUDA 0.1.58 在 32K、1,737 个专家槽（4.00 GiB）、关闭 MTP 和长窗口 prompt lookup 的配置下通过普通对话及函数调用小样本。请求后剩余 3,708 MiB 显存。从服务宿主机访问 Tailnet 地址，`/v1/models` 未带 key 返回 401，带 key 返回目标模型。证据：`%LOCALAPPDATA%/Strata/qwen38-iq4xs-v31/` 下的 `status.json`、`engine.log`、`chat-probe.json`、`tool-probe.json` 和 `gpu-after-probe.txt`。
- [x] 2026-12-01：将该服务切为免 API key。CUDA 0.1.58 重新通过普通对话和函数调用，主机使用 Tailnet 地址直接请求无凭证 `/v1/models`、`/health` 和 `/v1/chat/completions` 均成功。生效配置保留 `127.0.0.1` 监听，使用 Tailscale Serve 转发 8082。证据：`%LOCALAPPDATA%/Strata/qwen38-iq4xs-v31/` 下的 `status.json`、`chat-probe.json`、`tool-probe.json` 和 `tailnet-no-key-probe.json`。
- [x] 2026-12-01：验证官方签名更新源、散列和包内文件后，切换到 Windows CUDA 13 发行引擎 0.1.70，单槽、256K、Tailscale 免 API key。短对话和函数调用通过，Tailnet `/v1/status` 确认 `engine=0.1.70`、`max_positions=262144`。0.1.66 关闭 MTP 后仍报 CUDA graph 捕获失败，详见 `attempt-0.1.66-no-key-failed-20261201-145131/`。0.1.70 首次切换时，旧重启流程把已验收的 256K 服务被主动停止误判为启动失败，拉起 32K 并占用了升级要归档的日志。已修正主动停止与启动失败的处理，升级和重启共用同一入口，启动失败回退引擎时也保留 256K。证据：`%LOCALAPPDATA%/Strata/qwen38-iq4xs-v31/` 下 `release-engine.json`、`release-switch-interrupted-20261201-154508.json`、`release-switch-status.json`、`server.json` 及探针日志。
- [ ] 2026-12-01：在 `xxppb` 的 DeepSeek Harness 中配置并验证该服务。`xxppb` 的 SSH 端口可达，当前身份认证未通过，尚未从客户端完成端到端验收。
- [x] 2026-12-01：回读 `UD-IQ4_XS-v31` 的 32K 真实会话日志，完成单槽 64K、128K、256K、512K 的 KV 容量估算。最后一条已完成请求用 24,069 prompt tokens（复用 24,036），生成 1,846 tokens，合计占 32K 的 79%；该轮输出上限 6,802。模型首分片 `qwen4exp.context_length=262144`，模型运行中采得空闲显存 3,490 MiB、可用 RAM 44.19 GiB。按 `--kv int8 --kv-resident 32768`，128K 与 256K 的主机 KV 单槽分别约 1.55–1.68 GiB、3.09–3.35 GiB。证据：`%LOCALAPPDATA%/Strata/qwen38-iq4xs-v31/engine.log`、`server.stdout.log`、本地 GGUF 和 [`vram_fit.py`](../terminal/strata_control/vram_fit.py)。本项为日志复核与估算，128K、256K 在这一量化上尚需实测长输入、工具调用和显存峰值。
- [x] 2026-12-01：复核同一会话接近 32K 时的表现。32,203 与 32,209 token 的两个请求各生成 1 token 后以 `length` 结束，服务日志显示均在思考阶段耗尽预算，无正文。证据：`%LOCALAPPDATA%/Strata/qwen38-iq4xs-v31/server.stdout.log` 第 312–317 行及 `engine.log` 第 121、126 行附近。未从 `xxppb` 读取 Harness 会话事件，无法判定这些请求是否为摘要调用或客户端重试。
- [x] 2026-12-01：将 `UD-IQ4_XS-v31` 的免密 Tailscale 服务重启至 256K（262144 tokens）。CUDA 0.1.58 单槽通过短对话和函数调用，Tailnet `/v1/status` 无凭证确认 `max_positions=262144`。启动日志确认 INT8 KV 流式载入，32,768 cells 驻留显存，3.09 GiB KV 在锁页 RAM，1,737 个专家槽；对话探针后余 3,114 MiB 显存。证据：`%LOCALAPPDATA%/Strata/qwen38-iq4xs-v31/` 下 `status.json`、`engine.log`、`chat-probe.json`、`tool-probe.json`。旧 32K 会话日志保存在同目录 `baseline-32k-20261201-151753/`。现有新版升级流程继承 256K；接近 256K 的实际输入和 `xxppb` 客户端升级仍未验收。

- [x] 2026-12-01：将 `upstream/main` 的 `8db8753d5` 合并到本机 `main`（合并提交 `89f40f8bd`），纳入 586 个上游提交。Git 确认无合并冲突，本机 `main` 已包含上游全部提交，应用、服务、终端和引擎源码目录与上游一致。验收范围为 Git 历史及源码差异核对，未构建或运行模型。

- [x] 2026-12-10：完成上游 **Issue #7714** pin-by-need 上限日志补丁并提交 PR [#9063](https://github.com/Niko1221/Strata/pull/9063)（分支 `fix/win-pin-by-need-cap-log`，提交 `6213fcfd3`，基于 `upstream/main` `3c18849d1`，已转为正式审查 Ready for Review）。新增纯策略/格式化头文件 `engine/include/strata/core/pin_by_need_cap.hpp` 及 CPU 单元测试 `pin_by_need_cap_test`（MSVC 14.42 通过）；CUDA 13.2 `sm_120` 构建通过（`check_no_ggml`、`check_no_mmq` 与 `docs` 7/7 均通过），在 128 GB Windows 11 上实机校验 `unset` / `auto` / `44` / `0` 四档启动日志及 `auto` 烟测，并实证 DXGI 共享预算回报 `101.4 GiB`（使 `auto` 上限为 `94.7 GiB`），解释了 `auto` 在本机未触达上限的原因；`@qweqweewqe7-create` 已在 Windows 11 AMD HIP（RX 9070 XT `gfx1201`，128 GB RAM）上零改动编译并实机复验 `6213fcfd3` 四档日志（[#7714 实测](https://github.com/Niko1221/Strata/issues/7714#issuecomment-7579347250)），并已交叉链接至 PR `#9063`。证据：[报告](tobeo-20261210/pin-cap-log-7714/README.md)、`summary.json` 及[原帖跟进](https://github.com/Niko1221/Strata/issues/7714#issuecomment-7558885131)。上游 CI（含 `Backend compile checks`）待维护者批准首次 fork 工作流运行；本机未覆盖 Linux/SYCL 与 `py-tools`，且完整 `cmake-cpu` 受上游既有 `nv8211_rule_test.cpp` MSVC 编译问题阻断。
- [x] 2026-12-10：在 Windows 11 + RTX 5060 Ti 16 GB（`sm_120`，CUDA 13.2.51 / MSVC 14.42）上完成上游 **PR #9040（`STRATA_NATIVE_DENSE_ARENA`）** head `17d224346` 的独立验证。MSVC `dense_arena_test` 19/19 通过；固定 4,934 槽下 `unset` 与基线 `3c18849d1` 显存余量完全一致（`4,388 MiB`，差值 `0 MiB`），开启 `STRATA_NATIVE_DENSE_ARENA=1` 精确回收 **`+568 MiB`**（`4,956 MiB`），并实机确认 `17d2243` 的 `tensor_count_` 修复输出 `492 native projection matrices`。`Qwen4-35B-A3B-UD-IQ3_XXS` + DFlash2 自动槽位 ABBA（4 次冷启动、`cache_n=0`）中常驻专家槽由均值 `6,758` 增至 `7,187.5 / 10,240`（`+429.5` 槽，`+4.2 pp`），各题缓存命中率升 `+1.0–1.3 pp`，decode 均值 `205.6 -> 209.1 tok/s`（噪声内）。证据：[报告](tobeo-20261210/pr9040-dense-arena/README.md)、`summary.json`、`fixed_parity_summary.json` 及[已发布评论](https://github.com/Niko1221/Strata/pull/9040#issuecomment-7559054245)。未覆盖 100% 驻留包 `0-ULP` token 校验、多卡及非 CUDA 后端。
- [x] 2026-12-10：在 Windows 11 + RTX 5060 Ti 16 GB（`sm_120`，**36 SM**，CUDA 13.2.51 / MSVC 14.42）上完成上游 **PR #9042（`STRATA_ATTN_SM120_EXACT`）** head `7520e32f4` 的独立验证。`qsa_merge_daily_parity` 三模式（`unset`、`EXACT=1 MERGE_V2=1`、`EXACT=1 MERGE_V2=0`）均 `1,168/1,168`（`0` 差异、`14,159,360` 非零输出值）通过；`cuobjdump` 确认 8 个 `attn_chunk_hs2_kernel` 实例化均为 `STACK:0 LOCAL:0 SHARED:2560`。`Qwen4-35B-A3B-UD-IQ3_XXS` + DFlash2 端到端 ABBA（4 次冷启动、`cache_n=0`）在 36 SM 上测得：`code` `220.9 -> 232.3 tok/s`（`+5.1%`）、`json` `243.4 -> 246.6 tok/s`（`+1.3%`）、`37.5K` 长上下文 `150.8 -> 165.2 tok/s`（`+9.5%`）。证据：[报告](tobeo-20261210/pr9042-attn-sm120/README.md)、`summary.json` 及[已发布评论](https://github.com/Niko1221/Strata/pull/9042#issuecomment-7559327612)。未覆盖 `qwen35` 几何、`B > 1` 批处理与端到端 `Q4_0`/`K8V4` 服务。
- [x] 2026-12-10：完成上游 **Issue #7702** `512K` 上下文 + `--resident-budget-gib 64` + `--conversation-cache-mib 8192` + `--prefill auto:32768` 跟进复测（未改动 `0.1.72` `03bb4f48b`、`UD-IQ4_XS-v31`、`STRATA_PF_FUSED=1 STRATA_PF_SYNC_DEBUG=1`）。2 次冷启动 × `2×1,199 + 1×43.6K`（`cache_n=0`）全部通过（`6/6` needle 命中、`0` 崩溃、`0` `SYNC_DEBUG` 报错，命中 `55.36–55.37 GiB` 锁页常驻 RAM 模式与 48/48 融合 int8 预填充核），并同步将此前 `#7709` 的单卡 RTX 5060 Ti 数据点转贴至重基后的 **PR #8916**。证据：[报告](tobeo-20261210/issue7702-512k/README.md)、`summary.json`、[#7702 评论](https://github.com/Niko1221/Strata/issues/7702#issuecomment-7559424333)及[#8916 评论](https://github.com/Niko1221/Strata/pull/8916#issuecomment-7559088091)。`--vision`（本机无 Flash-Next mmproj）、`UD-Q4_K_XL`、RTX 5090（`grid 170`）、驱动 `621.40` 与实效 `32K` chunk 仍未覆盖。
- [x] 2026-12-09：下载校验并打包官方 `RadixArk/Qwen4-35B-A3B-Dflash2`（`qwen4-35b-a3b-dflash2.q4_0-selq4.pack`，`222,655,488 B`，SHA-256 `5998c272...` 逐位匹配），在 RTX 5060 Ti 16 GB 上完成 `Qwen4-35B-A3B-UD-IQ3_XXS`（`strata 0.1.78`）的 8 组同机 256-token decode A/B 对照（MTP 基线 `149.2 tok/s` → MTP 调优含 `draft_vocab.bin` + `--spec 4` + `STRATA_SPEC_COST=1` `164.1–167.4 tok/s` → DFlash2 `--spec 6 --draft-conf 0.35` **`226.8 tok/s`**，综合提速 **+52.0%**、JSON 最高 `260.0 tok/s`，常驻专家槽升至 `6,738/10,240`）。已将最优 `df2_c035` 配置部署到 `http://127.0.0.1:8080` 并通过短对话（`160.0 tok/s`）、256-token 代码（`218.7 tok/s`）及 `get_weather` 工具调用（`132.7 tok/s`）探针验收。证据：[decode 调优报告](tobeo-20261209/qwen4-decode-tuning/README.md)、`sweep-*/summary.json` 及 `%LOCALAPPDATA%/Strata/qwen4-35b-a3b-ud-iq3_xxs/probe-df2-*.json`。仅覆盖短提示 256-token 贪心生成与单次工具调用；长上下文（32K–128K）、思考模式及多路并发未测。
- [x] 2026-12-09：拉取并合并 `upstream/main` 至 `3c18849d1`（本地合并提交 `db3e3e8f6`，纳入 1,893 个上游提交，Strata 0.2.29 / 引擎 0.1.78），在 RTX 5060 Ti 16 GB（CUDA 13.2.51 / MSVC 14.42 / `sm_120`）上编译 `-DSTRATA_GEOMETRY=q4_lite` 目标 `strata.exe`（`strata 0.1.78`，构建目录 `build-native-baseline/build-q4lite-3c18849d1-cuda132-sm120`）。完成 `D:\Models\Qwen\Qwen4-35B-A3B-UD-IQ3_XXS-GGUF` 的 `trunk40.gguf`、`pack-trunk40`、`expert-profile-40x256.bin` 与内嵌 `blk.40` MTP（`mtp-rt-blk40`，`native Q4_K/Q4_K`）准备，并在 `http://127.0.0.1:8080` 以 128K（`--kv int8 --kv-resident 32768 --prefill 4096 --vram-reserve-mib 1536 --mtp ... --spec 3 --spec-min-p 0.5`）启动服务。实机通过 3 条校验探针：短回复精确返回 `QWEN4_OK`（`58.9 tok/s`）、256-token Python 线程安全 LRU 代码生成（`95.7 tok/s`，草稿接受 `154/192`、专家缓存命中率 `95.9%`）、`get_weather` 工具调用准确返回 `{"city":"Tokyo"}`（`90.7 tok/s`）；实际分配 `6,474/10,240` 专家槽（`8.32 GiB`）、MTP `542 MiB`、探针后 `nvidia-smi` 剩余显存 `827 MiB`（进程内捕获 CUDA graph 后余 `1,631 MiB`）。证据：`%LOCALAPPDATA%/Strata/qwen4-35b-a3b-ud-iq3_xxs/` 下的 `server.json`、`engine.log`、`probe1-smoke.json`、`probe2-code.json`、`probe3-tool.json`。仅覆盖短对话、256-token 代码与单次工具调用；视觉 `mmproj-BF16.gguf` 与长上下文（32K–128K）尚未验收。
- [x] 2026-12-03：将 `upstream/main` 的 `03bb4f48b` 合并到本机 `main`（合并提交 `47b8b541c`），纳入 308 个上游提交，源码版本为 Strata 0.2.24、引擎 0.1.72。Git 确认合并无冲突，本机 `main` 已包含上游全部提交，应用、服务、终端及引擎源码与上游一致。验证范围为 Git 历史和源码差异，未构建、运行模型或切换服务。
- [x] 2026-12-03：完成上游 **PR #7709（`STRATA_HC_FAST=1`）** 在 RTX 5060 Ti 16 GB（`sm_120`，36 SM，Windows 11，CUDA 13.2）上的独立构建与微基准验证。基于独立 worktree `0559a423a` 构建 `hc_fast_parity` 与 `fused_gr_bench`；`hc_fast_parity` 3072/3072 零差异通过，`fused_gr_bench 200 1 8` 三轮重复全部 `bitwise equal`（`T=1..8` 中位耗时 `33.3–102.0 us -> 26.6–57.7 us`，降幅 20.1%–48.8%），冷权重（16 sets）`T=1..8` 全程更快（`51.8–108.6 us -> 48.1–64.6 us`）。证据：[PR #7709 报告](tobeo-20261203/pr7709-hc-fast/README.md)、原始日志及[已发布评论](https://github.com/Niko1221/Strata/pull/7709#issuecomment-7369831981)。未跑完整端到端模型 decode A/B，仅覆盖 PR 要求的独立校验与微基准。
- [x] 2026-12-03：在独立 worktree `03bb4f48b` 上完成 CUDA 13.2 / `sm_120` 引擎 `strata 0.1.72` 构建，并完成上游 **Issue #7702（`STRATA_PF_FUSED=1` 在 `sm_120` 崩溃）** 的第二张 Windows `sm_120` 独立复现测试。使用 `UD-IQ4_XS-v31` 与 `GSQ-RCO-IQ3_S`，在 7 次冷启动（含 1 次预检）、35 条请求（含 11 条约 42.5K、22 条约 1.15K 及 2 条预检、`cache_n=0`，覆盖 `<6912` staged fused entry 与 `>=6400/5120` 48/48 全融合 int8 核，以及显式 `STRATA_PF_FUSED_TILE=128 + STRATA_PF_SYNC_DEBUG=1`）上全部通过（35/35 needle 命中、0 崩溃、0 unstaged 回退）。证据：[Issue #7702 报告](tobeo-20261203/issue7702-pf-fused/README.md)、逐次日志及[已发布评论](https://github.com/Niko1221/Strata/issues/7702#issuecomment-7369832671)。本机无 `UD-Q4_K_XL` K-quant、驱动为 `610.88`（非 `621.40`）、chunk 为 `8192`（非 32K），未排除这些未共享变量。
- [x] 2026-12-03：在 128 GB RAM + Windows 11 + RTX 5060 Ti 16 GB（CUDA 13.2，引擎 `0.1.72`）上完成上游 **Issue #7714（Windows `pin by need` 29 GiB 硬上限）** 的 8 实例镜像对照（`pbn1_unset` / `pbn1_auto` / `pbn1_44` / `cuda_default` 正反序，64 条 fresh prompt，`cache_n=0`）。确认 `STRATA_PIN_BY_NEED=1` 未设上限时同样撞 29 GiB 上限（`28.96 GiB`、`75.0%` 非驻留专家、prompt ring 由 512 降为 96 槽），10.6K 预填充中位 `8,546.0 ms`；在 128 GB RAM 上 `auto`（`48,016 MiB`，远低于 ~64 GiB WDDM 共享预算）加速 `-17.3%`（`7,068.6 ms`），`cuda_default` 整块注册最快 `-19.8%`（`6,850.2 ms`），`pbn1_44` 为 `-7.0%`（`7,946.4 ms`，同轮观察到借用 1,860 个槽及 2,963 MiB 未注册空洞，未隔离其影响）；同时记录了 `5200` 档跨 `5,120` CPU-share 阈值的混杂边界。证据：[Issue #7714 报告](tobeo-20261203/issue7714-win-pin/README.md)、`sweep-20261203-121721/` 原始数据及[已发布评论](https://github.com/Niko1221/Strata/issues/7714#issuecomment-7369833442)。未测 64/96 GB 内存或 AMD HIP。

- [x] 2026-11-23：核对用户完成的 CUDA 13.2 / MSVC 14.42 / sm120 配置，并提交当前源码 `ae800d153` 的后台 `strata` 构建及 0.1.66 版本检查。第二次启动已进入 `building`，实际 Python PID 33456；证据：[后台状态](../build-native-baseline/build-main-ae800d153-cuda132-sm120/attempt02/status.json)及同目录 `building.stdout.log`、`building.stderr.log`。第一次 CMD 包装流程提前失败，记录保留于构建目录根部。仅完成配置核对与后台启动，未等待编译或运行模型。
- [x] 2026-11-23：回读上述后台状态与日志，完成 CUDA 引擎编译和版本验收；144/144 步完成链接，状态 `build-and-version-check-passed`，版本输出 `strata 0.1.66`。证据：同一 `attempt02/status.json`、`building.stdout.log`、`version.stdout.log`。编译含警告，未运行测试或模型请求；不据此声明推理正确性或性能通过。
- [ ] 2026-11-23：配置现有 IQ3_S 并校验真实请求、实际专家槽位及显存余量。编译验收时 8080 为 Maya Inkling 2 Mini（Python PID 19940），GPU 已用 15710 MiB、余 343 MiB；未停止 Maya 或启动第二个模型。原引擎和日常 BAT 未替换，需先确定现有服务的处理方式。

- [x] 2026-11-23：提交 11 月 16 日启动与失败构建记录（`1a4c60607`），并合并最新上游 `6a6db7ff5`（0.2.20 / 引擎 0.1.66）。证据：本仓库 Git 合并历史及上述运行记录；无合并冲突，合并后的应用、终端与引擎源码与该上游相同。本次仅同步源码与核对归档 JSON/Python 语法，未构建、切换服务或验证新版模型性能；旧构建失败项继续保留未完成。

- [x] 2026-11-16：完成上游同步状态核对和新版引擎后台流程准备。`git fetch upstream main` 成功，上游 `baf16363b` 已在本机 `28dee791c` 中，相关引擎源码无差异；已建立干净 worktree、保留原引擎并启动后台构建流程。证据：[更新记录](tobeo-20261116/update-engine/README.md)。仅标记核对与后台提交完成，不代表构建或新服务验收通过。
- [ ] 2026-11-16：从 `28dee791c` 构建 CUDA 0.1.60.1，运行五项缓存测试后切换本机 IQ3_S 服务并更新 BAT。2026-11-23 回读 [status.json](tobeo-20261116/update-engine/status.json) 和 `build.log`：配置成功，两个缓存测试的 `std::aligned_alloc` 在 MSVC 下编译失败，状态为 `failed-old-service-preserved`；测试、服务切换及新版 BAT 发布未执行。此项保留未完成，详见[结果复核](tobeo-20261116/update-engine/README.md)。

- [x] 2026-11-16：按用户偏好调整日常 `run-iq3_s.bat`，补充 CUDA DLL 检查和 PATH，并将日常配置对齐已运行的 32K/1500 专家预算配置。证据：[本机启动记录](tobeo-20261116/local-start/README.md)。回读后台状态 ready 与短请求答案 323，GPU 空闲 3633 MiB；本次仅静态核对 BAT 和配置，未执行新 BAT、未停当前服务、未新增性能实验。

- [x] 2026-11-16：按用户要求关闭占用 8080 的 Maya 服务及关联启动进程，释放端口后提交本机 Qwen3.8 IQ3_S 后台启动与自动短请求校验。证据：[启动记录及日志入口](tobeo-20261116/local-start/README.md)。已确认启动器 PID 70212、服务 PID 116060，初始状态 loading；本轮未等待加载和推理完成，不能记为模型验收或 benchmark 完成。

- [x] 2026-11-16：完成四量化 benchmark 的[阶段性收尾与 Git 证据筛选](tobeo-20261114/four-quant-benchmark/README.md)。依据 11 月 15 日已结束的主矩阵和 needle 补测，冻结已测、失败及未测范围；保留报告、脚本、逐次结果和主要配置，辅助运行产物仅留本机。本次仅整理文档与忽略规则，未新增实验，未完成下方全面 benchmark 验收。
- [ ] 四量化全面 benchmark 尚未验收。2026-11-15 的[复核](tobeo-20261114/four-quant-benchmark/COMPREHENSIVE_REVIEW.md)与 needle 补测已覆盖 32K、128K、约 249K 检索；但主速度请求输出长度不一致，标准草案报告均 nonconforming。HumanEval 正式判分、独立工具调用、取消/超上下文恢复和多 slot 并发未测。IQ2_XS、IQ3_XXS 有持续的质量失败；IQ3_S 的长检索与思考模式仍失败。这些缺口须补测或明确收口，不能把本轮标为同参考报告覆盖的完整结果。
- [x] 2026-11-15：完成四量化[needle 缺口补测与复核](tobeo-20261114/four-quant-benchmark/COMPREHENSIVE_REVIEW.md#2026-11-15-needle-补测验收)。证据：[独立状态](tobeo-20261114/four-quant-benchmark/needle-followup-runs/status.json)为 `finished`，18/18 条计划请求返回；Q2_0 约 249K 深度三题 3/3，IQ2_XS、IQ3_XXS、IQ3_S 各 0/3；IQ3_XXS 32K/128K 六题 0/6。仅完成这些检索项，其他 benchmark 缺口保留未完成。
- [x] 2026-11-15：完成本机四量化[首轮综合矩阵运行与结果复核](tobeo-20261114/four-quant-benchmark/COMPREHENSIVE_REVIEW.md)。证据：[状态](tobeo-20261114/four-quant-benchmark/comprehensive-runs/status.json)为 `finished`，Q2_0、IQ2_XS、IQ3_XXS、IQ3_S 各有 24/24 条速度请求及独立正确性数据；IQ3_S 完成 1 小时、369 条混合请求 soak。只标记已运行并复核的范围，不把质量失败、非合规草案或未执行项目算作通过。
- [x] 2026-11-14：完成本机四量化 benchmark 所需的 [Q2_0、IQ2_XS、IQ3_XXS ModelScope 直连下载与完整性验收](tobeo-20261112/qwen38-four-quants/README.md)。证据：本机 `tobeo-20261112/qwen38-four-quants/status.json` 为 `phase=complete`，六个 GGUF 的大小与固定 SHA-256 匹配；三个相同的第二分片核验后在 D 盘本地复用。只覆盖文件下载和校验，转换 pack、模型加载、正确性和全面 benchmark 尚未完成。
- [x] 2026-11-08：完成本机 IQ3_S 综合 benchmark 第一批验收，见[结果复核](tobeo-20261108/comprehensive-benchmark/PHASE1_REVIEW.md)与本机 `runs/` 原始数据。第三次启动固定 1500 专家预算，预检后余 3715 MiB 显存；社区套件失败 0、跳过 32K，固定协议 21/21 必需请求结束但正确性 0/12。仅完成 32K context 下的首批流程与问题定位，尚不能称全面 benchmark；长上下文、代码、配置对照与 soak 未测。前两次预检失败保留于 `runs-failed-01/02/`。
- [x] 2026-11-08：完成固定协议 0/12 后的首轮短任务诊断，见[诊断复核](tobeo-20261108/comprehensive-benchmark/DIAGNOSTIC_REVIEW.md)及本机 `diagnostic-runs/responses.json`。16/16 请求结束；I1 在思考关、温度 0 的两组各 2/2，在思考开、温度 1 的两组各 0/2；T1 四组均 0/2。思考与温度同时改变，未单独归因；移除 MTP 路径仍未恢复失败项。
- [x] 2026-11-12 复核：完成 2026-11-08 运行的 [I1 思考/温度 2×2 补测](tobeo-20261108/comprehensive-benchmark/FACTOR_REVIEW.md)，8/8 请求正常返回、`cache_n=0`。思考关时温度 0/1 均 2/2 正确；思考开时温度 0 为 1/2、温度 1 为 0/2，三条失败请求无最终答案。仅覆盖一个短 JSON 题、每格两次，不能单独归因于模板、`reasoning_effort` 或引擎；工具调用异常尚未解决，全面 benchmark 未验收。

- [x] 2026-11-07：整理 `reports` 根目录的阅读入口、计划、当前状态与历史流水账。证据：[索引](README.md)、[执行记录](archive/EXECUTION_LOG.md)和本次文档差异。仅重组文档与链接，未新增 GPU 实验、上游发布或模型下载。
- [x] 2026-11-07：将旧版阶段方案完整移至[历史计划](archive/INFERENCE_RESEARCH_PLAN_LEGACY_20261107.md)，重写现行计划的目标、选题与验收结构。仅文档整理；未新增实验、确认新性能收益或恢复暂停下载。
- [x] 2026-11-07：将研究范围修订为资源受限硬件上的高性能 AI 推理，三个已烟测模型家族均可作为选题入口；按社区问题和证据选择具体工作。证据：[现行计划](INFERENCE_RESEARCH_PLAN.md)、[研究状态](RESEARCH_STATUS.md)。仅文档取舍修订，未新增模型或性能验证。
