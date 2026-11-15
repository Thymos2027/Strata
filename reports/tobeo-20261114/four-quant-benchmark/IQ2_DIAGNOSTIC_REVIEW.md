# IQ2_XS 短请求质量诊断

2026-11-14。首次[准备流程](preparation-runs/status.json)在 IQ2_XS 的两条短请求质量门槛停止，原始响应在 `preparation-runs/IQ2_XS.smoke.json`。pack 生成成功、服务加载成功，实际专家缓存 1558 槽、预检后显存余量 6624 MiB；两次输出均为乱码式正文并达到 96-token 上限。Q2_0 在同流程通过。

[有界诊断](iq2-diagnostic-runs/status.json)重新按下载清单对 IQ2_XS 两个分片计算 SHA-256，均匹配；三个条件各独立启动、各发同样的算术和 JSON 请求，原始响应在[逐次数据](iq2-diagnostic-runs/responses.json)。

| 条件 | 算术 `323` | I1 JSON | 观察 |
| --- | --- | --- | --- |
| 移除 `--mtp` 路径 | 失败 | 失败 | 两条均达到 96-token 上限，正文无关。 |
| 再设 `STRATA_ROUTE_TAIL_SKIP=0` | 失败 | 失败 | 两条各生成 1 token，最终正文为空。 |
| 再设 `STRATA_PREFILL_CPU_SHARE=0` | 失败 | 失败 | 两条均达到 96-token 上限，正文无关。 |

三个条件均正常加载并返回 HTTP 响应，没有进程崩溃或资源保护停机。移除 MTP 路径后仍可能有其他草稿方式；此实验只能排除“必须加载该 MTP 路径才会出现乱码”。关闭 route-tail skip 和 CPU share 未恢复回答。尚不能确定是量化文件、转换 pack、0.1.58 引擎、专家读取/路由或其他配置导致；不能把 IQ2_XS 速度作为有效回答的性能数据。下一步需要更小的执行路径对照或同模型的已知正确引擎/pack 对照，再作根因判断。
