# Edit your own video

Analyze a local MP4 and export your first cut. The full workbench uses Simplified Chinese. The clip steps show the original labels with English translations.

Configure a text model. Add a DashScope key for automatic speech transcription or to use the default DashScope text model. If your video already has matching SRT or WebVTT subtitles, you can start from those with a separate text provider. For a quick trial with a synthetic lesson, use either demo. [Browser demo](https://lshiii.github.io/LiveCut-AI/?lang=en&case=short) · [Key-free Docker demo](../README.en.md#run-with-docker)

## Start with Docker

Install Git and Docker with Compose and a Linux container engine. The first build downloads images and dependencies.

```sh
git clone https://github.com/Lshiii/LiveCut-AI.git
cd LiveCut-AI
cp infra/.env.workbench.example .env.workbench
```

Edit `.env.workbench` and use separate generated secrets for the application database password, the database administrator password, and the worker key. Set `DASHSCOPE_API_KEY` for automatic transcription and the default text model. With existing subtitles and a separate text provider, you can leave the DashScope key empty. [Environment variables](../infra/.env.workbench.example)

```sh
docker compose --env-file .env.workbench -f infra/compose.workbench.yml up --build --wait
```

Open the workbench and follow the first-export steps below. If port 18181 is busy, set `LIVECUT_WORKBENCH_PORT` in `.env.workbench`. The Docker setup supports clip analysis, optional vision, MP4 exports, and separate caption files. For local OCR and Chinese subtitle burn-in, use the native setup below. [Open the workbench](http://127.0.0.1:18181/) · [Export your first clip](#export-your-first-clip)

Use `docker compose --env-file .env.workbench -f infra/compose.workbench.yml logs -f` to see startup or job logs. This command stops the stack and leaves your videos, jobs, and exports in Docker volumes.

```sh
docker compose --env-file .env.workbench -f infra/compose.workbench.yml down
```

### Use existing subtitles

Select the local MP4 and choose **已有字幕** (existing subtitles) in the analysis form. This works for MP4s with audio and silent recordings. Add a UTF-8 SRT or WebVTT file up to 1 MiB with ordered, non-overlapping timestamps aligned to the source video. The browser converts WebVTT to plain SRT before submission. The text provider receives subtitle passages to build chapters and find clips. The speech transcription budget is zero. Missing subtitle intervals leave gaps in the evidence. Automatic transcription requires an audio track.

## Native development setup on Windows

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

### Start Java, the worker and the web page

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

In the native Windows setup, you can install local OCR by restarting the worker with `.\scripts\worker.ps1`. Choose **本地 OCR · 识别画面文字** (local OCR) when creating an analysis.

## Troubleshoot

| If you see | Check |
| --- | --- |
| **服务未连接** (service disconnected) | Check the Docker stack logs. For native development, check the database health and the Java terminal. The native frontend uses port `5173` and the API uses `8080`. |
| **暂无执行器** (no worker) or **缺少配置** (missing configuration) | Check the worker logs and the DashScope key. In Docker, update `.env.workbench` and run the startup command again. In native development, set the key in the worker terminal and restart it. **检测到配置** (configuration found) checks local settings. The actual analysis connects to the provider. |
| A text phase fails after transcription | Open **任务详情** (task details) for the failure. If **复用转写重新分析** (reanalyze with the existing transcript) is available, use it to retry text analysis with a new budget and reuse the saved transcript. |
| Export is unavailable | Tick a candidate, save the plan and confirm the selected candidates. Leave the worker running to render the export. |

For native development, press Ctrl+C in each service terminal. Stop the development MySQL container with `docker compose --env-file .env.compose -f infra/compose.yml stop mysql`.

[Illustrated guide in Chinese](../README.md#图文使用指南) · [Other text provider settings](38-文本请求自动恢复.md) · [Link import setup](81-视频链接导入.md)
