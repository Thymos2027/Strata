# IQ3_XXS 短请求质量失败

2026-11-14 的独立[续跑](remaining-preparation-runs/status.json)中，`tools/iq_pack.py` 成功生成 IQ3_XXS 原生 pack，index 报 1079 tensors、302 个 native projection、1.43 GiB arena。服务正常加载，实际专家缓存 1980 槽、预检后显存余量 4809 MiB。两条关闭思考的短请求均返回与问题无关且夹杂乱码的正文：算术题输出 41 token、I1 JSON 输出 59 token，`finish_reason=stop`；完整请求、响应与计时见本机 `remaining-preparation-runs/IQ3_XXS.smoke.json`。

这与[IQ2_XS 的质量失败](IQ2_DIAGNOSTIC_REVIEW.md)表现相近；Q2_0 在同一准备流程通过。三个新 pack 的 `conversions.json` 都指向各自两个分片，IQ3_XXS 与 IQ2_XS 的 pack 工具输出均显示 302 个 native projection，模板 SHA-256 与 Q2_0 相同。上述静态检查与启动成功均不足以证明专家权重读写正确。当前不能把失败归因于模型量化、pack、原生 projection 路径、专家 profile 或引擎；未做单因素对照。

该流程按质量门槛停止，未覆盖后续 IQ3_S，也未启动任何长矩阵。IQ3_S 改由独立后台流程预检，保留本次失败记录。
