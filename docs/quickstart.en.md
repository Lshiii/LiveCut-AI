# Edit your own video

Analyze a local MP4 and export your first cut. The full workbench uses Simplified Chinese. The clip steps show the original labels with English translations.

You can open the workbench before adding model keys. Analysis uses a hosted or local text model and can start from matching SRT or WebVTT subtitles or use automatic speech transcription. [Make your first Agent cut with the sample lesson](#first-agent-cut) · [Browser demo](https://lshiii.github.io/LiveCut-AI/?lang=en&case=short) · [Key-free Docker demo](#try-the-workbench-without-a-model)

## Start with Docker

Install Python 3.11 or newer and Docker with Compose. The quick-start ZIP requires Compose 2.17 or newer. Start your local Linux container engine. In Docker Desktop on Windows, use Linux containers.

- Use the **quick-start ZIP** for a first run. It bundles the built web app and Java service. First startup needs Internet access for runtime images, the worker source at the bundled revision, and dependencies. [Quick-start ZIP](https://lshiii.github.io/LiveCut-AI/livecut-workbench-fast.zip) · [Quick-start SHA-256](https://lshiii.github.io/LiveCut-AI/livecut-workbench-fast.sha256)
- Use the **source-build ZIP** to download a smaller archive and build the workbench from its pinned source revision at first startup. If you already have a checkout, you can run the same commands from its root. [Source-build ZIP](https://lshiii.github.io/LiveCut-AI/livecut-workbench.zip) · [Source-build SHA-256](https://lshiii.github.io/LiveCut-AI/livecut-workbench.sha256) · [Build and verification runs](https://github.com/Lshiii/LiveCut-AI/actions/workflows/browser-demo.yml)

To verify the quick-start ZIP before extracting it, compare the output of `Get-FileHash .\livecut-workbench-fast.zip -Algorithm SHA256` in PowerShell with its checksum file. On Linux, save both files in the same directory and run `sha256sum --check livecut-workbench-fast.sha256`. Use the matching filenames if you chose the source-build ZIP.

Extract the ZIP and open a terminal in the folder containing `scripts/` and `infra/`. Both current downloads use the same commands and model settings. The [archived preview release](https://github.com/Lshiii/LiveCut-AI/releases/tag/v0.1.0-preview.1) is available for reproducing that specific version.

### Try the workbench without a model

Both current ZIPs launch an isolated demo at `127.0.0.1:18180` using synthetic footage and prepared candidates. First launch needs internet access. Review and confirm a cut to render a real MP4 with FFmpeg. Download it before stopping the temporary demo. [Detailed demo steps](../README.en.md#run-with-docker)

| System | Start the demo | Stop the demo |
| --- | --- | --- |
| Windows PowerShell | `.\Start-Workbench.cmd --demo` | `.\Start-Workbench.cmd --stop-demo` |
| macOS or Linux | `python3 scripts/start-workbench.py --demo` | `python3 scripts/start-workbench.py --stop-demo` |

### Start the full workbench

| System | Configure and start a hosted model | Start with saved settings |
| --- | --- | --- |
| Windows PowerShell | `.\Start-Workbench.cmd --setup` | Double-click `Start-Workbench.cmd` or run `.\Start-Workbench.cmd` |
| macOS or Linux | `python3 scripts/start-workbench.py --setup` | `python3 scripts/start-workbench.py` |

The Windows entry selects an installed Python 3.11+ runtime. You can also use `py -3.11 scripts/start-workbench.py` with the options above. On macOS or Linux, check `python3 --version` first.

`--setup` checks that the local Linux container engine is running, then opens the hosted provider wizard in your terminal. Choose **DashScope qwen-plus**, **DeepSeek deepseek-flash**, or a custom **HTTPS OpenAI-compatible service**. API-key input is hidden. The wizard creates a missing `.env.workbench` with separate database and worker credentials, validates the provider settings with Docker Compose, and saves them before starting the workbench in hosted mode. Setup sends no model requests. To save the hosted settings and apply them later, run `--configure-text`, then `--use-hosted` when ready to start. Use `--check-text` separately to test the running worker's connection. [Start with a local GGUF instead](#use-a-local-gguf-model-with-docker)

Matching SRT or WebVTT subtitles let you choose **已有字幕** (existing subtitles). If your video has speech and no subtitles, use the current Workbench download and enable **本地 Whisper 转写** (local Whisper) after setting up your hosted text model. The Worker transcribes the audio locally and uses the hosted text model for analysis and rough-cut planning. For cloud transcription, set `DASHSCOPE_API_KEY` separately in `.env.workbench` and rerun the launcher. [Enable local Whisper](../README.en.md#hosted-text-local-whisper) · [Test your text model](#test-text-model)

The workbench opens at `http://127.0.0.1:18181/` once it is ready. If the browser cannot open, use the address printed in the terminal. You can start with saved settings or open the workbench before configuring a model. Rerun the launcher after changing settings so the worker loads them. Set `LIVECUT_WORKBENCH_PORT` in `.env.workbench` if that port is busy.

- If startup fails, run `.\Start-Workbench.cmd --diagnose` on Windows or `python3 scripts/start-workbench.py --diagnose` on macOS or Linux with a current Pages download. You can paste the resulting JSON into an issue. It reports versions and setup status, even if `.env.workbench` is missing. [Reporting problems](../CONTRIBUTING.md)
- `--check` reads the existing configuration and runs a read-only Docker and Compose preflight.
- `--no-browser` starts the stack and prints the address. `--env-file PATH` selects a custom configuration file.

For manual configuration, first run `.\Start-Workbench.cmd --init` on Windows or `python3 scripts/start-workbench.py --init` on macOS or Linux, then open `.env.workbench` in a local text editor. `--init` needs no Docker and only creates a missing file; existing settings are preserved.

With `.env.workbench` prepared, you can also start directly with the Compose command below. For fully manual configuration, copy `infra/.env.workbench.example` and set separate random credentials for both database accounts and the worker.

```sh
docker compose --env-file .env.workbench -f infra/compose.workbench.yml up --build --wait
```

The Docker workbench supports resumable uploads for local MP4 files up to **2 GiB** by default. After closing the page, select the same original file to resume. The Docker setup supports clip analysis, optional vision and local OCR, MP4 exports, and separate caption files. For Chinese subtitle burn-in, use the native setup below. [Open the workbench](http://127.0.0.1:18181/) · [Export your first clip](#export-your-first-clip)

To accept a local MP4 up to **8 GiB**, add both values to `.env.workbench` and rerun the launcher. The server reserves three times the size of each active upload as temporary capacity. Allow disk space for this staging budget and the media already saved in Docker.

```dotenv
LIVECUT_UPLOAD_MAX_VIDEO_BYTES=8589934592
LIVECUT_UPLOAD_MAX_RESERVED_BYTES=25769803776
```

Use `docker compose --env-file .env.workbench -f infra/compose.workbench.yml logs -f` to see startup or job logs. The following command stops the stack and keeps your videos, jobs, and exports in Docker volumes for the next start. To update the launcher, replace the ZIP contents in the same directory and keep your `.env.workbench` and, if present, `.env.workbench.local-model.json`. If you previously ran the workbench from a checkout, copy its `.env.workbench` to the extracted folder before launch to continue using your existing database and media.

```sh
docker compose --env-file .env.workbench -f infra/compose.workbench.yml --profile local-model down
```

<a id="test-text-model"></a>

### Test your text model

You can also configure `.env.workbench` manually. If you used the wizard, edit the values in its dedicated text-provider block so earlier settings do not get overridden. Without a separate text key, the default DashScope model `qwen-plus` can use `DASHSCOPE_API_KEY`. For a manual switch to DeepSeek, set the fields below, replacing the placeholder with your own API key. Save and rerun the launcher with `--use-hosted` to apply the hosted settings to the worker. [DeepSeek models and API base URL](https://api-docs.deepseek.com/quick_start/pricing/)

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

### Use a local GGUF model with Docker

Run the command below from an extracted current Pages ZIP or the latest source checkout. The launcher checks Docker, downloads the tested **Qwen3-4B-Instruct-2507 Q4_K_M** (about 2.5 GB), checks its size and SHA-256, and starts the workbench. Preparing the model and container images for the first time requires internet access. Chapter analysis and rough-cut planning use your CPU and need no text API key.

| System | Download the default model and start | Check the running local model |
| --- | --- | --- |
| Windows PowerShell | `.\Start-Workbench.cmd --setup-local-model` | `.\Start-Workbench.cmd --check-text` |
| macOS or Linux | `python3 scripts/start-workbench.py --setup-local-model` | `python3 scripts/start-workbench.py --check-text` |

The launcher reuses a verified model in `~/.cache/livecut-ai/gguf`. If the Qwen download is interrupted, rerun the same setup command to resume from the cache. When running the Python script directly, add `--gguf-cache PATH` to `--setup-local-model` to choose the cache directory. Once the local text service is ready, the launcher saves the model path in `.env.workbench.local-model.json` alongside `.env.workbench`. Double-click `Start-Workbench.cmd` or run the Python launcher without options next time to reuse the model. Startup sends no inference requests. Run `--check-text` separately to send at most one fixed test request.

To use an existing single-file, instruction-tuned GGUF that supports JSON output, run `--select-local-model` and enter its path. [Pinned model file](https://huggingface.co/bartowski/Qwen_Qwen3-4B-Instruct-2507-GGUF/resolve/ae44f08e1392f39c0e474af10c3ff8355c8b6688/Qwen_Qwen3-4B-Instruct-2507-Q4_K_M.gguf)

Run the same launcher with `--use-hosted` to switch to saved hosted settings for this and subsequent launches. Run `--setup` to configure and launch a hosted model. To try a different GGUF for one launch, run the Python script directly with `--local-model PATH` and optionally add `--check-text`. Wait for active jobs to finish before switching models or replacing the GGUF file.

Import the built-in lesson with its matching SRT and select the transcript-based rough cut. The Docker test used one chapter analysis request and two rough-cut requests to export an **11.500-second** MP4. The supplied SRT skipped automatic speech transcription. For your own video, use matching subtitles or enable local Whisper from the current Workbench launcher. [First Agent cut walkthrough](#first-agent-cut) · [Run both models locally](https://lshiii.github.io/LiveCut-AI/start.en.html#local-whisper-setup) · [Play the exported clip](https://lshiii.github.io/LiveCut-AI/sample/local-agent-cut.mp4) · [Docker run and reproduction steps](38-文本请求自动恢复.md#docker-local-model-run)

### Docker local OCR

1. Add `LIVECUT_WORKBENCH_OCR=1` to `.env.workbench` and rerun the startup command above. The first opt-in build installs the locked OCR packages in the local Docker image. Media, jobs and exports stay in the existing volumes.
2. Configure the text provider, then look for `Screen-text analysis (OCR + text): CONFIGURED` in the launcher output. Under **分析选项** (analysis options), select **本地 OCR · 识别画面文字** (local OCR). OCR runs on the worker, and you can supply matching subtitles instead of asking a service to transcribe the audio.
3. Once analysis finishes, choose whole-video rough cut and **Agent 按需看图** (on-demand vision). The agent can locate screen text using the published OCR for that video. Configure a vision provider for the final screenshot check. [Screen-text rough cut](37-按需求检索与剪辑方案.md#用画面文字定位粗剪候选)

RapidOCR ships the default recognition weights in its locked package. The image verifies these files during the build, and the local worker can use them offline. [RapidOCR model licenses](https://rapidai.github.io/RapidOCRDocs/main/en/model_licenses/)

### Use existing subtitles

Select or drop one MP4 and its matching subtitle file together. The analysis form switches to **已有字幕** (existing subtitles) after the video upload completes. Check the subtitle filename. Select **按要求粗剪**, type your brief and click **生成粗剪草稿**. Quick cut skips the chapter pass and defaults to two text requests including retries. You can also add subtitles in the analysis form after uploading an MP4. Use a UTF-8 SRT or WebVTT file up to 1 MiB with ordered, non-overlapping timestamps aligned to the video. The browser converts WebVTT to plain SRT before submission. The text provider receives selected excerpts for planning and, if requested, chapter generation. The speech transcription budget is zero, including for silent recordings. Missing subtitle intervals leave gaps in the evidence.

<a id="local-subtitles"></a>

### Generate subtitles locally with Whisper

With Python 3.11+ and the local Docker Linux engine from Workbench setup, use `--docker` to run Whisper and FFmpeg in a container. `--download-model` lets the script fetch a pinned multilingual Whisper model, `ggml-base.bin` (about 142 MiB), when needed. Preparing the image and model for the first time requires internet access. During transcription, the container has networking disabled and mounts the video and model read-only. No API key is needed.

Open a terminal in the extracted current Workbench ZIP or the latest source checkout. Replace the example path with your video. [Download the current Workbench](https://lshiii.github.io/LiveCut-AI/livecut-workbench-fast.zip)

In the Workbench, open a new analysis for your video and expand **没有字幕？在本机生成 SRT** (generate subtitles locally) to copy the command for your OS. You can download the selected source from the same guide if you need a local copy. After generating the SRT, select **前往字幕选择** (go to subtitle selection).

| System | Command |
| --- | --- |
| Windows PowerShell | `py -3.11 scripts/transcribe-local.py "C:\path\video.mp4" --docker --download-model` |
| macOS or Linux | `python3 scripts/transcribe-local.py "/path/video.mp4" --docker --download-model` |

The script verifies the download by size and SHA-256 and reuses a verified copy. The default cache is `~/.cache/livecut-ai/whisper`. Use `--model-cache DIRECTORY` to change it. If you already have a model, use `--model PATH` in place of `--download-model`. [Download the pinned model manually](https://huggingface.co/ggerganov/whisper.cpp/blob/0b364b566045a405be7225ee1e415a073e04da77/ggml-base.bin)

For the native path, omit `--docker`, pass `--model PATH`, and install the official whisper.cpp `whisper-cli`, FFmpeg, and ffprobe. Put them on `PATH` or pass their paths with `--whisper`, `--ffmpeg`, or `--ffprobe`. If your Windows device enforces application control, use a Whisper executable approved by your administrator. [Whisper setup and releases](https://github.com/ggml-org/whisper.cpp#quick-start) · [FFmpeg downloads](https://ffmpeg.org/download.html)

The command processes an MP4 with audio up to 150 minutes. Use `--language en` or `--language zh` to specify the source language. The SRT is written next to the MP4 by default. Use `--output` for a different file. For Docker, use an existing, writable local destination folder that supports hard links. Existing files are protected. The command exits after it writes the SRT. Review the text and timestamps, then import the video and SRT together or attach the SRT as **已有字幕**. You can run text analysis and rough cuts with a separate local GGUF model. [Use a local GGUF model](#use-a-local-gguf-model-with-docker)

For a long recording, add `--resume` to either command to transcribe in 15-minute chunks. The script keeps validated chunks in `<output>.livecut-chunks` beside the target SRT. If interrupted or a chunk fails, rerun the same command. The script extracts the first audio track again, reuses completed chunks, and continues with the unfinished work. If you change the video, model, or language, choose a new destination with `--output`.

The script writes the final SRT after all chunks are complete and the combined subtitles pass the Workbench’s format and size checks. A sentence crossing a chunk boundary may be split. Review those points before importing. The commands above transcribe the full audio in one pass by default.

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

Use the 25-second silent synthetic lesson from the browser demo to generate a new plan in the full workbench. Start with a hosted or local text model and use the paired subtitles for analysis. [Start the workbench](#start-with-docker) · [Test a hosted text model](#test-text-model) · [Use a local GGUF model](#use-a-local-gguf-model-with-docker) · [Download MP4](https://lshiii.github.io/LiveCut-AI/sample/lesson.mp4) · [Download matching SRT](https://lshiii.github.io/LiveCut-AI/sample/lesson.srt)

1. Click **导入样片与字幕** (import sample and subtitles) on the start screen or in the media library. If the lesson is already in the library, click **选用内置样片** (use built-in sample). If you have already analyzed it with the matching SRT, continue to the next step. For a new analysis, check the file under **已有字幕** (existing subtitles), click **只分析章节** → **生成完整章节** (generate chapters), and wait for **解析完成** (analysis complete). You can also select or drop the downloaded MP4 and SRT together. The speech transcription budget is zero.
2. After analyzing the sample with its matching subtitles, open **开始剪辑** (start editing) and click **用样片要求试跑** (try the sample brief) to open the whole-video rough-cut form with an editable brief. You can also choose **生成一条粗剪** (make one rough cut) and paste the brief below. Check the model request limit, then click **生成粗剪方案** (generate a rough-cut plan).
3. In **核对方案** (review plan), check that both source cues are included. **00:13.500–00:18.500** gives the prerequisite for reusing a stale value. **00:18.500–00:25.000** explains what to do when the schema changes. Save and confirm the selected plan, then render an MP4. [Export steps](#export-your-first-clip)

> Make one clip under 20 seconds explaining when a stale cache value is safe to reuse and what to do if its schema version changed. Keep the complete explanation.

The recorded browser replay opens the **11.500-second** selection from an earlier DeepSeek Flash run, covering **00:13.500–00:25.000**. It sends no new model requests. In a later test from the built-in sample entry, one topic analysis request and two rough-cut requests selected **00:09.000–00:25.000**. The exported **16.000-second** MP4 passed full decoding. That test also recovered the paired subtitles after reloading the page. [Replay the earlier selection](https://lshiii.github.io/LiveCut-AI/?lang=en&case=agent) · [Both browser runs](37-按需求检索与剪辑方案.md#first-cut-duration-run) · [Docker Qwen3-4B run](38-文本请求自动恢复.md#docker-local-model-run)

## Export your first clip

1. Drag a short MP4 into the workbench or click **上传本地视频** (upload a local video). Wait for **视频已保存** (video saved).
2. In **视频来源** (video source), select the uploaded file. Under **转写来源** (transcript source), choose **云端自动语音转写** (automatic cloud transcription) for a video with audio and a configured cloud ASR key, **本地 Whisper 转写** (local Whisper) if enabled, or **已有字幕** (existing subtitles) to attach a matching SRT or WebVTT. Under **分析选项** (analysis options), the default **画面证据** (visual evidence) setting uses the selected transcript source. Check **分析前检查** (analysis preflight), then click **只分析章节** → **生成完整章节** (generate chapters). While it runs, draft your rough-cut brief in **任务详情** (task details). The workbench saves it in this browser. When analysis is complete, click **带入整片粗剪** (use the brief for a whole-video rough cut) to review it before submitting.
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
| A text phase fails after transcription | In **任务详情** (task details), choose **复用转写重新分析** (reanalyze with the existing transcript). If a rough cut is still scheduled, **复用转写并接续粗剪** (reanalyze and continue the scheduled rough cut) carries the original brief and rough-cut budget into the new analysis. Both actions reuse the saved transcript with zero ASR requests. |
| Export is unavailable | Tick a candidate, save the plan and confirm the selected candidates. Leave the worker running to render the export. |

For native development, press Ctrl+C in each service terminal. Stop the development MySQL container with `docker compose --env-file .env.compose -f infra/compose.yml stop mysql`.

[Illustrated guide in Chinese](./workbench-guide.md) · [Other text provider settings](38-文本请求自动恢复.md) · [Link import setup](81-视频链接导入.md)
