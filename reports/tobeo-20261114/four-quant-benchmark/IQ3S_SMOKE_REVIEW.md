# IQ3_S 预检格式失败复核

2026-11-15。独立[预检流程](iq3s-preparation-runs/status.json)按严格 JSON 规则停止。模型正常加载，实际专家缓存 1934 槽、请求后剩余 3907 MiB 显存。算术题返回 `323`，`finish_reason=stop`。I1 返回完整 `{"ok":true,"count":3}`，但外面附有 `json` Markdown 代码围栏；`finish_reason=stop`、23 个输出 token、`cache_n=0`。原始请求、响应、usage 和 timings 在本机 `iq3s-preparation-runs/IQ3_S.smoke.json`。

离线验证：对整段正文直接 `json.loads` 得到 `JSONDecodeError`；只去掉首尾围栏后得到目标对象。结论分开记录：**内容正确，严格格式失败**。这是用户指令未完全遵循，不是前两种量化的乱码式输出，也不是引擎加载或显存门槛失败。不能把围栏去掉后的内容计作标准协议 I1 严格通过。

本次脚本的预检门槛把“严格格式正确”作为继续条件，因此停止符合预定规则。若后续 benchmark 需要评估语义正确性，须另外定义并记录宽松评分，保留原始严格结果；不能事后改变这条预检的判定。
