# LiveCut AI

**用一句话把长视频剪成可以接着改的样片。** 给 Agent 一场课程、访谈或直播，告诉它想保留什么、要多长。它按原句选段，你回听接点、删改片段，最后导出有声 MP4、字幕或可交给剪辑师的 OTIO 时间线。

[**播放真实样片**](https://lshiii.github.io/LiveCut-AI/replay.html?lang=zh-CN&cut=4730610-4751050%2C4773860-4807910%2C4812280-4823690%2C7217360-7226210%2C7238090-7280330) · [剪自己的视频](https://lshiii.github.io/LiveCut-AI/local.html?lang=zh-CN) · [命令行](docs/rough-cut-cli.md) · [下载工作台](#本地启动) · [English](README.en.md)

> **示例要求**　用两分钟讲清嵌套列表的选择器和 Sass 成功提示，跳过 Bootstrap。

[![点图回放。CS50 原课 2 小时 3 分 31 秒，保留 3 段 CSS 与 2 段 Sass，共 1 分 56.990 秒。](docs/images/readme/quick-cut.svg)](https://lshiii.github.io/LiveCut-AI/replay.html?lang=zh-CN&cut=4730610-4751050%2C4773860-4807910%2C4812280-4823690%2C7217360-7226210%2C7238090-7280330)

**先听第 2、5 段的开头。** 这两个地方都从转折开始。点「从接点前 3 秒听」，觉得上下文不够，就把入点往前挪一点，再回听。整个过程可以在网页完成，无需注册或密钥。

这次用了 2,350 条现成英文字幕、2 次文本模型请求。模型最初选了 136.290 秒，程序按字幕边界收短到 **116.990 秒**，保留「待核对」提示。上方是简写，实测用了更完整的英文要求。[查看实际输入、原片时间和导出结果](docs/first-cut.md) · [对照较早的两段版](https://lshiii.github.io/LiveCut-AI/start.html#whole-course-cut)

想换个要求？[试剪「一分钟讲清 CSS 选择器」](https://lshiii.github.io/LiveCut-AI/replay.html?lang=zh-CN&try=selectors)。可以直接改这句话。网页按课程词表匹配英文字幕，试剪不调用模型。

## 从哪里开始

<a id="免模型密钥演示"></a><a id="在线试剪"></a><a id="browser-whisper"></a><a id="用自己的-ai-对话剪辑"></a>

| 手头有什么 | 第一步 | 能做什么 |
| --- | --- | --- |
| 想先试试 | [打开 25 秒无声例子](https://lshiii.github.io/LiveCut-AI/local.html?lang=zh-CN&sample=lesson&keep=same-schema%2Cnew-schema) | 已选好最后两句，点「预览成片」，再改剪点或导出 |
| 常用的 AI 对话 | [用 CS50 试剪](https://lshiii.github.io/LiveCut-AI/replay.html?lang=zh-CN&cut=5328150-5366140%2C5374540-5396200) | 点「从目录自己试剪」，选章节，再让 AI 读相关原句。只需[手动复制两轮消息](docs/handbook.md#用自己的-ai-对话剪辑)，无需 API 密钥 |
| 本机视频 | [打开浏览器编辑器](https://lshiii.github.io/LiveCut-AI/local.html?lang=zh-CN) | 拖入视频与字幕，或用[本机 Whisper](docs/handbook.md#browser-whisper) 转写。按词找片段、按句剪、导出成片 |
| 已有 Codex 等能运行命令的助手 | [复制一句提示试剪](docs/assistant-cut.md) | 助手读字幕、按需取帧、输出草稿。[看它怎么剪出 57 秒的网页变色演示](https://lshiii.github.io/LiveCut-AI/replay.html?lang=zh-CN&cut=5309760-5315590%2C5328340-5366460%2C5375800-5388700)，无需另配模型密钥 |
| MP4 和文本模型 | [命令行生成初稿](#一句要求生成初稿) | 不用启动数据库，直接得到可编辑的选段和成片字幕 |
| 视频链接或多次剪辑任务 | [本地工作台](#本地启动) | 链接导入、自动转写、Agent 粗剪、视频问答、画面核验、成片管理 |

浏览器编辑器在本机处理文件。课程回放从 CS50 官网取视频和字幕。选择云端模型时，相关文本、音频或选中的画面会发给所配置的服务，可能产生费用。草稿包含原片字幕，请留意分享范围。

## 一句要求生成初稿

<a id="用已有-srt-直接进入-ai-剪辑"></a><a id="local-subtitles"></a><a id="first-agent-cut"></a>

**先剪出一条 16 秒的样片。** 装好 [uv](https://docs.astral.sh/uv/) 和带 ffprobe 的 FFmpeg，在一个空目录里运行下面这行，直接从 GitHub 主分支取代码，无需 Git 或密钥。

```sh
uvx --from https://github.com/Lshiii/LiveCut-AI/archive/refs/heads/main.zip python -I -m livecut demo
```

打开 `livecut-demo/cut.mp4`，字幕在同名 SRT 里。用的是 25 秒无声教学素材和**预设剪点**。在命令末尾加 `--pick 4-5 --out short` 就只留最后两句，成片 11.5 秒。[继续改这条样片](docs/rough-cut-cli.md#demo)

**用 AI 剪自己的视频。** 安装 Git，先检查素材和环境，`--check` 不调用模型。

```sh
git clone --depth 1 https://github.com/Lshiii/LiveCut-AI.git
cd LiveCut-AI
uv run --locked --no-dev python -m livecut rough-cut frontend/preview/public/sample/lesson.mp4 --brief "讲清缓存复用的条件，控制在 20 秒内" --check
```

Windows 如果提示应用控制策略拦截，请选用[电脑上已获准的 Python](docs/rough-cut-cli.md#windows-python)。看到 `checked` 后，[选一个本地或云端文本模型](docs/rough-cut-cli.md#选择一个文本服务)。如果已有字幕，把 `lecture.mp4` 和 `lecture.srt` 放在一起。

```sh
uv run --locked --no-dev python -m livecut rough-cut "lecture.mp4" --brief "剪出两种方法各自的适用条件和对比实验，跳过开场，控制在两分钟内" --out draft --preview
```

**只有视频？** [看 59 秒样片](https://lshiii.github.io/LiveCut-AI/replay.html?lang=zh-CN&cut=5328150-5366140%2C5374540-5396200)，看完两个数字条件，再看缩小窗口时网页怎样变色。[查看转写与剪点记录](docs/first-cut.md#video-only)。

对你自己的原片运行下面这条命令。首次下载约 156 MiB 的[本机转写模型](docs/rough-cut-cli.md#local-speech)，之后在 CPU 上生成字幕，可中断续跑。选段仍会调用你配置的文本模型。

```sh
uv run --locked --no-dev --extra speech python -m livecut rough-cut "lecture.mp4" --transcribe --download-model --brief "保留实验的两个条件和结果，成片不超过两分钟" --out draft --preview
```

打开 `draft/preview.mp4` 看初剪。想改时，把**原片**和 `draft/livecut-browser-draft.json` 一起拖进[编辑器](https://lshiii.github.io/LiveCut-AI/local.html?lang=zh-CN)。保存修改后，可以[用 FFmpeg 在本机导出](docs/rough-cut-cli.md#render-local)，无需重新调用模型。

## 本地启动

<a id="用-docker-处理自己的视频"></a><a id="用-docker-启动"></a><a id="hosted-text-setup"></a><a id="test-text-model"></a><a id="hosted-text-local-whisper"></a>

[下载快速启动 ZIP](https://lshiii.github.io/LiveCut-AI/livecut-workbench-fast.zip) · [SHA-256](https://lshiii.github.io/LiveCut-AI/livecut-workbench-fast.sha256) · [Docker 详细步骤](docs/handbook.md#用-docker-处理自己的视频) · [免密钥演示](docs/handbook.md#用-docker-启动)

准备 Python 3.11+、Docker 和 Compose 2.17+，使用 Linux 容器。解压到新目录，首次运行需要联网。在解压目录打开终端，按系统选择一条命令。

| Windows PowerShell | macOS / Linux |
| --- | --- |
| `.\Start-Workbench.cmd --setup` | `python3 scripts/start-workbench.py --setup` |

打开[工作台](http://127.0.0.1:18181/)，上传视频，或粘贴[支持的 B 站、抖音、YouTube 公开单视频链接](docs/81-视频链接导入.md)。选「按要求粗剪」，写下要求，核对请求次数后点「生成粗剪草稿」。[一步步跟着剪](docs/workbench-guide.md) · [用样片试跑](docs/handbook.md#first-agent-cut) · [检查模型连接](docs/handbook.md#test-text-model)

<a id="在-docker-中使用本地-gguf-模型"></a><a id="docker-local-ocr"></a><a id="windows-桌面快捷方式"></a>

可选配置包括[本地 GGUF](docs/handbook.md#在-docker-中使用本地-gguf-模型)、[云端文本与本机转写](docs/handbook.md#hosted-text-local-whisper)、[OCR](docs/handbook.md#docker-local-ocr) 和 [Windows 启动说明](docs/handbook.md#windows-桌面快捷方式)。[固定预览版](https://github.com/Lshiii/LiveCut-AI/releases/tag/v0.1.0-preview.1)保留发布时的功能，本文按当前主分支编写。

## 技术实现

- **找到要剪的内容。** [快速粗剪](docs/37-按需求检索与剪辑方案.md#quick-cut)先在本机把整份转写整理成可检索的段落。模型拆解目标，程序找回原句和上下文，模型再选段。默认最多 2 次文本请求，包含重试。转写和可选的画面核验单独计算。
- **保留判断依据。** 时间码由程序从原句映射。选段超时、可能漏条件、开头接不上时，回到原片核对。[看看字幕没说出颜色时怎样查画面](https://lshiii.github.io/LiveCut-AI/start.html#focused-vision)。
- **把决定留到导出前。** Java 管理任务、预算和确认，Python Worker 负责检索、推理与媒体处理。长任务有超时和恢复记录。可以只拿时间线，也可以确认后生成成片。[架构和运行细节](docs/handbook.md#技术实现) · [离线评测与失败样例](docs/85-剪辑候选离线对照评测.md)

## 常见问题与能力边界

- 网页支持本机匹配和手动粘贴 AI 回复。想让模型自动选段，请用 CLI 或工作台。
- 本地编辑器在浏览器内导出 MP4 最长 10 分钟，取决于本机编解码能力。更长的编辑可用 [render-draft](docs/rough-cut-cli.md#render-local) 或 OTIO。
- 字幕错误、远距离铺垫和画面外信息可能影响选段。实际用自己的片子试过，欢迎[带着要求和漏剪的时间点反馈](https://github.com/Lshiii/LiveCut-AI/issues/new/choose)。请勿上传敏感素材或密钥。

<a id="图文使用指南"></a>

[完整手册](docs/handbook.md) · [图文指南](docs/workbench-guide.md) · [更多常见问题](docs/handbook.md#常见问题与能力边界) · [开发与测试](CONTRIBUTING.md) · [贡献一个可复现的剪辑案例](CONTRIBUTING.md#browser-demo)
