# IQ3_S 综合 benchmark：第一批验收

日期：2026-11-08。本机 RTX 5060 Ti 16GB、i7-12700、128GB RAM；ISTA-DASLab Qwen3.8-Flash-Next IQ3_S，32K context，单槽，`--expert-cache 1500`。该预算实际启动 1934 个专家槽，预检请求后余 3715 MiB 显存。预检返回正确的 `323`、usage 和引擎计时。两次失败预检分别保存于 `runs-failed-01/02/`，原因见[计划](experiment-plan.md)。

## 已运行

| 套件 | 结果 | 代表性数据 |
| --- | --- | --- |
| [社区快速套件](runs/community-results/2026-11-08-community-rtx-5060-ti-qwen3-8-flash-next-iq3-s/README.md) | 请求失败 0；32K 提示跳过 | 新鲜 4K：1112.3 tok/s，TTFT 3.65 s；新鲜 16K：1387.9 tok/s，TTFT 11.61 s。均为 3 次中位数。短问答 decode 36.2 tok/s，9 次中位数。 |
| [固定协议草案](runs/standard-results/README.md) | 必需请求 21/21 完成，失败 0；正确性 0/12 | 4K：prompt 1107.0、decode 44.4 tok/s，TTFT 3.73 s；16K：prompt 1179.7、decode 49.5 tok/s，TTFT 13.92 s。各 3 次中位数。 |

两套件的输出上限、思考与采样不同，速度不作同条件对比。社区套件的四客户端请求实际由单槽排队，总输出中位数 31.4 tok/s；固定协议三轮为 39.7、50.7、44.2 tok/s，输出长度各不相同。这不是四槽并行吞吐。社区套件的代理会话复用约 69.8% 提示 token，但它不检查回答正确性；32K 提示因 context 恰为 32768 而跳过。

## 正确性问题

固定协议的原始[逐请求响应](runs/standard-results/outputs.jsonl)显示请求正文正确传入，但模型回答与请求明显无关。例如 I1 要求 `{"ok":true,"count":3}`，实际答 `Sure.`；T1 要求调用 `lookup_record`，实际称自己无法访问用户数据库；T4 问项目构建状态，实际答与 CME/ICE 合同相关的内容。I1–I4、R1–R4、T1–T4 全部未过，工具调用 0/4。若干性能请求只有思考、没有最终答案；16K 的三次 `first_answer_s` 全缺失。`Status: complete` 只表示 HTTP 请求都结束，不能当作质量通过。社区快速套件不保存答复正文，因此其速度也不能证明回答有用。

当前证据不能确定错误来自模型量化、转换 pack、MTP、模板、推理设置或引擎。下一步先用固定短任务，在思考开/关及 MTP 开/关条件下保存完整响应和计时，核对模型与 pack 身份；再决定是否开展长上下文及 soak。此处不发布质量或版本改进结论。

## 来源与限制

- 第一批实测引擎为 `build-native-baseline/build-main-c4d90462-cuda132-sm120/strata.exe`，其构建记录指向源码 `c4d90462228d18e474451528e79b340c58a00058`。两个自动报告里的 `79364cec` 是运行时仓库 HEAD，不能据此称引擎由该提交构建。
- 固定协议结果已记录两份 GGUF SHA-256，原报告中的模型仓库 revision、pack 全量哈希、后台负载仍缺。草案协议也尚未完成项目文档要求的正式 pilot。
- 原始日志与配置保存在 `runs/`；预检后自启服务已关闭。未测 32K/64K/128K/260K、HumanEval、长时间 soak，不能与 2026-10-09 的四量化 RTX 3060 报告做显卡或版本归因。
