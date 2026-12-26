# 让现有 AI 助手剪一条样片

[播放 56.85 秒实测样片](https://lshiii.github.io/LiveCut-AI/replay.html?lang=zh-CN&cut=5309760-5315590%2C5328340-5366460%2C5375800-5388700) · [直接看窗口变色](https://lshiii.github.io/LiveCut-AI/replay.html?lang=zh-CN&cut=5309760-5315590%2C5328340-5366460%2C5375800-5388700&at=43950) · [English](#english)

在能运行本机命令的助手里打开 LiveCut-AI 仓库，给它一条要求。助手看目录、搜字幕、补读上下文，按需要核对几帧，最后选出原句。LiveCut 把原句转成剪点，检查时长，生成可编辑的草稿和成片字幕。

**不用给 LiveCut 配模型密钥。** 助手本身的用量、权限和数据策略仍然适用。这些命令在本机处理视频，不向模型服务发请求。助手能看到它读取的命令输出和图片。只在允许分享这些素材时使用，草稿包含整份原字幕。

## 第一次试剪

准备 Git、[uv](https://docs.astral.sh/uv/) 和带 ffprobe 的 FFmpeg。首次运行 uv 可能联网下载 Python 和依赖。还没有代码时，先[下载仓库并检查环境](rough-cut-cli.md#先做一次免费检查)。Windows 如拦截下载的解释器，见[选择已有 Python](rough-cut-cli.md#windows-python)。

在项目根目录启动助手，把下面这段发给它。这里的 [SKILL.md](../skills/livecut/SKILL.md) 是项目内的用法说明，不需要全局安装。

> 请读 skills/livecut/SKILL.md，用 frontend/preview/public/sample/lesson.mp4 和同名 SRT，剪一条 12 秒以内的样片，讲清什么时候可以复用过期缓存，版本变了又该怎么办。给我草稿、字幕和可播放的 MP4。

内置素材是 25 秒的无声示例。第 4、5 句刚好讲了两个条件，合计 **11.5 秒**。想自己跑的话，先读字幕，把返回的 `source_id` 替换下面的 `HASH`。在项目目录运行，每次写入都请用新目录。

```sh
uv run --locked --no-dev python -m livecut inspect frontend/preview/public/sample/lesson.mp4
uv run --locked --no-dev python -m livecut assemble frontend/preview/public/sample/lesson.mp4 --source-id HASH --brief "缓存复用条件和版本变化" --max-seconds 12 --pick 4-5 --out livecut-draft
uv run --locked --no-dev python -m livecut render-draft frontend/preview/public/sample/lesson.mp4 livecut-draft/livecut-browser-draft.json --out livecut-render
```

打开 `livecut-render/cut.mp4`。把原片和 `livecut-draft/livecut-browser-draft.json` 一起拖入[本地编辑器](https://lshiii.github.io/LiveCut-AI/local.html?lang=zh-CN)，就能继续改。要保留自己的改动，下载新草稿，再用它执行 [render-draft](rough-cut-cli.md#render-local)。

## 换成自己的视频

- 没有字幕时，可用[本机 CPU 转写](rough-cut-cli.md#local-speech)。把 `--subtitles livecut-transcript/source.srt` 传给后续每一条 `inspect` 和 `assemble` 命令。
- 使用时间轴从零开始的 H.264 MP4，可含 AAC。旁边放同名 UTF-8 SRT，也能用 `--subtitles 文件名.srt` 指定。字幕需有序、不重叠、不超出片长，最多 10,000 条，规范化后不超过 1 MiB。缺字幕可使用[浏览器 Whisper](handbook.md#browser-whisper)。
- `inspect` 对短视频直接返回字幕。长视频先给最多 48 个段落的原文摘录和编号范围。`--query` 每次最多 3 个搜索词，各自做 BM25 检索。命中窗口带邻句，可能不连续。查不到时换用字幕里的近义说法，或按目录 `--read 40-75`。每页最多 60 句、8,000 个文本字符，按 `next_read` 续读。
- 需要看画面时，用 `inspect 原片.mp4 --source-id HASH --frames 42 63 --out livecut-frames`，每次最多 4 句。核对实际帧时间落在对应句内才输出 JPEG。静态截图无法证明连续动作，请播放样片核对。
- `assemble` 只接收按原片顺序、不重叠的 1–12 个 `--pick`。编号从 1 开始，按 SRT 块顺序计算。`--pick 4-7` 含首尾句和中间停顿，`--pick 4 --pick 7` 只留两句。时间上限可用 `--max-seconds` 指定，和要求中识别到的上限取较短者。加 `--check` 可只看结果和衔接处的上下文。
- `source_id` 绑定视频内容、片长和规范化字幕。换了原片或改过字幕时，重新检查并核对编号。超过时长会返回 `DURATION_EXCEEDED` 和超出的毫秒数，需重新选句。工具不会擅自删除条件。生成的草稿保留 `NEEDS_REVIEW`，需要你核对内容。

## 实测记录

使用 [CS50 Web 第一讲](https://cs50.harvard.edu/web/weeks/0/)的 360p 原片和 2,350 条官方英文字幕。这次由 Codex 在本地逐步操作，网页回放保存的剪点。要求如下。

> 用不超过 60 秒讲清网页缩窄为什么会从红色变成蓝色，保留 600 和 599 像素两个条件，再展示页面变化。

先搜 `media query background color` 和 `max width pixels`，再读第 1685–1721 句。首次检查连续的第 1690–1714 句，时长 **86.36 秒**，超了 **26.36 秒**。去掉语法铺垫和打开文件的过程，得到这三段。

| 字幕编号 | 原片区间 | 保留原因 |
| --- | --- | --- |
| 1690–1691 | 01:28:29.760–01:28:35.590 | 先说清屏幕宽度会改变颜色 |
| 1696–1704 | 01:28:48.340–01:29:26.460 | 保留 ≥600 px 为红色和 ≤599 px 为蓝色两个条件 |
| 1709–1712 | 01:29:35.800–01:29:48.700 | 演示缩窄窗口后页面变蓝 |

另取第 1709、1712 句各一帧，实际原片时间为 **01:29:38.042** 和 **01:29:47.417**。前者红底，后者蓝底。成片时间线 56.850 秒，FFmpeg 输出 56.875 秒，H.264 与 AAC 从零开始，全片解码通过。字幕沿用上游文本，可能有听写错误。这里没有测量模型选段准确率。

<a id="english"></a>

## Edit with your existing assistant

[Watch the 56.85-second cut](https://lshiii.github.io/LiveCut-AI/replay.html?lang=en&cut=5309760-5315590%2C5328340-5366460%2C5375800-5388700) · [Jump to the color change](https://lshiii.github.io/LiveCut-AI/replay.html?lang=en&cut=5309760-5315590%2C5328340-5366460%2C5375800-5388700&at=43950)

Open the checkout in an assistant that can run local commands. Install Git, [uv](https://docs.astral.sh/uv/), FFmpeg and ffprobe. Follow the [setup check](rough-cut-cli.md#english) if needed. The first run may fetch dependencies. Send this prompt to the assistant.

> Read skills/livecut/SKILL.md. Use frontend/preview/public/sample/lesson.mp4 and its matching SRT. In at most 12 seconds, explain when a stale value can be reused and what to do when the schema version changes. Give me an editable draft, captions and an MP4.

The included sample is silent. Cues 4–5 cover both conditions in 11.5 seconds. The [skill file](../skills/livecut/SKILL.md) contains the commands. No separate LiveCut provider key or server is required. The CLI operates locally. Your assistant sees any text or images it reads, and its own usage charges and data policies apply. Drafts contain the full transcript.

For your own H.264 MP4 with optional AAC, supply a matching UTF-8 SRT. [Local CPU transcription](rough-cut-cli.md#speech-en) or [browser Whisper](handbook.en.md#browser-whisper) can make one. Use `--subtitles livecut-transcript/source.srt` on every `inspect` and `assemble` command for CLI-generated captions. Use the returned cue IDs and source hash. Inspect a passage before selecting it, especially when search results skip lines. With `--check`, assembly reports the joins, total duration and any overrun without writing a file. Remove that flag to write a draft to a fresh directory. Drop the original video and JSON together in the [local editor](https://lshiii.github.io/LiveCut-AI/local.html?lang=en), or [render locally](rough-cut-cli.md#render-draft).

In the [CS50 example](https://cs50.harvard.edu/web/weeks/0/), Codex searched the official captions, read cues 1685–1721 and checked a continuous 86.36-second selection against a 60-second limit. It kept 1690–1691, 1696–1704 and 1709–1712. Two frames, from cues 1709 and 1712, show a red and then a blue page. The edit lasts 56.850 seconds. The local H.264/AAC export lasts 56.875 seconds and passed a complete decode. The online player replays saved ranges.
