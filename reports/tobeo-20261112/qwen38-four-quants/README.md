# Qwen3.8 三种原版量化：ModelScope 直连下载

2026-11-12 启动。目标为 ISTA-DASLab 原版 Q2_0、IQ2_XS、IQ3_XXS，与本机已有 IQ3_S 组成四种量化 benchmark。ModelScope API 返回的六个文件大小和 SHA-256 已逐项对照仓库 `setup.py` 固定清单及 2026-10-09 社区报告，全部一致。每个下载 URL 固定到 API 所列文件 revision，完成后按固定 SHA-256 校验。

三个第一分片共 123,889,554,880 bytes，保存于 `D:\Models\Qwen\Qwen3.8-Flash-Next-GSQ-RCO-<量化>`。第二分片三份内容相同，先核验本机 IQ3_S 现有文件（28,800,138,432 bytes），再在同一 D 盘创建对应文件的硬链接；如硬链接不可用，则复制并核验。不会为第二分片消耗网络流量。

下载进程清除所有代理环境变量，HTTP 客户端 `trust_env=False`，请求只接受 ModelScope 域名的 HTTPS 重定向；不会经过本机 7890 代理。三个第一分片各一条连接，并行下载；每段 16 MiB，严格检查 HTTP 206、Content-Range 和实收长度。`.part` 文件支持断点续传，短暂网络错误自动重试，完整文件只有 SHA-256 通过后才改为正式文件名。

进度：本目录 `status.json`；标准输出和错误日志：`download.stdout.log`、`download.stderr.log`；进程号：`download.pid`。`phase=complete` 且六个文件都显示 verified 才是下载验收。启动与短时检查不等于完成；后续 benchmark 仍需另行准备 pack 和运行质量预检。

2026-11-12 晚间网络中断后，三条大文件连接连续出现 `IncompleteRead` / `RemoteDisconnected`，进程仍在自动重试。应用户要求，保留三份 `.part` 和 `status-before-retry-01.json`，重启直连下载进程建立新连接。重启后各文件先增加了 1 MiB；`status.json` 的文件进度要等一个 16 MiB 区段完成或出错才更新，短时可暂时显示空的 `files`，此时以 `.part` 文件实际长度判断是否续传。没有将重启视为下载完成。

2026-11-13：IQ2_XS 第一分片已达到 39,225,954,592 bytes 并通过 SHA-256；随后下载进程因 Windows 对 `status.json.tmp` 替换 `status.json` 返回 `WinError 5` 而退出，详见 `status-failed-02.json` 和 `download-failed-02.stderr.log`。Q2_0 与 IQ3_XXS 的 `.part` 均保留。下载器现对状态文件替换短暂重试，仍受阻时写 `status-live.json`，不让进度报告错误终止权重传输；用模拟两次 `PermissionError` 的验证确认第三次写入成功。重启后两份未完成分片均从断点增长，IQ2_XS 正在复核既有正式文件。新进程号和状态见 `download.pid`、`status.json`。

## 完成验收

2026-11-14 02:49（北京时间），`status.json` 为 `phase=complete`，下载进程已退出。Q2_0、IQ2_XS、IQ3_XXS 三个第一分片均达到固定大小并通过 SHA-256；三个第二分片共用同一已核验 SHA-256，本地复用完成。六个正式文件均在目标目录，未留下对应的 `.part`。IQ3_XXS 状态保留了下载期间的 DNS 重试历史；最终校验通过。

本项只验收 GGUF 文件下载与完整性。转换 pack、引擎加载、回答质量及四量化 benchmark 尚未运行或验收。
