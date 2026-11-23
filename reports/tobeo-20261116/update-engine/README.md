# 同步并启动当前 CUDA 引擎

## 2026-11-23 结果复核

回读 `status.json`：流程于 2026-11-16 11:40 停在 `failed-old-service-preserved`。配置成功，构建返回 1；`build.log` 显示 `conversation_buffer_pool_test.cpp` 和 `conversation_segment_pool_test.cpp` 的 `std::aligned_alloc` 在 MSVC 下编译失败。五项测试未运行，未切换服务或发布新版启动配置。状态表示当时保留旧服务，不表示旧服务现在仍在运行。以下保留原始流程说明和历史脚本；新版目录结构已变化，不应直接重跑。

2026-11-16：用户授权同步最新改动和优化并启动。

## 已核对

- `git fetch upstream main` 成功；上游为 `baf16363b4403ef0ed4f538f5d5ed11c43fb9535`，已包含在本机 `28dee791c` 中。当前 HEAD 与 upstream/main 的 `src/`、`include/`、`cmake/`、`CMakeLists.txt` 无差异；无需再次合并。
- 原运行引擎为 `c4d90462` 的 CUDA 0.1.58，网页/API 来自当前仓库。
- 新建独立、干净的 worktree `build-native-baseline/src-main-28dee791c`，构建目录为 `build-native-baseline/build-main-28dee791c-cuda132-sm120`。保留原引擎与本机未提交记录。
- 新源码 CMake 版本为 0.1.60.1；使用随源码提供的 `third_party/strata-ggml`，MSVC、CUDA 13.2、sm120。不启用未验证的实验开关，不据此宣称提速。

## 后台流程

启动进程 PID 40560，Python 实际执行进程 PID 22632。状态以 `status.json` 为准。

1. 核对旧服务身份、源代码、CUDA DLL，备份启动文件。
2. 编译 `strata` 和五项会话缓存相关测试，运行这些测试并检查引擎版本。
3. 构建期间保留旧服务。构建通过后关闭原服务树，在 8080 启动新服务。
4. 保持现有 IQ3_S、32K 上下文、1500 专家预算、MTP、仅本机访问。检查实际缓存槽位和显存余量，发送 `17 × 19` 短请求，保存答案、usage、timings（含 cache_n）。
5. 答案为 `323` 且检查通过后，更新根目录 `strata-iq3_s.json` 和 `run-iq3_s.bat` 的引擎路径，并更新原 `local-start/status.json` 中的服务 PID，以保留此前的关闭命令。
6. 构建失败保留原服务；切换后失败则停止本次新服务、恢复旧启动文件并尝试恢复原 0.1.58 服务，记录恢复结果。

后台运行不等于完成；本轮交接后不持续轮询。后续读取结果再验收。此流程仅覆盖 CUDA、五项主机测试和一次短请求，不做其他后端、性能、长上下文或全面质量验收。

## 查看状态

在仓库 PowerShell 中：

```powershell
Get-Content .\reports\tobeo-20261116\update-engine\status.json
Get-Content .\reports\tobeo-20261116\update-engine\build.log -Tail 20
```

`ready` 表示整个预定流程通过；`failed-old-service-preserved` 表示构建/预检失败且未切换；`failed-old-service-restored` 表示新版本失败后旧服务恢复；`failed-rollback-failed` 表示恢复也失败，需查看错误。

日志：`runner.stdout.log`、`runner.stderr.log`、`configure.log`、`build.log`、`tests.log`、`version.log`、`server.stdout.log`、`server.stderr.log`、`engine.log`。短请求结果为 `smoke.json`，原服务身份为 `old-service.json`，备份文件以 `.before` 结尾。恢复记录使用 `rollback.*.log`。

之后日常启动继续使用根目录 BAT，Ctrl+C 关闭。历史 `local-start/start.py` 固定旧引擎，仅保留为历史记录，不用于新版启动。
