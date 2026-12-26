# LiveCut AI handbook

[Project](../README.en.md) · [Play the five-clip example](first-cut.md#english) · [CLI](rough-cut-cli.md#english) · [Set up the workbench](quickstart.en.md) · [简体中文](handbook.md)

The examples below cover different versions and workflows. For the current five-clip edit see the [test record](first-cut.md#english). In the 25-second silent tutorial, choose 00:13.500 and keep the missing condition before exporting.

[![Review a missing condition, restore the source sentence and export a 14-second cut from a synthetic lesson](images/readme/browser-demo-en.gif)](https://lshiii.github.io/LiveCut-AI/?lang=en&case=short)

## What you can do

**[Watch the 54-second cut. Why is the success message green?](https://lshiii.github.io/LiveCut-AI/replay.html?lang=en&cut=7205610-7233950%2C7245950-7271730)** The Agent had 90 seconds to explain Sass inheritance and skip Bootstrap. The first clip defines the shared style. [Start at 00:28.340](https://lshiii.github.io/LiveCut-AI/replay.html?lang=en&cut=7205610-7233950%2C7245950-7271730&at=28340) to see how the success message inherits it and adds a green background. Choose **Read transcript** to play or share any line. [See the brief and timecodes](85-剪辑候选离线对照评测.md#sass-coverage)

**Compare two ways to cut the same lecture.** The player opens with the [Workbench run](37-按需求检索与剪辑方案.md#whole-course-bridge-run-en). The Agent reused the official subtitles and existing chapter analysis to pick two clips from a **2-hour, 3-minute lecture** in **two text-model calls**. The brief had no timestamps. The resulting timeline spans **113.860 seconds** and the exported MP4 lasts **113.917 seconds**. **Try two topics** uses keyword matching to find **95.900 seconds** introducing nested lists and Sass inheritance.

**Try leaving something out.** In the [lecture demo](https://lshiii.github.io/LiveCut-AI/replay.html?lang=en), click **Try two topics** and choose **Selectors & success · with exclusions**. The browser skips sentences containing `Bootstrap`, `orange` or `red instead`. The cut keeps the selector comparison and the implementation of the green success message. [Play the two clips (117.230 seconds)](https://lshiii.github.io/LiveCut-AI/replay.html?lang=en&cut=4773860-4831890%2C7212530-7271730)

<details>
<summary>More edits you can reproduce</summary>

**[Watch the 55-second answer. Why is Hello still red when the blue rule comes last?](https://lshiii.github.io/LiveCut-AI/replay.html?lang=en&cut=4518980-4524510%2C4533930-4548320%2C4553270-4561670%2C4570580-4597380)** Two phrases, `ID is Foo` and `flip these around`, narrowed the CS50 lecture from 2,350 cues to 57. Codex received only the English brief and those cues. It chose four clips totaling **55.120 seconds**. The page replays that selection. You can also [ask your own AI for a cut](#edit-with-your-own-ai-chat).

**Compare two cuts.** [Watch the recorded selection (113.860 s)](https://lshiii.github.io/LiveCut-AI/replay.html?lang=en) · [Try a shorter manual edit (41.560 s)](https://lshiii.github.io/LiveCut-AI/replay.html?lang=en&cut=4807910-4823690%2C7245950-7271730). Adjust the in and out points, then select **Apply cut points** → **Share this cut**. Anyone with the link can play your applied cut. Export an MP4 with audio or an OTIO timeline in your browser. The player reads only the required parts of the official video. No installation or API key is required. [Edit with the local source](https://lshiii.github.io/LiveCut-AI/local.html?lang=en&timeline=cs50) · [Verification and reproduction](37-按需求检索与剪辑方案.md#whole-course-bridge-run-en)

**[Recover an 11.5-second cut from two typos](https://lshiii.github.io/LiveCut-AI/local.html?lang=en&sample=lesson&proof=1)**. Choose **verison · 2 matches → Apply selected changes → Apply to timeline**. The silent sample has two deliberate misspellings of “version”. No model download is needed.

**Find words that never appear in the transcript.** Search for `Version gate`, jump to the source frame at **00:17.500**, and keep just that scene to render a **5-second** MP4. The demo uses precomputed OCR from the sample. Search and rendering both run in the browser. [Search on-screen text](https://lshiii.github.io/LiveCut-AI/?lang=en&mode=screen)

The browser demo uses a 25-second synthetic lesson. You can review a prepared candidate or replay the **11.500-second** range saved from a DeepSeek Flash run. The replay loads the two selected source sentences. Seeking, editing, and MP4 export run in your browser without new model requests. [Replay the Agent run](https://lshiii.github.io/LiveCut-AI/?lang=en&case=agent)

[Try a topic cut on the 25-second lesson](https://lshiii.github.io/LiveCut-AI/local.html?lang=en&sample=lesson&chat=1)

</details>

<details>
<summary>Local transcription, restart recovery and vision tests</summary>

A **73.470-second CS50 video without subtitles** went through the Workbench without cloud API keys. The Worker ran Whisper locally and produced 22 timestamped cues with zero cloud ASR requests. Qwen3-4B on CPU used two chapter-analysis requests and two rough-cut requests. It kept the input name-to-value explanation and the full-name example, while skipping the placeholder and Submit button explanations. The confirmed **26.750-second MP4** passed full video and audio decode. [Local model setup](https://lshiii.github.io/LiveCut-AI/start.en.html#local-whisper-setup) · [Verification and artifact report](https://github.com/Lshiii/LiveCut-AI/actions/runs/48748326409) · [Source lecture](https://cs50.harvard.edu/web/weeks/0/)

**Local transcription resumes after a Worker restart.** The test used a **16-minute, 13-second** video made from CS50 speech and silence. The test killed the Worker after the first chunk's checkpoint. On restart the Worker reused the 22 saved cues and transcribed only the second chunk. The final transcript had 42 timestamped cues, with zero cloud ASR or text model requests. [Real Whisper restart test](https://github.com/Lshiii/LiveCut-AI/actions/runs/48763470285)

In a **2-hour, 3-minute** CS50 lecture, transcript retrieval found no eligible cut in the requested window. LiveCut proposed a short interval from the source timestamps. The agent used two text requests and **one vision request** with two screenshots to verify that the webpage turned blue. Human review and confirmation produced a **6.250-second** MP4. [Inspect the two source frames](https://lshiii.github.io/LiveCut-AI/start.en.html#focused-vision) · [Verify the media without an API key](87-按需视觉粗剪公开复现.md#local-verification) · [Compare two candidates](https://lshiii.github.io/LiveCut-AI/start.en.html#visual-comparison)

</details>

<details>
<summary>Workbench features and limits</summary>

| Task | How it works |
| --- | --- |
| Turn one brief into a rough cut of a long video | Choose whole-video rough cut to retrieve original passages and propose one cut for review and MP4 export. Enable on-demand vision to let the agent check a frame-dependent detail or compare two short candidates. If transcript retrieval yields no candidate in a supplied time range, the agent can consider shorter intervals from that range. Each evidence window is at most 15 seconds. One vision request sends up to four source screenshots linked to their original timestamps. [Whole-video rough cut](37-按需求检索与剪辑方案.md#整片粗剪) |
| Pull a specific explanation out of an hour-long recording | Describe what to keep or exclude. Review the candidate's source sentences and elapsed time. An optional second model can flag missing context. |
| Find when something was said or shown | Search the transcript or ask the video assistant. On-demand vision can check specific frames. Whole-video rough cut can also reuse published OCR from the same analysis to locate on-screen text before checking the actual frame. [Screen-text rough cut](37-按需求检索与剪辑方案.md#用画面文字定位粗剪候选) |
| Finish the cut with a human in control | Keep or remove passages by sentence, audition joins, and adjust the cut points. In **人工精剪** (fine cut), export the current trims as an MP4 up to ten minutes, or hand off an editable OpenTimelineIO timeline. |
| Diagnose a long-running job | See how many chapter-analysis windows have passed validation, then inspect model request limits and recovery state. Saved drafts and export revisions stay tied to their source. |

</details>

## Try the demo

### Try in your browser

**Render MP4** requires a browser with H.264 encoding support. Select **Share link** at the top or **Share this demo** after starting a download. The link preserves your kept sentences, candidate, and language, so someone else can pick up the same edit. If the browser blocks clipboard access, you can copy the link from the field next to the button. [Open the browser demo](https://lshiii.github.io/LiveCut-AI/?lang=en&case=short) · [Open the 14-second edit](https://lshiii.github.io/LiveCut-AI/?lang=en&case=short&keep=stale-while-refresh%2Cbackground%2Csame-schema)

For further editing, click **Download timeline ZIP**. Extract `livecut-demo.otio` and the source `lesson.mp4` into the same folder, then open the timeline in an editor that supports OpenTimelineIO. If the editor asks you to relink the source, select `lesson.mp4` in that folder.

### Edit your own video in the browser

Click **Choose video and subtitles** or drop an MP4, MOV, or WebM your browser can play. Add matching SRT or WebVTT at the same time to cut by subtitle. In **By time** mode, mark an in point and an out point with the source playhead or type the timecodes. Click **Add range** for each part you want to keep. The editor joins ranges in source order and merges adjacent or overlapping ranges. Your media stays in the browser. [Open the local editor](https://lshiii.github.io/LiveCut-AI/local.html?lang=en)

With at least two clips separated by a gap, use **Check joins** below the monitor. Compare **Play join** with **See previous lines → Hear with context**. Punctuation and pauses guide the search through up to 16 cues or 30 seconds. Overlapping captions, mid-caption starts and long passages may have no suggestion. Asterisks flag possible issues, so listen before restoring something you might have omitted deliberately. In **By time** mode, finish any manual edit, then **Add context** to change the in point. **Undo addition** is available until the next edit. [See an example](first-cut.md#english)

<a id="browser-whisper"></a>
**Start with speech if you have no captions**

1. Open a video with speech and select **Transcribe locally**. Download Whisper Base (about 57 MiB) once and use **Choose model file** to open `ggml-base-q5_1.bin`. No Docker or API key required.
2. Set the language and time range. For long videos, select **Try up to 30 seconds**. Click a timestamp to listen, correct names, numbers and split sentences, or clear a line to omit it. Select **Continue** for the rest.
3. Select **Download source SRT** to save a copy, then **Use these subtitles → Start a rough cut**. The exported cut SRT follows the new timeline.

Each CPU pass covers up to 30 seconds of audio and can take longer than playback. If you stop or a chunk fails, you can resume from the first unfinished chunk in the same tab. By default a reload clears progress. To resume later, select **Save or find progress** and wait for confirmation. Open the same video, use that button again, restore the transcript and reselect the model. This stores captions and corrections in this browser. Avoid shared devices and download important SRTs separately. Select up to 150 minutes per run, with a limit of 10,000 cues and 1 MiB. Use a desktop browser that can decode your audio. [Offline setup and model verification](../frontend/preview/README.md)

**Cut by topic**

Select **Start a rough cut**. Enter up to five topics, one per line, using words from the subtitles. Set a 1–180 second limit and select **Suggest a cut**. The browser divides time evenly, finds up to three alternatives per topic and merges overlapping clips in source order. No model runs. Unmatched topics are listed separately. In the local editor, review Mandarin homophones or English spelling suggestions against the audio. Prices require the full number and any unit you specify. If a price is missing, filter the captions to lines with digits.

The editor can separate short lists such as “CSS selectors and Sass inheritance” and flag a missing topic. Choose **Use one topic per line** to keep the line together. Use separate lines for precise requests involving quantities, prices or comparisons and review the matched captions.

If a topic has no match, look for repeated phrases from the captions. A mixed-language search for `CSS 选择器` might offer `CSS selectors` based on the shared word. Select a phrase to search again without changing your brief, time limit or exclusions. Select **Retry original search** to undo the change. This runs locally and does not translate your request.

Edit one line or preview a batch replacement. Confirming a change reruns the same topics and time limit without moving cuts already on the timeline. You can undo the last five corrections in the current session. Download the source SRT or save a draft before leaving. [Matching rules and limits](../frontend/preview/README.md#proof)

In **Skip sentences containing**, enter up to five phrases from the captions, one per line. You can also enter `Skip sponsor, giveaway` below your topics. Open **Review skipped lines** and select a timestamp to check the source. Exclusions match the caption wording. For instance, “price” won't catch an amount spoken without that word.

Open **Review lines and trim** to add context or remove a stray sentence. Trims keep the matched lines, avoid exclusions and overlap, and stay within the time limit. You can undo after applying. Check any manual time edits yourself. For synonyms or complex instructions, try the chat option below.

#### Edit with your own AI chat

**No footage handy?** [Open the 59-second CS50 cut](https://lshiii.github.io/LiveCut-AI/replay.html?lang=en&cut=5328150-5366140%2C5374540-5396200), click **Try the outline**, search for `599`, check section 35 and choose **Prepare lines**. This section explains why the background turns from red to blue at 599 pixels. Continue from step 3.

1. Open a video and its captions, choose **Use your AI chat**, and describe the cut and time limit. If you know the wording, enter up to five phrases, one per line. Choose **Build AI prompt** and skip to step 3. This includes matches and about 30 seconds on either side. Leave the phrases blank to use the whole transcript.
2. With at least 120 cues and no search phrases, you can **Choose sections**. LiveCut builds up to 48 sections in order, each with up to three excerpts. Pick 1–3 sections yourself or **Copy outline** into your chat. Paste the reply with `id` and `sections` and select **Mark suggested sections**. Caption search filters the list but leaves the copied outline intact. Excerpts may miss conditions, so include neighboring sections if needed. **Prepare lines** adds up to 30 seconds of context on each side.
3. Check the included lines. Choose **Copy prompt** or download the TXT and send it to your chat. Paste the JSON reply with `id` and `ranges`, then select **Review clips**. The editor sends no captions to the model on its own. Check for private material before sharing the brief or any excerpts with a chat provider.
4. Play each interval before applying. LiveCut accepts up to 12 clips totaling 180 seconds and rejects mismatched replies, overlapping clips, excess duration and selections across omitted subtitles. Undo the edit or refine the points, then export your own footage as MP4, SRT or OTIO. For background transcription or automatic model calls, use the [full Workbench](#use-your-own-video).

Select the source timecode, enter a time such as `1:29:35.800`, then select **Go** or press Enter. Use **−1s** and **+1s** to inspect nearby frames before marking the cut. The cut keeps its own preview position while you inspect the source or click subtitles. **Preview cut** starts at the first kept range the first time. Scrub the cut timeline to start somewhere else.

Add a UTF-8 SRT or WebVTT file with up to 10,000 cues. Both the original file and its SRT conversion must fit within 1 MiB. In **By subtitles** mode, search for a phrase or scrub through the source and select **Find playhead** to jump to the current cue.

Select **Context** on a search result to read the surrounding lines. Choose **Start here** on the first cue and **Select to here** on the last, even across pages. Review the new cue count and cut duration, then select **Keep these subtitles**. This includes intervening cues that did not match the search.

Select **Refine cut by time** to copy the retained ranges and adjust their in and out points. The editor asks before replacing existing time ranges. Switch back to **By subtitles** to revisit your cue selection. In time mode, the exported SRT includes subtitle cues that intersect the retained ranges.

If a replacement file fails to load, the current source and edits remain available. Once a replacement loads, choose the subtitles for the new video.

To resume later, click **Download draft** or select **Save an editable draft** below the MP4 download message. Keep the JSON alongside the source video. When you return, choose the source and open the draft, then click **Apply draft**. The JSON includes both selections, any imported subtitle text, the playhead, and audio options. The browser checks the full SHA-256 of the chosen video, so you can restore from a renamed copy of the same file.

For offline use, open the local editor while online and click **Prepare offline use** at the bottom of the page. When the editor is ready, you can close it and reopen the same address offline in the same browser. Choose your source video and draft again to resume.

Click **Render MP4** to export up to ten minutes of selected footage in a browser that supports H.264 encoding. Keeping the original audio requires AAC encoding support. Uncheck **Keep audio** to export a silent video. **Download cut SRT** trims subtitles to the kept ranges and retimes them for playback alongside the MP4.

To pick up a cut from the workbench or browser editor, choose **Open OTIO** in the local editor and select a single-source LiveCut timeline and its original video. Review the ranges, duration, and audio, then click **Apply timeline**. Timelines with a source SHA-256 can verify a renamed copy of the same video. Timelines carrying a filename and duration are checked against those two values. The editor shows when applying a timeline will replace existing time ranges.

Keep editing the in and out points, then export an MP4 or a new OTIO. Use SRT or WebVTT aligned with the original video's clock if you need subtitles. You can also open the OTIO beside its source in another editor that supports OpenTimelineIO. [Open the local editor](https://lshiii.github.io/LiveCut-AI/local.html?lang=en) · [Set up the full workbench](quickstart.en.md)

### Run with Docker

Start **Docker with Compose** and a Linux container engine.

#### Run the key-free demo from the Workbench ZIP

Extract the current quick-start or source-build ZIP and run the command below from that folder. You need Python 3.11+ and an internet connection for first launch. The isolated demo opens at `127.0.0.1:18180` with synthetic footage and prepared candidates. Review and confirm a cut to render and download a real MP4 with FFmpeg. [Quick-start ZIP](https://lshiii.github.io/LiveCut-AI/livecut-workbench-fast.zip) · [Source-build ZIP](https://lshiii.github.io/LiveCut-AI/livecut-workbench.zip)

| System | Start the demo | Stop the demo |
| --- | --- | --- |
| Windows PowerShell | `.\Start-Workbench.cmd --demo` | `.\Start-Workbench.cmd --stop-demo` |
| macOS or Linux | `python3 scripts/start-workbench.py --demo` | `python3 scripts/start-workbench.py --stop-demo` |

The demo uses separate temporary storage. `--stop-demo` stops only the demo, so download any MP4 you want to keep before stopping it. To analyze the sample or your own video with a text model, start the full workbench. [Set up the full workbench](quickstart.en.md#start-with-docker)

#### Download the standalone launcher

Download [docker-demo.compose.json](https://lshiii.github.io/LiveCut-AI/docker-demo.compose.json). In the download folder, run this command. Docker builds the demo from a pinned public source commit and retrieves its dependencies on first start.

```sh
docker compose -f docker-demo.compose.json up --build --wait
```

Open the workbench and select **演示素材-缓存课程.mp4** in the library. To stop the demo and remove its containers, run `docker compose -f docker-demo.compose.json down`. [Open the workbench](http://127.0.0.1:18180/)

#### Download the prebuilt package for Linux x64

Sign in to GitHub, open [Docker demo downloads](https://github.com/Lshiii/LiveCut-AI/actions/workflows/demo-download.yml), and download `livecut-docker-demo-linux-amd64` from the **Summary** page of a successful run. Artifacts expire after 14 days.

The package works with a Linux/amd64 container engine, including Docker Desktop in Linux container mode on Windows x64 and Docker on x64 Linux. On Windows, extract the bundle and run `.\Start-Demo.ps1` in PowerShell from the folder containing `compose.json`. It loads the image and opens the prepared editing job. You can also run these Docker commands directly from the same folder.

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

The container build and runtime handle Java, Node.js, Python, and FFmpeg. The demo uses temporary MySQL storage, synthetic footage, and fixed model responses, and publishes the workbench on `127.0.0.1`. Download any exports you want to keep before stopping. To remove the demo containers and network, run `docker compose -f compose.json down` from the extracted bundle or `docker compose -f infra/compose.demo.yml down` from the source checkout.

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

![Docker workbench seeking to the missed condition at 15 seconds, confirming the candidate, and exporting MP4](images/readme/43-evidence-review-demo.gif)

### Use your own video

Install Python 3.11+ and Docker with a local Linux container engine. Use Compose 2.17+ for the quick-start ZIP. It contains the built web app and Java service. The first start still downloads runtime images, the worker source at the bundled revision, and dependencies. [Quick-start ZIP](https://lshiii.github.io/LiveCut-AI/livecut-workbench-fast.zip) · [Quick-start SHA-256](https://lshiii.github.io/LiveCut-AI/livecut-workbench-fast.sha256) · [Source-build ZIP](https://lshiii.github.io/LiveCut-AI/livecut-workbench.zip) · [Source-build SHA-256](https://lshiii.github.io/LiveCut-AI/livecut-workbench.sha256)

For a local text model, run `.\Start-Workbench.cmd --setup-local-model` on Windows or `python3 scripts/start-workbench.py --setup-local-model` on macOS or Linux. The launcher downloads and verifies the tested Qwen3-4B GGUF (about 2.5 GB), then starts the workbench. If the download stops, rerun the same command to resume. The model runs on your CPU and needs no text API key. You can supply matching subtitles or enable local Whisper directly in the workbench. [Local model setup](quickstart.en.md#use-a-local-gguf-model-with-docker)

<a id="hosted-text-setup"></a>

Run `.\Start-Workbench.cmd --setup` on Windows PowerShell or `python3 scripts/start-workbench.py --setup` on macOS or Linux to configure a hosted text model and start the workbench. To switch back to saved hosted settings, use `--use-hosted`. Once the workbench is open, `--check-text` checks the running model with at most one request. [English quickstart](quickstart.en.md)

These commands apply to the current Pages downloads above or the latest source. The ZIPs with the same names on GitHub Releases are pinned to `v0.1.0-preview.1`. Follow that release’s instructions to reproduce the preview. [Pinned preview and SHA-256 checksums](https://github.com/Lshiii/LiveCut-AI/releases/tag/v0.1.0-preview.1)

<a id="hosted-text-local-whisper"></a>

#### Hosted text model + local Whisper

For a video with speech and no subtitles, use the [current Pages quick-start ZIP](https://lshiii.github.io/LiveCut-AI/livecut-workbench-fast.zip) or the `main` branch. Run [`--setup`](#hosted-text-setup), then use the command for your platform from the same folder. If your hosted text model is already configured, go straight to enabling Whisper.

| Platform | Enable local Whisper |
| --- | --- |
| Windows PowerShell | `.\Start-Workbench.cmd --setup-local-asr` |
| macOS or Linux | `python3 scripts/start-workbench.py --setup-local-asr` |

The first run downloads and verifies the Whisper base model (about 142 MiB). Once you see `Local Whisper transcription: READY`, import the MP4 and select **本地 Whisper 转写** (local Whisper) as the transcript source. The local Worker transcribes the audio. Your configured hosted text model handles chapter analysis and rough-cut planning. The launcher remembers these settings. [Startup steps](https://lshiii.github.io/LiveCut-AI/start.en.html#hosted-text-local-whisper)

#### Analyze and cut a video

In the full workbench, choose **导入样片与字幕** to import a 25-second silent lesson with its captions. Choose **按要求粗剪** (cut from a brief), check **已有字幕** (existing subtitles), then click **用样片要求试跑** to fill in an editable brief. Check the request limit and select **生成粗剪草稿** (generate draft). The workflow uses your configured text model and makes no speech recognition calls. [Get the input files and brief](quickstart.en.md#first-agent-cut)

Choose **已有字幕** for matching UTF-8 SRT or WebVTT files. To use cloud transcription, set `DASHSCOPE_API_KEY` separately in `.env.workbench`, restart, then choose **云端自动语音转写** (automatic cloud transcription). Silent screen recordings with subtitles export MP4 and OTIO with a picture track only. Vision and local OCR can be enabled in the Docker workbench. Public single-video link import supports YouTube, Bilibili, and Douyin. When a YouTube import yields one eligible public creator-supplied subtitle track, you can select it to skip speech transcription. [Configure and test the text model](quickstart.en.md#test-text-model) · [Use existing subtitles](quickstart.en.md#use-existing-subtitles) · [Enable Docker OCR](quickstart.en.md#docker-local-ocr) · [Link import details](81-视频链接导入.md)

If cloud transcription fails, choose **使用已有字幕新建分析** in the task details to start a separate analysis from matching SRT or WebVTT on the same video. It uses zero ASR requests and preserves the original task and call history.

Upload an MP4 with one H.264 video track and, if present, one AAC audio track. The file picker checks recognizable codecs locally and shows a conversion command for formats such as HEVC (H.265).

After import, select **按要求粗剪**, enter a brief, check the budget, then click **生成粗剪草稿**. Quick cut builds a local index of the transcript and skips chapter generation. Planning defaults to a maximum of two text requests including retries. A matching subtitle file also skips speech transcription. You can also schedule from Task details while analysis runs. Once the reservation is saved, you can close the browser while Workbench and its Worker keep running. When you return, select the video in the library and open **粗剪预约** (scheduled rough cut) to follow that analysis or review its exact cut before exporting. [Reservation behavior](37-按需求检索与剪辑方案.md#deferred-rough-cut)

For videos without subtitles, the current Workbench ZIP can run both Whisper transcription and rough-cut planning on your machine. Run `.\Start-Workbench.cmd --setup-local` in Windows PowerShell or `python3 scripts/start-workbench.py --setup-local-model --setup-local-asr` on macOS or Linux. Import an MP4 with speech and select **本地 Whisper 转写**. New jobs using the current Worker save each completed 15-minute chunk so transcription can resume after an interruption. [Setup guide](https://lshiii.github.io/LiveCut-AI/start.en.html#local-whisper-setup)

For long videos without matching subtitles, select **按 15 分钟分段转写** (transcribe in 15-minute chunks) when creating an analysis. Whole-file transcription is the default. When the browser reads a duration over 15 minutes and up to 150 minutes, the option shows the estimated maximum chunk count and how many submissions would remain if the first pass used that many. For **2:03:31.625**, that means up to **9 chunks** and **1 remaining submission** if all 9 are sent. Whether a replacement can be submitted depends on the run. For videos over 150 minutes, the option points you to matching subtitles or your provider’s whole-file duration limit. You can still choose the transcription method when the browser cannot read the duration.

Once the first chunk is saved, the ASR row in Task Details shows the saved and total chunk counts. When every chunk is saved, the worker publishes a merged transcript with source timestamps before topic analysis begins. A manual stage retry keeps the saved progress, skips those chunks, and checks the provider's original task when its ID is known. An unknown submission outcome stops further submission. If the provider confirmed failure and the remaining budget covers every first submission, the retry can submit that chunk one more time. Each analysis allows at most 10 submissions. A fixed chunk boundary can split a sentence.

If your video has no subtitle file, run the local Whisper command with `--docker --download-model`, then review the generated SRT and import it alongside the video. The first run can download the pinned Whisper model (about 142 MiB) and build the transcription image. The Workbench can use a separate GGUF model on your CPU for topic analysis and transcript-based rough cuts. [Generate subtitles locally](quickstart.en.md#local-subtitles) · [Run a local GGUF model in Docker](quickstart.en.md#use-a-local-gguf-model-with-docker)

## Implementation and verification

- **Live-commerce replay.** Given a brief without timestamps, the agent used two text-model requests to find the fish and cooking-oil introductions in a **47-minute replay**. The **37.7-second** export preserves both product names and stated uses, ending before the price and bundle calculations. [Review the source intervals](https://lshiii.github.io/LiveCut-AI/start.en.html#commerce-replay) · [Verification notes](85-剪辑候选离线对照评测.md#commerce-replay-evaluation)
- **Reviewable evidence.** A clip retains source intervals and transcript citations. The [offline clip evaluation](85-剪辑候选离线对照评测.md) checks required sentences, excluded passages, and review gaps under the same source and planning setup.
- **Real media workflow.** On a 59-minute lecture, a human trimmed two of the seven candidate sentences. The two resulting retained intervals totaled 77.273 seconds in the plan. The rendered MP4 measured 77.281 seconds. [Original verification notes](83-逐句粗剪与可编辑时间线.md) · [Editing walkthrough](workbench-guide.md#paper-edit)
- **Recoverable stages.** Spring Boot stores job state, leases, revisions, and model budgets in MySQL. Python workers retrieve evidence and render with FFmpeg. Kafka notifications are optional, and the database is the authoritative stage state. [Task dispatch](80-Kafka阶段通知与可靠调度.md) · [Capacity-aware claims](86-容量感知阶段领取.md)

[Contributing and local checks](../CONTRIBUTING.md) · [Contribute a browser test case](../CONTRIBUTING.md#browser-demo) · [Report a problem](https://github.com/Lshiii/LiveCut-AI/issues/new/choose) · [Architecture and usage in Chinese](../README.md#技术实现)
