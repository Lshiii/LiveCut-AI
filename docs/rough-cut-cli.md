# 从一句话到可编辑的粗剪

[English](#english) · [网页编辑器](https://lshiii.github.io/LiveCut-AI/local.html?lang=zh-CN) · [完整工作台](workbench-guide.md)

有 MP4 就可以试剪。有 SRT 就直接用，只有视频也能[在本机转写](#local-speech)。用 `rough-cut` 在本机生成一份能接着改的草稿。命令复用工作台的选段器，无需启动 Docker、Java、数据库或后台 Worker。模型负责理解要求、选择原句，FFmpeg 只在选择 `--preview` 时编码。

已经在用 Codex 等能运行本机命令的助手？也可[让现有助手查字幕、核对画面和组装草稿](assistant-cut.md)，无需在项目中配置文本模型。

<a id="demo"></a>

## 不配密钥，先导出一条样片

只有 [uv](https://docs.astral.sh/uv/) 和 FFmpeg（含 ffprobe）也能试剪。在一个空目录运行下面第一行。想试另一种剪法，再运行第二行。

```sh
uvx --from https://github.com/Lshiii/LiveCut-AI/archive/refs/heads/main.zip python -I -m livecut demo
uvx --from https://github.com/Lshiii/LiveCut-AI/archive/refs/heads/main.zip python -I -m livecut demo --pick 4-5 --out short
```

第一行按预设保留第 2、4、5 句，25 秒剪成 16 秒。第二行手选第 4–5 句，得到 11.5 秒。输出目录必须是新目录，两次操作都不会调用模型。原片和成片都没有声音。

- 先用播放器打开 `livecut-demo/cut.mp4`，配套字幕是 `cut.srt`。
- 想改剪点，将同目录的 **lesson.mp4** 和 **livecut-browser-draft.json** 一起拖到[网页编辑器](https://lshiii.github.io/LiveCut-AI/local.html?lang=zh-CN)，点 **预览成片**。时间线上的接点在 4.5 秒处。可打开 `lesson.srt` 对照编号。
- 已经有源码时，在仓库根目录运行 `uv run --locked --no-dev python -m livecut demo` 即可。使用 `uvx` 时，第一次运行会下载主分支源码和依赖，版本可能随时间变化。要固定版本，请在指定提交的源码目录用锁文件运行。若看到旧命令，可在 `uvx` 后加 `--refresh-package livecut-ai` 更新缓存。
- Windows 若限制特定的解释器，可在 `uvx` 后加 `--python 3.14` 选择已安装且允许使用的 Python 3.14。没有可用的本机环境时，可[打开同一条素材](https://lshiii.github.io/LiveCut-AI/local.html?lang=zh-CN&sample=lesson&keep=same-schema%2Cnew-schema)试剪最后两句。

## 先做一次免费检查

准备 [uv](https://docs.astral.sh/uv/)、Git 和带有 `ffprobe` 的 FFmpeg。使用 Python 3.11–3.14，初次运行 uv 可能下载 Python 和依赖。下面的命令在 PowerShell、bash 和 zsh 中通用。

```sh
git clone --depth 1 https://github.com/Lshiii/LiveCut-AI.git
cd LiveCut-AI
uv run --locked --no-dev python -m livecut rough-cut frontend/preview/public/sample/lesson.mp4 --brief "讲清过期缓存什么时候可复用，版本变了怎么办，成片不超过 20 秒" --check
```

看到 `"status": "checked"`、`"subtitle_count": 5` 和 `"new_text_calls": 0`，说明 25 秒内置样片、字幕和本机检索可用。`--check` 不创建输出，不访问文本服务。`provider_configured` 仅检查配置形式，无法验证密钥、余额或模型能力。样片是无声合成课件。`requested_limit_ms` 是识别出的成片时长上限，20 秒对应 `20000`。如果为 `null`，请用「成片不超过 20 秒」这样的明确表述。

新版也能解析「用两分钟讲清」和「剪一条 60 秒的商品介绍」。原片位置、分段要求或近似时长容易有歧义，建议先用 `--check` 核对。旧目录重跑沿用原版规则和已记录的调用，另起需求时请指定新目录。

想先看看打开后的样子？在 [网页编辑器](https://lshiii.github.io/LiveCut-AI/local.html?lang=zh-CN) 同时选择下面两个仓库文件，点击「预览成片」。这份固定选段是跨语言测试样例，全程无需模型。

- [lesson.mp4](../frontend/preview/public/sample/lesson.mp4)
- [rough-cut-draft.synthetic.json](../fixtures/rough-cut-draft.synthetic.json)

<a id="windows-python"></a>

### Windows 选择 Python

仓库默认使用 Python 3.11。若 Windows 报错 4551，先核对报错里的解释器路径。已安装并允许使用 Python 3.14 时，可在同一个 PowerShell 窗口中指定版本。下面用单独的虚拟环境，保留原来的开发环境。

```powershell
$env:UV_PROJECT_ENVIRONMENT = '.venv314'
uv run --locked --python 3.14 --no-dev python -m livecut rough-cut frontend/preview/public/sample/lesson.mp4 --brief "讲清缓存复用的条件，控制在 20 秒内" --check
```

后续命令也在 `uv run` 后加上 `--python 3.14`。若电脑仍限制执行，请使用获准的开发环境或[浏览器编辑器](https://lshiii.github.io/LiveCut-AI/local.html?lang=zh-CN)。无需更改系统安全设置。

## 选择一个文本服务

使用当前终端的环境变量。命令不自动读取工作台的 `.env.workbench`。密钥只交给自己信任的服务。请勿把密钥写进仓库、命令参数或截图。

| 已有服务 | 设置 |
| --- | --- |
| 阿里云百炼原生接口 | 设置 `DASHSCOPE_API_KEY` 或 `LIVECUT_TEXT_API_KEY`。新终端默认使用 `dashscope` 和 `qwen-plus` |
| 兼容 OpenAI Chat Completions 的云端服务 | 设置 `LIVECUT_TEXT_API_STYLE=openai`、`LIVECUT_TEXT_BASE_URL`（服务商提供的 HTTPS 根地址，如带 `/v1`）、`LIVECUT_TEXT_MODEL` 和 `LIVECUT_TEXT_API_KEY`。不会转用百炼密钥 |
| 已在本机运行的兼容服务 | 设置 `LIVECUT_TEXT_API_STYLE=local-openai`、`LIVECUT_TEXT_BASE_URL=http://127.0.0.1:端口/v1` 和 `LIVECUT_TEXT_MODEL`。不发送密钥，需支持结构化 JSON 回复 |

PowerShell 7 在新终端里临时输入百炼密钥的方式如下。运行结束后可关闭这个终端。

```powershell
$env:DASHSCOPE_API_KEY = Read-Host 'DashScope API Key' -MaskInput
```

bash 可以用以下命令。

```bash
read -rs -p 'DashScope API Key: ' DASHSCOPE_API_KEY
export DASHSCOPE_API_KEY
```

<a id="local-speech"></a>

## 只有视频，先生成字幕或直接试剪

本机 CPU 可以处理有 AAC 原声、时间从零开始的 H.264 MP4，最长 150 分钟。建议先试一小段。第一条检查运行环境，第二条只生成字幕，两条都无需文本模型或云端 ASR。先装好 FFmpeg 与 ffprobe。Windows 遇到 DLL 加载限制时，查看[解释器选择](#windows-python)。

```sh
uv run --locked --no-dev --extra speech python -m livecut captions "lecture.mp4" --check
uv run --locked --no-dev --extra speech python -m livecut captions "lecture.mp4" --download-model
```

- `--check` 仅检查媒体、依赖和模型文件。在新的 uv 环境中，uv 仍需获取 Python 和依赖。`runtime_ready` 和 `ffmpeg_ready` 应为 true。首次 `model_ready` 可为 false。
- `--download-model` 首次从 GitHub 获取约 156 MiB 压缩包，核对包和两个文件的 SHA-256。以后可省略。默认目录为 `~/.cache/livecut-ai/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17`。离线安装可解压[相同版本](https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17.tar.bz2)，用 `--model-dir` 指向同时包含 `model.int8.onnx` 与 `tokens.txt` 的目录。模型和 16 kHz 临时音频会占用磁盘空间。
- 输出是 `livecut-transcript/source.srt`，可直接送入浏览器或命令行。保留原件，另存校对版。用 `--subtitles livecut-transcript/source.srt` 可以用同一份字幕试多条要求，每个要求换一个 `--out` 目录。
- 默认自动识别语言，也可用 `--language zh`、`en`、`ja`、`ko` 或 `yue`。中断后原样重跑。程序重新检查原片并解码音轨，沿用已完成的识别结果。每处理一段就原子保存到 `.livecut-asr.json`，包括静音段。通常每段 10–20 秒，末段可更短。修改原片、语言或遇到进度损坏时请保留旧目录并换新目录。
- 专有名词、中英混说、数字和句首时间可能有误，重要内容请回听。这里使用阿里巴巴集团 FunAudioLLM / FunASR 团队的 [SenseVoiceSmall](https://huggingface.co/FunAudioLLM/SenseVoiceSmall) 及 [sherpa-onnx 的 int8 转换包](https://k2-fsa.github.io/sherpa/onnx/sense-voice/pretrained.html)。权重单独获取，使用前请阅读[模型许可](https://github.com/QwenAudio/SenseVoice/blob/995f3f014d60436dd3f0272b1cad4daa6a46d35c/MODEL_LICENSE.md)。

**想从原片一步到样片？** 配好[文本服务](#选择一个文本服务)后直接运行下面这条，无需先运行 `captions`。程序把字幕保存在 `draft/transcript/source.srt`，把要求和相关文本交给你配置的模型选段。选段失败也能继续用这份字幕。原片、音轨和检查点保留在本机。

```sh
uv run --locked --no-dev --extra speech python -m livecut rough-cut "lecture.mp4" --transcribe --download-model --brief "保留实验的两个条件和结果，成片不超过两分钟" --out draft --preview
```

## 生成草稿，再回看

```sh
uv run --locked --no-dev python -m livecut rough-cut frontend/preview/public/sample/lesson.mp4 --brief "讲清过期缓存什么时候可复用，版本变了怎么办，成片不超过 20 秒" --out livecut-draft --preview
```

换成自己的视频时，把原片和字幕放在一起，如 `lecture.mp4` 与 `lecture.srt`，或者显式指定字幕路径。新要求用新的空目录。

```sh
uv run --locked --no-dev python -m livecut rough-cut "lecture.mp4" --subtitles "captions.srt" --brief "保留两种方法的适用条件和对比实验，跳过自我介绍，按原顺序，成片不超过两分钟" --out "cuts/compare"
```

1. 将**原片**和输出目录的 **livecut-browser-draft.json** 一起拖进[编辑器](https://lshiii.github.io/LiveCut-AI/local.html?lang=zh-CN)。页面在本机比对文件内容，重命名过的同一份原片也可以。别用新生成的 preview.mp4 代替原片。
2. 展开「初稿待核对」或「初稿已选段」查看原要求和生成时的提示。点保留区间回原片检查，尤其留意指代、转折和前提。点「编辑」改入点、出点，再预览成片。
3. 在播放器下的「检查接点」选两段，点「听接点」回放两侧各最多 3 秒。带星号的入点从转折词开始，或落在一条字幕中间。能找到相邻前文时，点「看原片前文」→「试听补回后」。先核对多出的内容和总长，确实需要再点「确认补回」。可撤销最近一次补回。
4. 下载调整后的草稿、成片 SRT 或 OTIO。浏览器支持的 MP4 成片最长 10 分钟，受设备、编解码能力限制。修改后的草稿请另存。用下面的 `render-draft` 导出调整后的版本，重新执行 `rough-cut` 只会取回原始选段。

选段总长超过 3 分钟时，本地编辑器会分块编码，输出上限为 512 MiB。请保持页面打开，导出前建议先下载草稿。实际内存占用与设备、原片和浏览器有关。CS50 在线演示和按主题自动选段仍限 3 分钟，可在本地编辑器手动加长。

| 输出 | 用途 |
| --- | --- |
| `livecut-browser-draft.json` | 原片指纹、选段、原片字幕全文、要求和初稿提示。不要公开私人草稿 |
| `draft.srt` | 初稿时间线上的字幕。第一段从零开始，后续段跟随前一段 |
| `preview.mp4` | 可选的本机预览。保留原声，不烧字幕，不自动视为确认 |
| `.livecut/` | 模型输入、回复、检索记录和请求状态。留在本机以便复用 |

**费用与恢复。** 云端模式会发送剪辑要求、用于查找和核对的字幕内容及相关时间信息，短视频可能覆盖全部字幕。音视频保留在本机。默认整次最多 2 个文本请求，包含格式修复，启动时可用 `--max-calls 3` 或 `4`。有 SRT 时跳过 ASR。选段不调用视觉模型，也不调用模型做章节分析。相同输入、模型、预算和输出目录可复用已有记录，补加 `--preview` 即可本地编码。回执不明时会停止，请先查服务商用量。换目录相当于开启新一轮，可能重新计费。

**适用范围。** 输入为时间轴对齐的 H.264 MP4，可带 AAC 音频。字幕需 UTF-8 SRT，按时间排序、无重叠、在片长内，最多 10,000 条，标准化后也需在 1 MiB 内。缺字幕可用[本机 CPU](#local-speech) 或[浏览器 Whisper](handbook.md#local-subtitles)。要处理链接导入、云端转写、画面核对或后台队列，请使用[完整工作台](workbench-guide.md)。

**时长不够时。** 需要看操作步骤请在要求中写明。遇到「解释条件，再展示效果」这类要求，选段器会尝试把规则和演示一起放入总时长，提示缺失的数值条件。若超时后无法保住关键信息，检查待核对提示或命令行的具体原因。可以用 `--subtitles draft/transcript/source.srt` 另起一份要求，避免重复识别。新要求会重新调用文本模型。

**诊断。** 标准输出是一行 JSON，进度走标准错误。`status=draft` 表示生成了待人工回看的草稿，`selection=NEEDS_REVIEW` 说明上下文或覆盖范围需重点检查。退出码 0 表示生成或检查成功，1 表示没有找到可用片段，2 表示错误。遇到 `OUTPUT_CONFLICT` 请先保留已有文件。工具不在 PATH 时可以指定 `LIVECUT_FFPROBE_PATH` 和 `LIVECUT_FFMPEG_PATH`。

<a id="render-local"></a>

## 在本机导出网页改好的版本

适合成片超过 10 分钟、浏览器不支持编码或需要按原分辨率导出时使用。无需密钥。先按[准备步骤](#先做一次免费检查)下载项目并装好 FFmpeg，在项目根目录打开终端。把原始视频和**本次下载的 JSON** 放在一起，按实际文件名替换下方示例。

```sh
uv run --locked --no-dev python -m livecut render-draft "lecture.mp4" "livecut-browser-draft.json" --check
uv run --locked --no-dev python -m livecut render-draft "lecture.mp4" "livecut-browser-draft.json" --out "finished"
```

- 第一条核对原片 SHA-256、时长、选段数和音轨，不编码。第二条生成 `finished/cut.mp4`。有对应字幕时还会写出 `finished/cut.srt`，不烧字。字幕显示开关只控制网页预览。已有输出目录会保留，重新导出请换新目录。
- 以保存时的编辑模式为准。手动区间会保留停顿，字幕模式只保留已选字幕。相邻或重叠的区间合并，最多 12 个独立区间。更多区间可以下载 OTIO 交给剪辑软件。
- 输入须为 H.264 MP4，可附带一条 AAC 音轨。关闭「保留音频」会导出静音成片。输出按视频帧和音频采样取整，可能与草稿的毫秒数略有差异。草稿里的初稿提示仍然保留，导出不改变工作台中的审批状态。

<a id="english"></a>

## Rough cut from a brief

Already using an assistant with terminal access? [Use it to inspect cues and create a draft](assistant-cut.md#english) without configuring a second provider.

<a id="demo-en"></a>

### Export a sample with no API key

Install [uv](https://docs.astral.sh/uv/) and FFmpeg including ffprobe. Run the first command from an empty directory. Try the second to make a different cut.

```sh
uvx --from https://github.com/Lshiii/LiveCut-AI/archive/refs/heads/main.zip python -I -m livecut demo
uvx --from https://github.com/Lshiii/LiveCut-AI/archive/refs/heads/main.zip python -I -m livecut demo --pick 4-5 --out short
```

The preset keeps cues 2, 4 and 5 (16 seconds). The second example keeps just cues 4 and 5 (11.5 seconds). Both use silent media, create a new directory and make zero model calls.

- Play `livecut-demo/cut.mp4` with `cut.srt`. To adjust the join at 4.5 seconds, drop the original **lesson.mp4** and **livecut-browser-draft.json** together into the [browser editor](https://lshiii.github.io/LiveCut-AI/local.html?lang=en) and click **Preview cut**. See `lesson.srt` for source cue numbers.
- The first run downloads the main branch archive and dependencies. Add `--refresh-package livecut-ai` after `uvx` to refresh a cached copy. For repeatability, use `uv run --locked --no-dev python -m livecut demo` from a checkout of your chosen commit.
- On Windows, if Python 3.14 is installed and approved, add `--python 3.14` after `uvx` to select it. You can also [try the last two cues online](https://lshiii.github.io/LiveCut-AI/local.html?lang=en&sample=lesson&keep=same-schema%2Cnew-schema).

### Cut with a model

Start with Git, [uv](https://docs.astral.sh/uv/) and FFmpeg including ffprobe. Run from the repository root with Python 3.11–3.14. The first uv run may download Python and dependencies. No Docker, Java or database required.

```sh
git clone --depth 1 https://github.com/Lshiii/LiveCut-AI.git
cd LiveCut-AI
uv run --locked --no-dev python -m livecut rough-cut frontend/preview/public/sample/lesson.mp4 --brief "Explain when to reuse a stale cache value and how to handle a schema change in at most 20 seconds" --check
```

Expect `checked`, five captions and zero model calls. To try editing without a model, drop [lesson.mp4](../frontend/preview/public/sample/lesson.mp4) and the [synthetic test draft](../fixtures/rough-cut-draft.synthetic.json) together in the [browser editor](https://lshiii.github.io/LiveCut-AI/local.html?lang=en). The 25-second slide video is silent.

Use `--check` to verify `requested_limit_ms` first. The planner recognizes phrases such as `make a 90-second recap` or `explain CSS in two minutes`. Reopening a run preserves its original planning rules. Use a new output directory for a new brief.

For a real cut, set environment variables in this terminal. The CLI does not read `.env.workbench`. Choose one provider that can return structured JSON.

- Set `DASHSCOPE_API_KEY` for the default native DashScope service and `qwen-plus`.
- For a hosted Chat Completions endpoint set `LIVECUT_TEXT_API_STYLE=openai`, `LIVECUT_TEXT_BASE_URL` to the provider's HTTPS base URL, `LIVECUT_TEXT_MODEL` and `LIVECUT_TEXT_API_KEY`.
- For an existing local server set `LIVECUT_TEXT_API_STYLE=local-openai`, `LIVECUT_TEXT_MODEL`, and `LIVECUT_TEXT_BASE_URL` to an explicit loopback URL such as `http://127.0.0.1:8089/v1`. This path sends no API key.

```sh
uv run --locked --no-dev python -m livecut rough-cut frontend/preview/public/sample/lesson.mp4 --brief "Make one clip under 20 seconds explaining when a stale cache value is safe to reuse and what to do if its schema version changed. Keep the complete explanation." --preview
```

Use your H.264 MP4 with optional AAC and a matching UTF-8 SRT. The default is the same basename. Pass `--subtitles captions.srt` for a different name. Use up to 10,000 ordered, non-overlapping cues within the source duration, at most 1 MiB including normalization. If needed, [transcribe locally](#speech-en) or [use the browser](quickstart.en.md#local-subtitles).

Drop the **original video** and **livecut-draft/livecut-browser-draft.json** in the [editor](https://lshiii.github.io/LiveCut-AI/local.html?lang=en). Expand the initial review note, preview the joins, adjust ranges and save your edits. The editor checks the original file locally. Download MP4 (up to 10 minutes on supported devices), OTIO or retimed captions. The CLI's `draft.srt` and optional `preview.mp4` represent the initial cut before your edits.

Under **Check joins**, select a pair and **Play join** to hear up to three seconds on each side. An asterisk marks a transition word or a start inside a caption. Where available, **See previous lines** and **Hear with context** let you compare the missing passage without changing the cut. Review the proposed length first. In **By time** mode, **Add context** moves the in point. You can undo the last addition before your next edit.

For cuts over three minutes the local editor encodes in chunks, up to 512 MiB. Save the draft first and keep the tab open. Memory usage depends on the browser, device and source. The online CS50 demo and local topic picker still cap their automatic selections at three minutes. You can extend the cut manually in the local editor.

When requesting a rule and demonstration, say explicitly if you need every navigation step. The planner can time two passages together and flag numeric thresholds for review. If a cap is too tight, check the draft or diagnostic before trying a new brief. Reuse local subtitles to avoid transcription costs. A fresh run can make new text requests.

<a id="speech-en"></a>

### Starting with just a video

Use a zero-based H.264 MP4 with AAC audio up to 150 minutes. Install FFmpeg and ffprobe. These first two commands use no text service and no cloud ASR. The first only checks readiness. uv may install dependencies.

```sh
uv run --locked --no-dev --extra speech python -m livecut captions "lecture.mp4" --check
uv run --locked --no-dev --extra speech python -m livecut captions "lecture.mp4" --download-model
```

- Look for `runtime_ready` and `ffmpeg_ready`. On first use `model_ready` may be false. On Windows see [interpreter selection](#windows-install) if native extensions fail to load.
- The optional first download (~156 MiB) verifies the archive and both files by SHA-256. Default cache is `~/.cache/livecut-ai/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17`. For offline setup, extract [that release](https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17.tar.bz2) elsewhere and use `--model-dir` pointing at the folder with `model.int8.onnx` and `tokens.txt`. Allow space for the weights and a temporary 16 kHz audio file.
- Add `--language` for `zh`, `en`, `ja`, `ko` or `yue` if auto detection struggles. Rerun the same command after interruption. The audio is decoded again, then recognition resumes from the last saved window (typically 10–20 seconds, including silence). Keep `.livecut-asr.json` private. Use a fresh `--out` if the source or settings change.
- Copy `livecut-transcript/source.srt` before editing it. Pass it as `--subtitles livecut-transcript/source.srt` to try different briefs with fresh output directories. Check names, mixed languages, numbers and cuts against the recording. The recognizer uses Alibaba Group FunAudioLLM / FunASR's [SenseVoiceSmall](https://huggingface.co/FunAudioLLM/SenseVoiceSmall) via [sherpa-onnx int8](https://k2-fsa.github.io/sherpa/onnx/sense-voice/pretrained.html). Weights are separate and subject to the [model license](https://github.com/QwenAudio/SenseVoice/blob/995f3f014d60436dd3f0272b1cad4daa6a46d35c/MODEL_LICENSE.md).

For a single command, configure a text model and run the following directly. It saves `draft/transcript/source.srt` locally before sending the brief and relevant text to the configured planner. Reuse those captions even if planning fails.

```sh
uv run --locked --no-dev --extra speech python -m livecut rough-cut "lecture.mp4" --transcribe --download-model --brief "Explain both test conditions and show the result in under two minutes" --out draft --preview
```

<a id="windows-install"></a>

### Windows interpreter selection

The repository defaults to Python 3.11. If Windows reports error 4551, check which interpreter it blocked. If an approved Python 3.14 installation is available, use it in its own environment in PowerShell.

```powershell
$env:UV_PROJECT_ENVIRONMENT = '.venv314'
uv run --locked --python 3.14 --no-dev python -m livecut rough-cut frontend/preview/public/sample/lesson.mp4 --brief "Show when the cache is safe to reuse in under 20 seconds" --check
```

Keep `--python 3.14` on subsequent `uv run` commands in that session. If your device still restricts execution, use an approved development environment or the [browser editor](https://lshiii.github.io/LiveCut-AI/local.html?lang=en).

<a id="render-draft"></a>

### Render a saved browser edit

Use the **latest downloaded draft** and the **original MP4**. This works without model credentials or a server. Follow the setup at the [start of the English guide](#english). Run from the repository root, replacing both input paths.

```sh
uv run --locked --no-dev python -m livecut render-draft "lecture.mp4" "livecut-browser-draft.json" --check
uv run --locked --no-dev python -m livecut render-draft "lecture.mp4" "livecut-browser-draft.json" --out "finished"
```

The check verifies the source hash, clock and selection without creating files. The second command writes `finished/cut.mp4` and a separate `cut.srt` for overlapping captions. Choose a fresh output directory. The active selection mode, manual pauses and audio toggle carry over. The renderer accepts H.264 MP4 with optional AAC and up to 12 disjoint intervals after merging. Use OTIO for larger timelines. Encoded durations can vary slightly due to frame and sample boundaries.

Hosted models receive your brief and transcript excerpts, which can cover an entire short video. Media stays local. The default limit of two text calls includes format repair. You can choose `--max-calls 3` or `4` before starting. Keep the private `.livecut/` ledger and draft, which contain potentially sensitive text. Repeat the same command with the same files and flags to reuse a completed plan, optionally adding `--preview`. Check provider usage before restarting an uncertain call. A fresh `--out` creates a separately billed run.

Progress goes to stderr, one JSON report to stdout. Exit 0 means a successful check or draft, 1 means no selection, 2 means an error. A draft is unapproved. Always check transitions, especially when `selection` is `NEEDS_REVIEW`.
