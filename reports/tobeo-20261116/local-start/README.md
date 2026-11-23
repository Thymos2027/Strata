# 本机日常服务启动

2026-11-16：按用户要求停止 Maya 启动进程 PID 31388 及其子进程，确认原 8080 监听释放；随后后台启动 Strata。未修改 Maya 文件。

使用本机已通过短请求的 CUDA 0.1.58 引擎和 ISTA-DASLab Qwen3.8 IQ3_S pack；上下文 32768，专家预算 1500，MTP 开启。预算不等于实际槽位。为日常使用恢复默认 prompt 复用；本次不做性能对照。

服务地址：<http://127.0.0.1:8080>，OpenAI base URL：`http://127.0.0.1:8080/v1`。

后台启动器 PID 70212；初始服务 PID 116060。启动器检查 CUDA DLL，等待模型加载，执行 `17 × 19 = 323` 短请求，保存响应与显存数据。失败时停止本次服务，写入 failed；通过后保持服务运行并写入 ready。

- `status.json`：loading / checking / ready / failed 及服务 PID。
- `config.json`：实际配置。
- `engine.log`：引擎加载、实际缓存槽位与请求日志。
- `server.stdout.log`、`server.stderr.log`：服务输出。
- `launcher.stdout.log`、`launcher.stderr.log`：后台启动器输出。
- `smoke.json`：完成后的真实请求、响应、计时与显存。

查看进度（在仓库 PowerShell）：

```powershell
Get-Content .\reports\tobeo-20261116\local-start\status.json
Get-Content .\reports\tobeo-20261116\local-start\engine.log -Tail 20
```

服务关闭后，可重新启动同一流程（运行中勿重复启动；固定日志会被重写）：

```powershell
Start-Process -FilePath "$PWD\.venv\Scripts\python.exe" -ArgumentList @('-u', "$PWD\reports\tobeo-20261116\local-start\start.py") -WorkingDirectory $PWD -WindowStyle Hidden
```

初次交接时只确认后台流程已启动。随后按用户偏好调整 BAT 时回读：`status.json` 已为 `ready`，短请求返回 `323`，请求后 GPU 已用/空闲 12420/3633 MiB。仅完成短请求验收，未做长上下文、质量或性能验收。

用户选择 BAT 作为日常入口：仓库根目录 `run-iq3_s.bat` 已补充 CUDA DLL 检查及 PATH，`strata-iq3_s.json` 改用上述已通过短请求的引擎、32K 上下文和 1500 专家预算。原配置保留为 `strata-iq3_s.before-bat.json`。双击 BAT 或在仓库执行 `.\run-iq3_s.bat`；在该窗口按 Ctrl+C 关闭。此次只编辑和静态检查入口，没有执行 BAT 或停止当前后台服务。后台服务占用 8080 时，须先用之前提供的关闭命令停止后再开 BAT。
