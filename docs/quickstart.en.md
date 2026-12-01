# Edit your own video on Windows

Analyze a local MP4 with spoken audio and export your first cut. The full workbench uses Simplified Chinese. The clip steps show the original labels with English translations.

You need a DashScope API key for file transcription and the default text model. The worker sends extracted audio and text inputs to the configured services. For a quick trial with a synthetic lesson, use either demo. [Browser demo](https://lshiii.github.io/LiveCut-AI/?lang=en&case=short) · [Key-free Docker demo](../README.en.md#run-with-docker)

## Prepare a local workbench

Install Git, PowerShell 7, Docker Desktop with Linux containers, JDK 21, Node.js 24.12 or later, uv, and FFmpeg with ffprobe and the `libx264` encoder. Put the command-line tools on PATH. uv prepares Python 3.11 for the worker.

Open PowerShell in the folder where you want to clone the project.

```powershell
git clone https://github.com/Lshiii/LiveCut-AI.git
cd LiveCut-AI
uv sync --locked --no-dev --python 3.11
npm.cmd --prefix frontend ci
if (!(Test-Path .env.compose)) { Copy-Item infra/.env.example .env.compose }
if (!(Test-Path .env.java)) { Copy-Item .env.java.example .env.java }
```

Edit `.env.compose` locally. Set a database user password and a separate database administrator password.

```dotenv
LIVECUT_DB_PORT=13306
LIVECUT_DB_PASSWORD=replace-with-your-app-password
LIVECUT_DB_ROOT_PASSWORD=replace-with-your-root-password
```

In `.env.java`, copy the same app password into `LIVECUT_DB_PASSWORD` and set `LIVECUT_WORKER_API_KEY` to a separate random value. The other lines below show the defaults for this setup. Keep the values in literal `NAME=value` form, without shell quotes. Enter `DASHSCOPE_API_KEY` in the worker terminal in the next step.

```dotenv
LIVECUT_DB_URL=jdbc:mysql://127.0.0.1:13306/livecut?useSSL=false&allowPublicKeyRetrieval=true&serverTimezone=UTC
LIVECUT_DB_USER=livecut
LIVECUT_DB_PASSWORD=replace-with-your-app-password
LIVECUT_STORAGE_ROOT=../storage
LIVECUT_WORKER_API_KEY=replace-with-your-worker-key
LIVECUT_API_PORT=8080
LIVECUT_DISPATCH_MODE=poll
```

Start Docker Desktop and run the MySQL service. Wait for it to show `healthy`.

```powershell
docker compose --env-file .env.compose -f infra/compose.yml up -d mysql
docker compose --env-file .env.compose -f infra/compose.yml ps mysql
```

## Start Java, the worker and the web page

Run each block in a separate PowerShell terminal opened at the repository root. Start the Java API first and wait for its health status to show `UP`. The API applies database migrations on the first start. [API health](http://127.0.0.1:8080/actuator/health)

```powershell
.\scripts\java.ps1 -Task Run
```

In terminal 2, enter your DashScope API key at the prompt and start the worker.

```powershell
$env:DASHSCOPE_API_KEY = [Net.NetworkCredential]::new('', (Read-Host 'DashScope API key' -AsSecureString)).Password
.\scripts\worker.ps1 -MinimalDependencies
```

In terminal 3, start the frontend. Keep all three terminals running while you edit videos. [Open the workbench](http://127.0.0.1:5173/)

```powershell
npm.cmd --prefix frontend run dev
```

## Export your first clip

1. Drag a short MP4 into the workbench or click **上传本地视频** (upload a local video). Wait for **视频已保存** (video saved).
2. In **视频来源** (video source), select the uploaded file. Under **分析选项** (analysis options), use **仅使用语音转写** (transcript only). Check **分析前检查** (analysis preflight), then click **创建分析任务** (create analysis). Wait for **解析完成** (analysis complete).
3. Open **按需剪辑** (clip by request) and **剪辑要求** (clip instructions). Describe what to keep, for example, “Clip the explanation of how caching works, including the conditions and exceptions.” Check **模型请求上限** (model request limit), then click **查找片段** (find clips).
4. In **核对方案** (review plan), open **依据原句** (source sentences) and check the suggested intervals against the video. Select an **已找到证据** (evidence found) candidate. Click **保存方案** (save plan), **确认所选目标** (confirm selected clips), then **生成独立 MP4** (render MP4).
5. In **成片与字幕** (exports and captions), wait for the export to finish. Use **预览成片** (preview export) to check the result, then **下载 MP4** (download MP4).

The initial analysis defaults to one ASR submission and a limit of 24 text requests. Finding clips reuses the transcript and has its own text request limit. Retries and format repairs count toward the limits, and providers can charge for usage.

To analyze on-screen text later, restart the worker with `.\scripts\worker.ps1` to install the OCR dependencies. Choose **本地 OCR · 识别画面文字** (local OCR) when creating an analysis.

## Troubleshoot

| If you see | Check |
| --- | --- |
| **服务未连接** (service disconnected) | Check the database health, Java terminal and API health. The frontend expects the API on port `8080` and serves the workbench on `5173`. |
| **暂无执行器** (no worker) or **缺少配置** (missing configuration) | Check terminal 2. Set the DashScope key in that terminal and restart the worker after configuration changes. **检测到配置** (configuration found) describes local settings. The actual analysis connects to the provider. |
| A text phase fails after transcription | Open **任务详情** (task details) for the failure. If **复用转写重新分析** (reanalyze with the existing transcript) is available, use it to retry text analysis with a new budget and reuse the saved transcript. |
| Export is unavailable | Tick a candidate, save the plan and confirm the selected candidates. Leave the worker running to render the export. |

Press Ctrl+C in each service terminal to stop the workbench and worker. Stop the MySQL container with `docker compose --env-file .env.compose -f infra/compose.yml stop mysql`.

[Illustrated guide in Chinese](../README.md#图文使用指南) · [Other text provider settings](38-文本请求自动恢复.md) · [Link import setup](81-视频链接导入.md)
