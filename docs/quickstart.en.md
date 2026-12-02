# Edit your own video

Analyze a local MP4 and export your first cut. The full workbench uses Simplified Chinese. The clip steps show the original labels with English translations.

You can open the workbench before adding model keys. Analysis uses a text model and can start from matching SRT or WebVTT subtitles or use automatic speech transcription. [Make your first Agent cut with the sample lesson](#first-agent-cut) · [Browser demo](https://lshiii.github.io/LiveCut-AI/?lang=en&case=short) · [Key-free Docker demo](../README.en.md#run-with-docker)

## Start with Docker

Install Python 3.11 or newer and Docker with Compose. Start your local Linux container engine. In Docker Desktop on Windows, use Linux containers.

Download and extract the workbench ZIP to a folder you own. On Windows, double-click **`Start-Workbench.cmd`** in the extracted folder. It opens the browser after the startup checks pass and the services are ready. Docker builds the workbench locally from the source revision verified in CI. The first build downloads source, images, and dependencies. If you already have a checkout, you can use the terminal commands below from its root. [Download workbench ZIP](https://lshiii.github.io/LiveCut-AI/livecut-workbench.zip) · [SHA-256 checksum](https://lshiii.github.io/LiveCut-AI/livecut-workbench.sha256) · [Build and verification runs](https://github.com/Lshiii/LiveCut-AI/actions/workflows/browser-demo.yml)

To verify the ZIP before extracting it, compare the output of `Get-FileHash .\livecut-workbench.zip -Algorithm SHA256` in PowerShell with the checksum file. On Linux, save both files in the same directory and run `sha256sum --check livecut-workbench.sha256`.

To use a terminal instead, open one in the extracted folder containing `scripts/` and `infra/`. Check your Python version. If it reports 3.11 or newer, run the startup command for your operating system.

| System | Check the version | Start the workbench |
| --- | --- | --- |
| Windows PowerShell | `python --version` | `python scripts/start-workbench.py` |
| macOS or Linux | `python3 --version` | `python3 scripts/start-workbench.py` |

If `python` is missing or points to an older version on Windows, run `py -3.11 scripts/start-workbench.py` if both Python 3.11 and the `py` launcher are installed.

The launcher creates `.env.workbench` if it is absent, with independent credentials for the application database account, the database administrator, and the worker. It starts the stack and opens the workbench at `http://127.0.0.1:18181/` once ready. If Windows cannot open your browser, the launch window keeps the address visible to open manually. Set `LIVECUT_WORKBENCH_PORT` in `.env.workbench` if that port is busy.

Open `.env.workbench` in your launch directory with a local text editor. Set `DASHSCOPE_API_KEY` for the default text model or automatic transcription. With matching SRT or WebVTT subtitles, you can configure a separate text provider and leave the DashScope key empty. Save the file, then double-click `Start-Workbench.cmd` again or rerun the startup command from the same directory to apply your settings to the worker. [Environment variables](../infra/.env.workbench.example) · [Test your text model](#test-text-model)

- `--init` prepares the configuration file without Docker.
- `--check` reads the existing configuration and runs a read-only Docker and Compose preflight.
- `--no-browser` starts the stack and prints the address. `--env-file PATH` selects a custom configuration file.

To start with Compose directly, copy `infra/.env.workbench.example` to `.env.workbench` in your launch directory. Set a separate random password for each database account and a separate random worker key, then run this command.

```sh
docker compose --env-file .env.workbench -f infra/compose.workbench.yml up --build --wait
```

The Docker workbench supports resumable uploads for local MP4 files up to **2 GiB** by default. After closing the page, select the same original file to resume. The Docker setup supports clip analysis, optional vision and local OCR, MP4 exports, and separate caption files. For Chinese subtitle burn-in, use the native setup below. [Open the workbench](http://127.0.0.1:18181/) · [Export your first clip](#export-your-first-clip)

To accept a local MP4 up to **8 GiB**, add both values to `.env.workbench` and rerun the launcher. The server reserves three times the size of each active upload as temporary capacity. Allow disk space for this staging budget and the media already saved in Docker.

```dotenv
LIVECUT_UPLOAD_MAX_VIDEO_BYTES=8589934592
LIVECUT_UPLOAD_MAX_RESERVED_BYTES=25769803776
```

Use `docker compose --env-file .env.workbench -f infra/compose.workbench.yml logs -f` to see startup or job logs. The following command stops the stack and keeps your videos, jobs, and exports in Docker volumes for the next start. To update the launcher, replace the ZIP contents in the same directory and keep your `.env.workbench`. If you previously ran the workbench from a checkout, copy its `.env.workbench` to the extracted folder before launch to continue using your existing database and media.

```sh
docker compose --env-file .env.workbench -f infra/compose.workbench.yml down
```

<a id="test-text-model"></a>

### Test your text model

The default DashScope setup uses `LIVECUT_TEXT_MODEL=qwen-plus` and `DASHSCOPE_API_KEY`. To use DeepSeek, update the model in `.env.workbench` and set these fields with your own DeepSeek API key in place of the placeholder. Save the file and rerun the workbench startup command to apply the settings to the running worker. [DeepSeek models and API base URL](https://api-docs.deepseek.com/quick_start/pricing/)

```dotenv
LIVECUT_TEXT_API_STYLE=openai
LIVECUT_TEXT_BASE_URL=https://api.deepseek.com
LIVECUT_TEXT_MODEL=deepseek-flash
LIVECUT_TEXT_API_KEY=YOUR_DEEPSEEK_API_KEY
```

The launcher's `Text analysis: CONFIGURED` status and `--check` cover local configuration and startup requirements. Once the Docker workbench is running, use the command for your operating system from its launch directory to test whether the primary text model returns the expected JSON. Rerun the launcher first if you edited `.env.workbench`. The check uses settings loaded by the running worker.

| System | Test the configured model |
| --- | --- |
| Windows PowerShell | `.\Start-Workbench.cmd --check-text` |
| macOS or Linux | `python3 scripts/start-workbench.py --check-text` |

The check sends at most one fixed request to the primary text model. Your provider may charge for it. The check passes no video or subtitles, creates no analysis job, and calls no fallback model. Terminal output contains the check result and omits the API key and raw model reply.

For a native Windows installation, first install the dependencies following the setup below, then run this command from the repository root. It reads `.env.java` and the current terminal environment as the regular worker does. If you use `DASHSCOPE_API_KEY`, enter it in the same terminal using the command in the setup below.

```powershell
.\scripts\worker.ps1 -CheckText
```

If the terminal already has all the worker's text model settings, you can also run the direct check from the repository root. With `local-openai`, start the loopback model server first. [Native local model setup](#use-a-local-text-model-with-existing-subtitles)

```sh
uv run --frozen --no-sync python -m livecut check-text
```

### Docker local OCR

1. Add `LIVECUT_WORKBENCH_OCR=1` to `.env.workbench` and rerun the startup command above. The first opt-in build installs the locked OCR packages in the local Docker image. Media, jobs and exports stay in the existing volumes.
2. Configure the text provider, then look for `Screen-text analysis (OCR + text): CONFIGURED` in the launcher output. Under **分析选项** (analysis options), select **本地 OCR · 识别画面文字** (local OCR). OCR runs on the worker, and you can supply matching subtitles instead of asking a service to transcribe the audio.
3. Once analysis finishes, choose whole-video rough cut and **Agent 按需看图** (on-demand vision). The agent can locate screen text using the published OCR for that video. Configure a vision provider for the final screenshot check. [Screen-text rough cut](37-按需求检索与剪辑方案.md#用画面文字定位粗剪候选)

RapidOCR ships the default recognition weights in its locked package. The image verifies these files during the build, and the local worker can use them offline. [RapidOCR model licenses](https://rapidai.github.io/RapidOCRDocs/main/en/model_licenses/)

### Use existing subtitles

Select or drop one MP4 and its matching subtitle file together. The analysis form switches to **已有字幕** (existing subtitles) after the video upload completes. Check the subtitle filename and click **创建分析任务** (create analysis). You can also add subtitles in the analysis form after uploading an MP4. Use a UTF-8 SRT or WebVTT file up to 1 MiB with ordered, non-overlapping timestamps aligned to the video. The browser converts WebVTT to plain SRT before submission. The text provider receives subtitle passages to build chapters and find clips. The speech transcription budget is zero, including for silent recordings. Missing subtitle intervals leave gaps in the evidence.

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

In terminal 2, enter your DashScope API key if you use the default cloud service or automatic transcription. Then start the worker. For a local text model with supplied subtitles, skip the key prompt and use the local settings below.

```powershell
$env:DASHSCOPE_API_KEY = [Net.NetworkCredential]::new('', (Read-Host 'DashScope API key' -AsSecureString)).Password
.\scripts\worker.ps1 -MinimalDependencies
```

In terminal 3, start the frontend. Keep all three terminals running while you edit videos. [Open the workbench](http://127.0.0.1:5173/)

```powershell
npm.cmd --prefix frontend run dev
```

### Use a local text model with existing subtitles

Start a native OpenAI-compatible model server that supports JSON output, bound to `127.0.0.1`. For example, with llama.cpp and a compatible GGUF, launch `llama-server --model path/to/model.gguf --alias livecut-qwen3-4b --host 127.0.0.1 --port 11434 --ctx-size 16384`. [llama.cpp server setup](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md)

Set these values in `.env.java`, restart Java and the native worker, then upload an MP4 and choose **已有字幕** (existing subtitles). Enter the same model alias in the server and the settings. Use the transcript-based rough-cut mode. This route requires no cloud model key and keeps text inference on the worker's loopback interface. The standard request limits and validation still apply.

```dotenv
LIVECUT_TEXT_API_STYLE=local-openai
LIVECUT_TEXT_BASE_URL=http://127.0.0.1:11434/v1
LIVECUT_TEXT_MODEL=livecut-qwen3-4b
```

<a id="first-agent-cut"></a>

## Make your first Agent cut with the sample

Use the 25-second silent synthetic lesson from the browser demo to generate a new plan in the full workbench. Configure a text model and use the paired subtitles for analysis. [Start the workbench](#start-with-docker) · [Configure and test the text model](#test-text-model) · [Download MP4](https://lshiii.github.io/LiveCut-AI/sample/lesson.mp4) · [Download matching SRT](https://lshiii.github.io/LiveCut-AI/sample/lesson.srt)

1. Click **导入样片与字幕** (import sample and subtitles) on the start screen or in the media library. If the lesson is already in the library, click **选用内置样片** (use built-in sample). If you have already analyzed it with the matching SRT, continue to the next step. For a new analysis, check the file under **已有字幕** (existing subtitles), click **创建分析任务** (create analysis), and wait for **解析完成** (analysis complete). You can also select or drop the downloaded MP4 and SRT together. The speech transcription budget is zero.
2. After analyzing the sample with its matching subtitles, open **开始剪辑** (start editing) and click **用样片要求试跑** (try the sample brief) to open the whole-video rough-cut form with an editable brief. You can also choose **生成一条粗剪** (make one rough cut) and paste the brief below. Check the model request limit, then click **生成粗剪方案** (generate a rough-cut plan).
3. In **核对方案** (review plan), check that both source cues are included. **00:13.500–00:18.500** gives the prerequisite for reusing a stale value. **00:18.500–00:25.000** explains what to do when the schema changes. Save and confirm the selected plan, then render an MP4. [Export steps](#export-your-first-clip)

> Make one clip under 20 seconds explaining when a stale cache value is safe to reuse and what to do if its schema version changed. Keep the complete explanation.

In a browser test of the built-in sample, both cues appeared in the plan after one topic analysis request and two rough-cut requests to DeepSeek Flash. The downloaded **16.000-second** MP4 passed full decoding. The test also recovered the paired subtitles after reloading the page. The selection and runtime depend on the model and environment. [Browser runs](37-按需求检索与剪辑方案.md#first-cut-duration-run) · [Local Qwen3-4B run](38-文本请求自动恢复.md)

## Export your first clip

1. Drag a short MP4 into the workbench or click **上传本地视频** (upload a local video). Wait for **视频已保存** (video saved).
2. In **视频来源** (video source), select the uploaded file. Under **转写来源** (transcript source), choose **自动语音转写** (automatic transcription) for a video with audio, or **已有字幕** (existing subtitles) and attach the matching SRT or WebVTT. Under **分析选项** (analysis options), the default **画面证据** (visual evidence) setting uses the selected transcript source. Check **分析前检查** (analysis preflight), then click **创建分析任务** (create analysis). While it runs, draft your rough-cut brief in **任务详情** (task details). The workbench saves it in this browser. When analysis is complete, click **带入整片粗剪** (use the brief for a whole-video rough cut) to review it before submitting.
3. In **开始剪辑** (start editing), choose **生成一条粗剪** (make one rough cut). Describe what to keep, for example, “Clip the explanation of how caching works, including the conditions and exceptions.” Check **模型请求上限** (model request limit), then click **生成粗剪方案** (generate a rough-cut plan). To find separate clips, start with **按需求找片段** (find clips from a brief).
4. In **核对方案** (review plan), open **依据原句** (source sentences) and check the suggested intervals against the video. Select an **已找到证据** (evidence found) candidate. Click **保存方案** (save plan), **确认所选目标** (confirm selected clips), then **生成独立 MP4** (render MP4).
5. In **成片与字幕** (exports and captions), wait for the export to finish. Use **预览成片** (preview export) to check the result, then **下载 MP4** (download MP4).

In **素材工作区** (source workspace) or **任务详情** (task details), dragging the source timeline moves the cursor and time display immediately. Release it to seek the video, or type a precise timestamp such as `1:29:35.800` under the player and press Enter.

The initial analysis defaults to a limit of 24 text requests. Automatic transcription allows one ASR submission by default, and existing subtitles use zero. Finding clips reuses the transcript and has its own text request limit. Retries and format repairs count toward the limits, and providers can charge for usage.

If transcription needs configuration, the preflight offers **使用已有字幕** (use existing subtitles). After choosing a matching file, check that the text model is configured for the analysis.

In the native Windows setup, you can install local OCR by restarting the worker with `.\scripts\worker.ps1`. Choose **本地 OCR · 识别画面文字** (local OCR) when creating an analysis.

## Troubleshoot

| If you see | Check |
| --- | --- |
| **服务未连接** (service disconnected) | Check the Docker stack logs. For native development, check the database health and the Java terminal. The native frontend uses port `5173` and the API uses `8080`. |
| **暂无执行器** (no worker) | Check the worker logs and confirm that the worker is running. |
| **缺少配置** (missing configuration) | Check which provider the analysis needs. With matching subtitles, choose **已有字幕** and configure a text model. Automatic transcription also needs the DashScope key. In Docker, edit `.env.workbench` and rerun the launcher. In native development, set the key in the worker terminal and restart it. |
| A text phase fails after transcription | Open **任务详情** (task details) for the failure. If **复用转写重新分析** (reanalyze with the existing transcript) is available, use it to retry text analysis with a new budget and reuse the saved transcript. |
| Export is unavailable | Tick a candidate, save the plan and confirm the selected candidates. Leave the worker running to render the export. |

For native development, press Ctrl+C in each service terminal. Stop the development MySQL container with `docker compose --env-file .env.compose -f infra/compose.yml stop mysql`.

[Illustrated guide in Chinese](../README.md#图文使用指南) · [Other text provider settings](38-文本请求自动恢复.md) · [Link import setup](81-视频链接导入.md)
