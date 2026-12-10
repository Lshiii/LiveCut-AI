# 参与 LiveCut AI

可以用中文或英文反馈。发现问题时，请附提交号、操作环境、最短复现步骤和预期结果。[报告问题或提建议](https://github.com/Lshiii/LiveCut-AI/issues/new/choose)

公开反馈请省略 API 密钥、Cookie、带签名的链接、未公开的视频和完整配置文件。视频问题可用分辨率、编码、时长和出错时间点复现，也可使用一段可分享的合成素材。

用内置样例复现剪辑问题时，可以附上「分享这个试剪」生成的链接，指出哪个时间点、片段或句子出了问题，并写明你希望保留或去掉什么。

### 启动失败时

[试用页](https://lshiii.github.io/LiveCut-AI/start.html) 提供持续更新的工作台 ZIP。使用支持 `--diagnose` 的版本时，在解压目录按系统运行命令，把诊断结果贴到问题报告。即使还未生成 `.env.workbench` 也能运行。报告以固定字段显示本地 Docker、Compose 和配置的检查结果，能识别打包提交时会列出提交号。诊断运行在本机，报告里没有密钥或服务日志。

| 系统 | 命令 |
| --- | --- |
| Windows PowerShell | `.\Start-Workbench.cmd --diagnose` |
| macOS 或 Linux | `python3 scripts/start-workbench.py --diagnose` |

- `SETTINGS_MISSING`：Docker 检查已通过。可直接启动工作台，首次配置文本模型时可用 `--setup`。
- `COMPOSE_TOO_OLD`：当前启动器需要 Compose 2.17 或更新版本。
- `DOCKER_ENGINE_UNAVAILABLE` 或 `DOCKER_NOT_LINUX`：启动本机 Docker 的 Linux 容器引擎后再试。
- `SETTINGS_INVALID`：检查 `.env.workbench` 或 `--env-file` 指定的文件。
- `READY`：本地配置检查已通过。仍有问题时，请附上失败的操作和报错。

如果用的是 GitHub Releases 上的 `v0.1.0-preview.1`，且已有 `.env.workbench`，可在 Windows 运行 `py -3.11 scripts/start-workbench.py --check`，或在 macOS/Linux 运行 `python3 scripts/start-workbench.py --check`。这个旧版检查只核对配置和 Docker 环境。请在反馈里注明版本，并摘取脱敏后的报错。配置文件还未生成时，可直接提供系统、启动方式和报错。

## 先复现再改

第一次使用可以跑[免模型密钥演示](README.md#免模型密钥演示)。它使用合成视频和固定模型响应，实际运行工作台、MySQL 和 Python Worker，并用 FFmpeg 导出 MP4。添加 `--smoke` 可自动验证成片并退出。需要处理自己的视频时，按[本地启动](README.md#本地启动)配置数据库与服务。

| 要改的地方 | 源码入口 |
| --- | --- |
| 视频预览、证据回看、时间线与导出界面 | [Vue 工作台](frontend/src/) |
| 任务状态、版本、预算和 Worker 接口 | [Java API](backend-java/src/main/java/io/livecut/) |
| 转写、剪辑候选、媒体处理和导入 | [Python Worker](worker-python/src/livecut/) |
| 跨组件字段和可分享的测试样例 | [契约](contracts/) · [样例](fixtures/) |

## 本地验证

选择与你的改动对应的检查。下面的前端测试、Java 单元测试和 Python 测试都可在不配置模型密钥的情况下运行。

### 前端

使用 Node.js 24.12+。从仓库根目录运行。

```sh
npm --prefix frontend ci
npm --prefix frontend test
npm --prefix frontend run build
```

Windows PowerShell 如果拦截 `npm.ps1`，可以用 `npm.cmd` 执行同样的命令。

### Python Worker

使用 Python 3.11、uv 和带 `libx264`、`libass` 的 FFmpeg / ffprobe。第一次跑完整媒体测试时，先下载测试所用的固定字体。下载需要网络。

```sh
uv sync --locked --dev --extra source-import --python 3.11
uv run --frozen --no-sync python scripts/install-caption-font.py
uv run --frozen --no-sync ruff check worker-python scripts/install-caption-font.py
uv run --frozen --no-sync pytest -q -ra
```

### Java API

使用 JDK 21。在 `backend-java/` 目录运行下列单元测试，无需数据库。可以把 `-Dtest` 后的类换成本次涉及的单元测试。

```sh
./mvnw --batch-mode --no-transfer-progress "-Dtest=ClipOutputPolicyTests,StageWakeupPublisherTests" test
```

Windows PowerShell 使用 `./mvnw.cmd`。涉及 MySQL 持久化或任务执行时，使用独立测试库，按 [Java CI 配置](.github/workflows/java.yml) 设置数据库和测试字体，再运行 `./mvnw --batch-mode --no-transfer-progress verify`。

## 提交改动

请围绕一个可说明的行为提交 PR，描述复现方式、改动前后的结果及实际跑过的检查。涉及 Worker/API 交互时，请同时检查旧任务和旧响应的兼容性，并同步相关契约。编辑器改动可附使用合成样例的截图。
