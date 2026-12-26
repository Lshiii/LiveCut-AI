# LiveCut AI

**Turn a long recording into a rough cut you can edit.** Describe what to keep from a lecture, interview or stream. The agent picks clips linked to the original words. Listen across the joins, adjust the cut and export an MP4 with audio, subtitles or an OpenTimelineIO timeline.

[**Play the cut**](https://lshiii.github.io/LiveCut-AI/replay.html?lang=en&cut=4730610-4751050%2C4773860-4807910%2C4812280-4823690%2C7217360-7226210%2C7238090-7280330) · [Cut your video](https://lshiii.github.io/LiveCut-AI/local.html?lang=en) · [CLI](docs/rough-cut-cli.md#english) · [Get the workbench](#run-with-docker) · [简体中文](README.md)

> **Sample brief** · Explain the nested list selectors and the Sass success message in two minutes. Skip Bootstrap.

[![Play the CS50 edit. Three CSS clips and two Sass clips from a 2h 03m lecture, totaling 1m 56.990s.](docs/images/readme/quick-cut.svg)](https://lshiii.github.io/LiveCut-AI/replay.html?lang=en&cut=4730610-4751050%2C4773860-4807910%2C4812280-4823690%2C7217360-7226210%2C7238090-7280330)

**Listen to the joins before clips 2 and 5.** Both start with “But”. Play from three seconds before each join. If the speaker seems to skip a step, move the in point earlier and play it again. No account or API key needed.

This run used 2,350 existing English captions and two text model calls. The first selection lasted 136.290 seconds. LiveCut trimmed it to **116.990 seconds** at caption boundaries and marked it for review. The sentence above summarizes the longer prompt used in the run. [Exact prompt, source times and export checks](docs/first-cut.md#english) · [Compare the earlier two-clip run](https://lshiii.github.io/LiveCut-AI/start.en.html#whole-course-cut)

Try a different edit. [Explain CSS selectors in one minute](https://lshiii.github.io/LiveCut-AI/replay.html?lang=en&try=selectors) opens an editable brief. The browser matches course terms against the captions locally, without a model.

## Get started

<a id="browser-whisper"></a><a id="edit-with-your-own-ai-chat"></a>

| What you have | Start here | What to try |
| --- | --- | --- |
| A minute to explore | [Open a 25-second silent sample](https://lshiii.github.io/LiveCut-AI/local.html?lang=en&sample=lesson&keep=same-schema%2Cnew-schema) | Preview the last two sentences, move a cut point and export |
| An AI chat you already use | [Try cutting CS50](https://lshiii.github.io/LiveCut-AI/replay.html?lang=en&cut=5328150-5366140%2C5374540-5396200) | Choose **Try the outline**. Share the outline first, then only the lines you need. [Two chat messages](docs/handbook.en.md#edit-with-your-own-ai-chat), no API key |
| A local video | [Open the browser editor](https://lshiii.github.io/LiveCut-AI/local.html?lang=en) | Bring captions or [transcribe locally](docs/handbook.en.md#browser-whisper). Find lines, edit by sentence and export |
| Codex or another assistant with terminal access | [Try a prompt](docs/assistant-cut.md#english) | Search captions, check selected frames and draft a cut without a separate key. [Watch the 57-second result](https://lshiii.github.io/LiveCut-AI/replay.html?lang=en&cut=5309760-5315590%2C5328340-5366460%2C5375800-5388700) |
| An MP4 and a text model | [Generate a draft](#cut-from-a-brief) | Get an editable timeline and retimed captions without running a server |
| A public video link or recurring projects | [Run the workbench](#run-with-docker) | Import a video, transcribe, generate drafts, ask questions, check frames and manage exports |

The browser editor processes local files on your device. The lecture player streams from CS50. If you choose a hosted model, the configured provider receives the relevant text, audio or selected frames and may charge for requests. A saved edit can include your full transcript. Check it before sharing.

## Cut from a brief

**Make a 16-second cut.** Install [uv](https://docs.astral.sh/uv/) and FFmpeg with ffprobe. Run this in an empty directory to try the current main branch directly from GitHub. No Git or API key required.

```sh
uvx --from https://github.com/Lshiii/LiveCut-AI/archive/refs/heads/main.zip python -I -m livecut demo
```

Play `livecut-demo/cut.mp4` with `cut.srt`. The demo uses a 25-second silent lesson and **preset cuts**. Append `--pick 4-5 --out short` to keep just the last two sentences (11.5 seconds). [Edit the result](docs/rough-cut-cli.md#demo-en)

**Cut your own video with AI.** Install Git and verify your setup. The `--check` command makes no model calls.

```sh
git clone --depth 1 https://github.com/Lshiii/LiveCut-AI.git
cd LiveCut-AI
uv run --locked --no-dev python -m livecut rough-cut frontend/preview/public/sample/lesson.mp4 --brief "Show when the cache is safe to reuse in under 20 seconds" --check
```

If Windows blocks the interpreter, [select an approved Python install](docs/rough-cut-cli.md#windows-install). Once you see `checked`, [configure a local or hosted model](docs/rough-cut-cli.md#english). If you have subtitles, put your `lecture.mp4` and `lecture.srt` together.

```sh
uv run --locked --no-dev python -m livecut rough-cut "lecture.mp4" --brief "Keep the conditions for each method and the comparison. Skip the introduction. Stay under two minutes." --out draft --preview
```

**Only have a video?** [Watch the 59-second edit](https://lshiii.github.io/LiveCut-AI/replay.html?lang=en&cut=5328150-5366140%2C5374540-5396200). Listen for two thresholds, then watch the page change color. [How the cut was made](docs/first-cut.md#video-only-en).

Run this command on your own recording. It downloads a [local speech model](docs/rough-cut-cli.md#speech-en) once (~156 MiB), then transcribes on your CPU with checkpoints. Your configured text model still selects the cuts.

```sh
uv run --locked --no-dev --extra speech python -m livecut rough-cut "lecture.mp4" --transcribe --download-model --brief "Explain both test conditions and show the result in under two minutes" --out draft --preview
```

Watch `draft/preview.mp4`. To edit, drop the **original video** and `draft/livecut-browser-draft.json` into the [editor](https://lshiii.github.io/LiveCut-AI/local.html?lang=en). Save the new draft and [render it locally with FFmpeg](docs/rough-cut-cli.md#render-draft) without calling the model again.

## Run with Docker

<a id="use-your-own-video"></a><a id="hosted-text-setup"></a><a id="hosted-text-local-whisper"></a>

[Download the current workbench ZIP](https://lshiii.github.io/LiveCut-AI/livecut-workbench-fast.zip) · [SHA-256](https://lshiii.github.io/LiveCut-AI/livecut-workbench-fast.sha256) · [Setup guide](docs/quickstart.en.md) · [Key-free demo](docs/handbook.en.md#run-with-docker)

Prepare Python 3.11+, Docker and Compose 2.17+ with Linux containers. Extract the ZIP to a fresh directory. Open a terminal there and run the command for your system. The first run downloads dependencies.

| Windows PowerShell | macOS / Linux |
| --- | --- |
| `.\Start-Workbench.cmd --setup` | `python3 scripts/start-workbench.py --setup` |

Open the [workbench](http://127.0.0.1:18181/). Its interface is in Chinese. Upload an MP4 or import a supported public video from YouTube, Bilibili or Douyin. Choose **按要求粗剪** (cut from a brief), describe what to keep, check the call limit and select **生成粗剪草稿** (generate draft). [First cut walkthrough](docs/quickstart.en.md#first-agent-cut) · [Local GGUF](docs/quickstart.en.md#use-a-local-gguf-model-with-docker) · [Hosted text with local Whisper](docs/handbook.en.md#hosted-text-local-whisper)

The [tagged preview](https://github.com/Lshiii/LiveCut-AI/releases/tag/v0.1.0-preview.1) preserves an earlier build. The commands here target the current main branch.

## Implementation and verification

- **Select passages.** LiveCut groups the transcript locally. A model breaks down the request. The retriever finds source lines and context, then the model selects clips. Quick cuts default to two text calls including retries. Transcription and optional frame checks have separate budgets.
- **Inspect the evidence.** The program maps line IDs to source times. Check the original when a cut runs long, drops a condition or starts mid-thought. [See a frame check when the transcript missed a color](https://lshiii.github.io/LiveCut-AI/start.en.html#focused-vision).
- **Review and export.** Java owns durable jobs, budgets and confirmations. Python workers handle retrieval, inference and media. Take the timeline to your editor or confirm a movie export in the workbench. [Technical notes](docs/handbook.en.md#implementation-and-verification) · [Evaluation and failures, in Chinese](docs/85-剪辑候选离线对照评测.md)

## Limits and feedback

- The browser editor matches words locally and accepts replies you paste from a chat. For automatic model calls, use the CLI or workbench.
- The local editor’s MP4 export requires compatible codecs and supports edits up to ten minutes. Use [render-draft](docs/rough-cut-cli.md#render-draft) or OTIO for longer edits.
- Transcript errors and distant context can change the result. [Report a missed clip](https://github.com/Lshiii/LiveCut-AI/issues/new/choose) with a brief and timestamps. Keep private media, transcripts and credentials out of public reports.

[Full handbook](docs/handbook.en.md) · [Development and testing](CONTRIBUTING.md) · [Contribute a reproducible example](CONTRIBUTING.md#browser-demo)
