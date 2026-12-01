# LiveCut AI

[**Try in your browser**](https://lshiii.github.io/LiveCut-AI/?lang=en&case=short) · [Edit your own video](https://lshiii.github.io/LiveCut-AI/local.html?lang=en) · [Docker demo](#run-with-docker) · [Analyze your own video](docs/quickstart.en.md) · [简体中文](README.md) · [Report a problem](https://github.com/Lshiii/LiveCut-AI/issues/new/choose)

**Find the part of a long video you want to keep, check the quoted evidence, and export the cut.**

LiveCut AI is a local workbench for lectures, interviews, and livestream recordings. Upload an MP4 or import a supported public link. Describe the clip you want, or start from a timestamped answer to a question about the video. Review the proposed intervals against the original footage before you confirm an export.

![Work through a missed prerequisite, seek to its evidence at 15 seconds, and export the approved clip](docs/images/readme/43-evidence-review-demo.gif)

The recording comes from the [Docker demo](#run-with-docker) with a synthetic caching lesson and scripted ASR and model responses. It uses the Simplified Chinese workbench to seek through the video, confirm a cut, and export an MP4.

## What you can do

| Task | How it works |
| --- | --- |
| Pull a specific explanation out of an hour-long recording | Describe what to keep or exclude. Review the candidate's source sentences and elapsed time. An optional second model can flag missing context. |
| Find when something was said or shown | Search the original transcript or ask the video assistant. With a configured vision provider, the assistant can request selected frames and cite them at their actual timestamps. |
| Finish the cut with a human in control | Keep or remove passages by sentence, audition joins, and adjust the cut points. Export MP4 and captions or hand off an editable OpenTimelineIO timeline. |
| Diagnose a long-running job | Inspect processing status, model request limits, and recovery state. Saved drafts and export revisions stay tied to their source. |

## Try the demo

### Try in your browser

In the browser demo, click the **00:13.500** citation, then click **Keep this sentence** to extend the cut from 9 to 14 seconds. Click **Render MP4** below the cut timeline to download the edited clip in a browser that supports H.264 encoding. Use **Share link** to copy the current edit, including the kept sentences, candidate, and language. The demo uses a synthetic lesson with fixed candidates. [Open the browser demo](https://lshiii.github.io/LiveCut-AI/?lang=en&case=short) · [Open the 14-second edit](https://lshiii.github.io/LiveCut-AI/?lang=en&case=short&keep=stale-while-refresh%2Cbackground%2Csame-schema)

For further editing, click **Download timeline ZIP**. Extract `livecut-demo.otio` and the source `lesson.mp4` into the same folder, then open the timeline in an editor that supports OpenTimelineIO. If the editor asks you to relink the source, select `lesson.mp4` in that folder.

### Edit your own video in the browser

Choose a browser-playable MP4. In **By time** mode, mark an in point and an out point with the source playhead or type the timecodes. Click **Add range** for each part you want to keep. The editor joins ranges in source order and merges adjacent or overlapping ranges. Your media stays in the browser. [Open the local editor](https://lshiii.github.io/LiveCut-AI/local.html?lang=en)

Add a UTF-8 SRT file up to 1 MiB to search and keep cues in **By subtitles** mode. Each mode keeps its own selection while the page is open. When you replace the source video, choose the subtitles for the new video.

To resume later, click **Download draft** and keep the JSON alongside the source MP4. When you return, choose the source and open the draft, then click **Apply draft**. The JSON includes both selections, any imported subtitle text, the playhead, and audio options. The browser checks the full SHA-256 of the chosen video, so you can restore from a renamed copy of the same file.

Click **Render MP4** to export up to three minutes of selected footage in a browser that supports H.264 encoding. Keeping the original audio requires AAC encoding support. Uncheck **Keep audio** to export a silent video. **Download cut SRT** trims subtitles to the kept ranges and retimes them for playback alongside the MP4.

For further editing, download the OTIO file, keep it beside the original MP4, and open it in an editor that supports OpenTimelineIO. The full workbench provides automatic transcription, natural-language clip search, and subtitle burn-in. [Set up the full workbench](docs/quickstart.en.md)

### Run with Docker

Start **Docker with Compose** and a Linux container engine.

#### Download the prebuilt package for Linux x64

Sign in to GitHub, open [Docker demo downloads](https://github.com/Lshiii/LiveCut-AI/actions/workflows/demo-download.yml), and download `livecut-docker-demo-linux-amd64` from the **Summary** page of a successful run. Artifacts expire after 14 days.

The package works with a Linux/amd64 container engine, including Docker Desktop in Linux container mode on Windows x64 and Docker on x64 Linux. Extract the bundle and run these commands from the folder containing `compose.json`.

```sh
docker image load -i livecut-demo-image.tar.gz
docker compose -f compose.json up --no-build
```

Docker pulls the pinned MySQL image on first start if it is missing locally.

#### Build from source

To try the current checkout, install Git and build from source. The first build downloads dependencies.

```sh
git clone https://github.com/Lshiii/LiveCut-AI.git
cd LiveCut-AI
docker compose -f infra/compose.demo.yml up --build
```

#### Open and stop the demo

When **Open the demo** appears in the terminal, follow the printed link to the sample. You can also open [127.0.0.1:18180](http://127.0.0.1:18180/) and pick the sample named **演示素材-缓存课程.mp4**. Set `LIVECUT_DEMO_HOST_PORT` before starting if the default port is in use.

The container build and runtime handle Java, Node.js, Python, and FFmpeg. The demo uses temporary MySQL storage, synthetic footage, and fixed model responses, and publishes the workbench on `127.0.0.1`. Download any exports you want to keep before pressing Ctrl+C. To remove the demo containers and network, run `docker compose -f compose.json down` from the extracted bundle or `docker compose -f infra/compose.demo.yml down` from the source checkout.

<details>
<summary>Use an existing development environment</summary>

Use PowerShell, JDK 21, Node.js 24.12+, Python 3.11, uv, FFmpeg/ffprobe, and Docker with Linux containers or a local MySQL 8 installation.

```powershell
git clone https://github.com/Lshiii/LiveCut-AI.git
cd LiveCut-AI
$bundle = ./scripts/package-workbench.ps1
uv sync --locked --python 3.11
$jar = Join-Path $bundle.PackageDirectory 'livecut-workbench.jar'
uv run --frozen --no-sync python scripts/demo-workbench.py --jar $jar
```

Add `--check` to verify the package and runtime dependencies without starting services. Add `--smoke` to confirm a sample plan, render it, and verify the resulting MP4 with FFmpeg. If MySQL 8 is available locally, pass `--mysql-bin` with the path to `mysqld` to start a temporary database instance.

</details>

1. In **核对方案** (review plan), open **双模型有分歧** (model disagreement). Click the highlighted **00:15.000** sentence to inspect the missing prerequisite.
2. Tick **改了前缀为什么会失效** (why changing the prefix invalidates the cache). Click **保存方案** (save), **确认所选目标** (confirm), then **生成独立 MP4** (export).
3. Once the export finishes, find **下载 MP4** (download MP4) under **成片与字幕** (clips and captions).

The demo opens on your local machine and uses no model API keys.

### Use your own video

The English quickstart walks through local setup, MP4 upload, analysis, and your first export. It lists the exact Simplified Chinese labels used in the workbench. [Open the English quickstart](docs/quickstart.en.md)

Analysis uses a speech-to-text provider and a configured text model. Vision and OCR are optional. Public single-video link import supports YouTube, Bilibili, and Douyin. Availability depends on the platform and network. [Import details and verification](docs/81-视频链接导入.md)

## Implementation and verification

- **Reviewable evidence.** A clip retains source intervals and transcript citations. The [offline clip evaluation](docs/85-剪辑候选离线对照评测.md) checks required sentences, excluded passages, and review gaps under the same source and planning setup.
- **Real media workflow.** On a 59-minute lecture, a human trimmed two of the seven candidate sentences. The two resulting retained intervals totaled 77.273 seconds in the plan. The rendered MP4 measured 77.281 seconds. [Original verification notes](docs/83-逐句粗剪与可编辑时间线.md) · [Editing walkthrough](README.md#paper-edit)
- **Recoverable stages.** Spring Boot stores job state, leases, revisions, and model budgets in MySQL. Python workers retrieve evidence and render with FFmpeg. Kafka notifications are optional, and the database is the authoritative stage state. [Task dispatch](docs/80-Kafka阶段通知与可靠调度.md) · [Capacity-aware claims](docs/86-容量感知阶段领取.md)

[Contributing and local checks](CONTRIBUTING.md) · [Architecture and usage in Chinese](README.md#技术实现)
