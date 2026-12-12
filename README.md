# LiveCut AI

**用一句话从长视频找片段，沿原句核对剪辑理由，再导出成片。**

[**免安装试剪两小时课程**](https://lshiii.github.io/LiveCut-AI/replay.html?lang=zh-CN) · [无字幕视频也能剪](https://lshiii.github.io/LiveCut-AI/local.html?lang=zh-CN) · [用 AI 粗剪自己的视频](https://lshiii.github.io/LiveCut-AI/start.html#own-video-ai) · [下载当前工作台](https://lshiii.github.io/LiveCut-AI/livecut-workbench-fast.zip) · [English](README.en.md)

**从两小时里挑两个主题。** 打开 [CS50 课程](https://lshiii.github.io/LiveCut-AI/replay.html?lang=zh-CN)，点 **按主题试剪这堂课 → 试试两个主题**。浏览器会从 2,350 条英文字幕中找出嵌套列表和 Sass 继承的介绍。回看命中原句，按句调整首尾，再应用或导出。无需密钥，也可以[试剪 25 秒样片](https://lshiii.github.io/LiveCut-AI/local.html?lang=zh-CN&sample=lesson&chat=1)。

**[改两处错字，找回 11.5 秒](https://lshiii.github.io/LiveCut-AI/local.html?lang=zh-CN&sample=lesson&proof=1)**。点 **板本 · 2 处 → 应用所选替换 → 应用到时间线**。无声样片故意写错了两处「版本」，无需下载模型。

**找回被剪掉的条件**。在 [25 秒样片](https://lshiii.github.io/LiveCut-AI/?lang=zh-CN&case=short) 里点 **00:13.500** 回看原片，选择「保留这条原句」。成片会从 **9 秒**变为 **14 秒**。

[![在浏览器回看原句，将漏掉的条件加入剪辑，再下载 14 秒 MP4](docs/images/readme/browser-demo-zh.gif)](https://lshiii.github.io/LiveCut-AI/?lang=zh-CN&case=short)

**[看 55 秒成片，为什么蓝色规则写在后面，Hello 仍是红色？](https://lshiii.github.io/LiveCut-AI/replay.html?lang=zh-CN&cut=4518980-4524510%2C4533930-4548320%2C4553270-4561670%2C4570580-4597380)** 在两小时的 CS50 课程中，用 `ID is Foo` 和 `flip these around` 把 2,350 条字幕缩小到 57 条。Codex 只读到英文要求和这 57 条字幕，选出 4 段，共 **55.120 秒**。网页回放这次的剪点。也可以[用自己的 AI 选段](#用自己的-ai-对话剪辑)。

**工作台自动粗剪。** 用一句无时间戳的要求，从 **2 小时 3 分钟**的 CS50 课程里找出嵌套列表选择器和 Sass 成功提示的完整讲解。实测复用官方字幕和已有章节，发出 **两次文本模型请求**，确认后导出 **113.917 秒** MP4。

**对比两个剪法。** [回放实测选段（113.860 秒）](https://lshiii.github.io/LiveCut-AI/replay.html?lang=zh-CN) · [看手动精简版（41.560 秒）](https://lshiii.github.io/LiveCut-AI/replay.html?lang=zh-CN&cut=4807910-4823690%2C7245950-7271730)。在网页修改入点和出点，点 **应用剪点** → **分享当前剪辑**，对方打开链接就能回放已应用的选段。也可直接导出有声 MP4 或 OTIO。浏览器按需读取官方原片，无需安装或密钥。 [选择本机原片编辑](https://lshiii.github.io/LiveCut-AI/local.html?lang=zh-CN&timeline=cs50) · [实测与复跑步骤](docs/37-按需求检索与剪辑方案.md#whole-course-bridge-run)

**试试字幕里找不到的字。** 搜索样片画面的 `Version gate`，回到 **00:17.500** 核对，再只保留这一段，生成 **5 秒** MP4。示例使用样片上预先提取的 OCR 文字，搜索和导出都在浏览器内完成。[打开画面文字搜索](https://lshiii.github.io/LiveCut-AI/?lang=zh-CN&mode=screen)

在线试剪使用同一份 25 秒合成课程，可打开预设候选，也可回放 DeepSeek Flash 实测选出的 **11.500 秒**区间。回放会载入那次选中的两句。原片定位、改剪和 MP4 导出在浏览器中执行，无需发起新的模型请求。 [回放 Agent 实测结果](https://lshiii.github.io/LiveCut-AI/?lang=zh-CN&case=agent)

| 你想试什么 | 从这里开始 |
| --- | --- |
| 自己的视频没有字幕 | [打开本机剪辑](https://lshiii.github.io/LiveCut-AI/local.html?lang=zh-CN)，用 Whisper 试转一段，点时间码回听改字，再按主题找片段。音视频留在本机。 [操作步骤](#browser-whisper) |
| 看完整的复核与导出流程 | 用 Docker 打开示例工作台，复核预置的候选并生成独立 MP4。 [启动 Docker 演示](#用-docker-启动) |
| 用一句话粗剪自己的长视频 | 在完整工作台配置文本模型，上传 MP4 后使用配套字幕或本地 Whisper。 [试跑 Agent](#first-agent-cut) · [下载快速启动 ZIP](https://lshiii.github.io/LiveCut-AI/livecut-workbench-fast.zip) · [启动和配置](#用-docker-处理自己的视频) · [无字幕视频](#hosted-text-local-whisper) |

| 你想做的事 | 工作台怎么帮你 |
| --- | --- |
| 从访谈剪出一段完整回答 | 点击候选引用核对前提和结论，逐句保留或删除，试听相邻两段的衔接 |
| 找回课程里提到的一张图或一句话 | 搜索原句，或在视频问答里按需查看画面，再按时间回看和剪辑 |
| 把粗剪交给剪辑师 | 下载 MP4 和字幕，或用 OTIO 把保留区间、原片位置和剪点交给支持该格式的编辑器 |

## 真实样例与实现

用一段 **73.470 秒、无字幕的 CS50 有声视频**跑通工作台内的免云端密钥粗剪。Worker 内的 Whisper 生成 22 条时间戳转写，云端 ASR 请求为 0。CPU 上的 Qwen3-4B 执行 2 次章节请求和 2 次粗剪请求，保留表单字段名如何对应提交值及全名字段示例，跳过占位提示和提交按钮讲解。确认后导出 **26.750 秒有声 MP4**，音视频完整解码通过。 [本地模型启动步骤](https://lshiii.github.io/LiveCut-AI/start.html#local-whisper-setup) · [真实验收与产物摘要](https://github.com/Lshiii/LiveCut-AI/actions/runs/48748326409) · [课程来源](https://cs50.harvard.edu/web/weeks/0/)

**本地转写断点续跑。** 用 CS50 语音和静音拼成一条 **16 分 13 秒**的双段测试视频。第一段写入检查点后强制停止 Worker，重启后复用原有 22 条转写，只处理第二段。合并后有 42 条时间戳转写，云端 ASR 和文本模型请求均为 0。 [真实 Whisper 重启测试](https://github.com/Lshiii/LiveCut-AI/actions/runs/48763470285)

在一条 **2 小时 3 分钟**的 CS50 课程中，转写检索没能在指定时段给出候选。程序沿原句时间补出短段，Agent 用两次文本请求和**一次视觉请求**，根据两张截图核对网页由红变蓝。人工确认后导出 **6.250 秒**样片。 [核对两张原片截图](https://lshiii.github.io/LiveCut-AI/start.html#focused-vision) · [免密钥复现取帧和导出](docs/87-按需视觉粗剪公开复现.md#local-verification) · [双候选画面对照](https://lshiii.github.io/LiveCut-AI/start.html#visual-comparison)

在 **47 分钟带货直播回放**里，输入一句不含时间戳的要求，Agent 用两次文本模型请求选出鱼柳和玉米油的讲解。成片 **37.7 秒**，保留两种商品的名称和用途，在报价和算账口播前结束。 [回看原片区间](https://lshiii.github.io/LiveCut-AI/start.html#commerce-replay) · [直播粗剪实测](docs/85-剪辑候选离线对照评测.md#commerce-replay-evaluation)

在 **59 分 13 秒**的 Qwen3-Embedding 课程中，人工从 7 句候选中删去两句。两个保留区间计划长 77.273 秒，实测 MP4 长 77.281 秒。[真实课程走查](docs/83-逐句粗剪与可编辑时间线.md) · [逐句剪辑的操作截图](#paper-edit)

项目提供[双模型剪辑核对流程](docs/84-多模型剪辑核对.md)和[离线评测](docs/85-剪辑候选离线对照评测.md)。评测可复跑必留原句覆盖、排除项命中和人工核对量。Java 负责阶段领取、租约、资源容量和模型预算，Python Worker 处理转写、检索及 FFmpeg 导出。[调度实现](docs/86-容量感知阶段领取.md) · [技术实现](#技术实现)

支持 YouTube、Bilibili 和抖音公开单条链接。Bilibili 和抖音已有真实导入走查，实际可用性取决于站点与网络。YouTube 链接附带一条可确认的公开创作者字幕时，可直接选用它来创建分析。分析围绕单条视频，也支持语音转写、本地 OCR 或按需视觉证据。 [链接导入与实测](docs/81-视频链接导入.md) · [能力边界](#常见问题与能力边界)

工作台界面打磨参考了 Damir Sokolovsky 的 [unslop](https://github.com/heydamir/unslop)（CC BY 4.0）。

新纯文本问答默认按问题分项核对并补取有界相邻原句；回答引用剪辑也扩大了锚点前后的解释范围。旧任务和未决提交保持原版本，仍需核对候选后确认导出。版本、预算与真实复测边界见[问答覆盖与锚点上下文补全](docs/82-问答覆盖与锚点上下文补全.md)。

| 输入 | 可以得到什么 |
| --- | --- |
| 本地 MP4 视频 | 带标题、摘要、关键词与时间范围的话题章节 |
| 记得的视频关键词或时间 | 解析后直接搜索原始转写，查看前后文、回看视频并复制带时间的原句 |
| 明确选定的起止原句 | 包含中间全部音画的连续人工片段，保存并确认后生成一个独立 MP4 |
| 围绕视频的问题 | 区分视频依据、通用知识和证据不足的回答，可回看的原句与截图，以及文字笔记和含图 ZIP |
| 自然语言剪辑要求，或回答中选定的原句 | 待人工核对的单目标或多目标剪辑方案 |
| 已生成的同批成片 | 逐片 MP4，或明确选择已完成项下载仅 MP4 ZIP，无需确认字幕 |
| 已确认的剪辑方案和字幕 | 独立 MP4、SRT / VTT / TXT / JSON、带字幕 MP4、原成片与字幕 ZIP |

确认后可在 **人工精剪** 中拖动入点、出点并试听衔接，直接导出套用当前剪点的 MP4，或下载 OTIO 交给支持该格式的剪辑器。已确认的粗剪方案支持独立 MP4、画幅设置、字幕校对与烧录、批量下载。

截图取自实际运行的开发样例，输入框与本机草稿用于演示填写方式。仓库不附带这些视频、转写或模型响应。按照[本地启动](#本地启动)打开工作台后，上传 MP4 或导入一条公开视频链接即可开始。

```mermaid
flowchart LR
    A[上传 MP4] --> B[语音转写与话题解析]
    L[粘贴公开视频链接] --> R[下载、格式校验与选用视频]
    R --> B
    B --> C[按话题选择章节]
    B --> S[原句搜索 / 时间回看 / 复制引用]
    S --> M[明确起止原句 / 独立人工方案]
    B --> D["与视频对话<br/>选择回答原句"]
    D --> N[文字笔记 / 含图 ZIP]
    B --> E[描述剪辑要求]
    C --> F[回看、调整与确认]
    D --> F
    E --> P[逐句粗剪 / 按目标时长提议]
    P --> F
    M --> F
    F --> G[独立 MP4]
    F --> T[可继续编辑的 OTIO 时间线]
    G --> K[所选 MP4 ZIP]
    G --> H[字幕校对与确认]
    H --> I[字幕文件 / 素材 ZIP]
    H --> J[带字幕 MP4]
```

## 从哪里开始

首次打开可将 MP4 拖入中央区域，也可点 **从链接导入**。从素材库选中已解析的视频后，点 **生成一条粗剪** 进入整片剪辑，或点 **按需求找片段** 查找独立候选。也可以点 **按原句选片段** 自己圈选范围。点击监看器的时间码，输入 `12:30.125` 并回车可精确定位。在素材页和剪辑要求间切换会记住当前素材的位置。

导入视频后，可在素材设置里展开 **分析并预约粗剪**，填入剪辑要求和粗剪请求上限，一次创建分析和预约。已在分析的视频也可从 **任务详情** 预约。收到保存确认后可以关闭网页。工作台和执行器继续运行时，分析完成便会开始粗剪。回来后在素材库选中原视频，从 **粗剪预约** 查看原任务进度或打开对应的候选，核对片段再导出。 [粗剪预约与恢复](docs/37-按需求检索与剪辑方案.md#deferred-rough-cut)

| 你想做什么 | 使用入口 | 指南 |
| --- | --- | --- |
| 已有本地视频或公开视频链接 | **上传视频 / 链接导入** | [选择视频并创建分析](#1-选择视频并创建分析) |
| 先看整段视频讲了哪些内容 | **话题切分**：选择、编辑、拆分或补充章节 | [按章节剪辑](#2-按章节浏览与剪辑) |
| 记得某个词，想直接回到那句话 | **原句搜索**：文字 / 时间搜索、分页、前后文和复制引用 | [搜索与回看原句](#原句搜索直接找词与时间) |
| 已选好起止原句，直接保留这一段 | **按原句选片段 → 起句 / 止句 → 核对所选片段** | [按原句人工剪辑](#manual-asr-clips) |
| 先提问，再追到具体位置 | **视频对话**：回答引用回看、选择原句送去剪辑 | [问视频与按引用剪辑](#3-向视频提问并按回答原句剪辑) |
| 把有用的问答保存为资料 | 回答下的 **学习笔记**：复制文字或下载含图 ZIP | [保存问答笔记](#保存本轮学习笔记) |
| 已经知道自己想剪什么 | **按需剪辑**：输入要求，获取候选和排除依据 | [按需求找片段](#4-用自然语言找片段) |
| 粗剪后想精调接缝 | **核对方案 → 人工精剪**，沿底部成片时间线选段，调整入点、出点并试听 | [逐句粗剪与剪点试听](#paper-edit) |
| 修正成片字幕并交付 | 成片上的 **校对字幕** | [字幕与成片交付](#8-校对字幕并确认版本) |
| 换设备前保留未完成编辑 | **下载当前草稿 / 导入备份文件** | [历史与草稿恢复](#history-and-drafts) |
| 一次下载多个已完成视频 | 成片区的 **仅 MP4 ZIP** | [选择成片并下载](#7-查看和下载生成的-mp4) |
| 任务等待或失败 | **任务详情**与执行器状态 | [进度与恢复](#task-status-and-recovery) |

## 免模型密钥演示

### 在线试剪

**生成 MP4** 需要浏览器支持 H.264 编码。可在页首点 **分享链接**，也可在发起下载后点 **分享这个试剪**。链接包含保留原句、候选和语言，别人打开后能继续修改同一份剪辑。浏览器不允许复制时，可从按钮旁的输入框手动复制。[开始在线试剪](https://lshiii.github.io/LiveCut-AI/?lang=zh-CN&case=short) · [直接打开 14 秒版本](https://lshiii.github.io/LiveCut-AI/?lang=zh-CN&case=short&keep=stale-while-refresh%2Cbackground%2Csame-schema)

想继续精剪，可以点 **下载时间线 ZIP**。把包内的 `livecut-demo.otio` 和原片 `lesson.mp4` 解压到同一文件夹，在支持 OpenTimelineIO 的剪辑器中打开时间线。如需重新链接素材，选择同一目录里的 `lesson.mp4`。

### 在浏览器剪自己的视频

点 **选择视频和字幕**，或拖入浏览器能播放的 MP4、MOV 或 WebM，可同时添加配套的 SRT 或 WebVTT。有字幕可以按句选段。在 **按时间** 模式用播放位置设入点、出点，也可以直接输入时间码。点击 **添加区间**，就能沿成片时间轴预览多个保留片段。选段按原片顺序拼接，重叠或相邻的部分会合并。素材在本机处理。 [打开本机剪辑](https://lshiii.github.io/LiveCut-AI/local.html?lang=zh-CN)

<a id="browser-whisper"></a>
**没有字幕时，先转写原声**

1. 只选有声视频，点 **本机转写**。首次使用按提示下载 Whisper Base（约 57 MiB），再点 **选择模型文件** 打开 `ggml-base-q5_1.bin`。无需 Docker 或 API 密钥。
2. 选原声语言和时间范围。长视频建议先试转一段，点时间码回听，核对人名、价格和分段处的原话。直接改字，清空一行可跳过该句。满意后点 **继续转写**。
3. 点 **下载原片 SRT** 备份，再点 **使用这些字幕 → 开始粗剪**。导出的成片字幕会按新时间线重新计时。

浏览器用 CPU 按段处理，每段最多 30 秒，可能比播放更慢。中途停止或失败后，留在当前页可以从未完成段继续。刷新或换片会清空这次进度。单次范围最多 150 分钟，字幕最多 3,000 条、1 MiB。建议使用能解码原片音轨的桌面浏览器。[离线准备和模型校验](frontend/preview/README.md)

**按主题粗剪**

点 **开始粗剪**，每行填一个字幕里出现过的主题，最多 5 个，设定 1–180 秒的总上限，再点 **生成粗剪**。例如把「鱼排」和「玉米油」分两行写。浏览器按主题平分时长，按原片顺序合并重复区间，不调用模型。每个主题最多给出 3 个备选。未命中的词会单独标出，在本机剪辑页，点同音词或英文拼写建议可以回听原句，逐条勾选要改的字幕。搜价格时会核对完整数字和指定的单位，找不到时可筛选含数字的字幕。

**校对原片字幕** 支持单句修改和批量替换。确认后会按原主题和时长重新选段，保留时间线上的剪点。最近 5 次改字可在本页撤销。离开前下载原片 SRT 或保存草稿。[匹配规则与限制](frontend/preview/README.md#proof)

点 **查看字幕与调整剪点**，可以按句补上下文、去掉首尾闲聊。调整不能删掉命中原句、覆盖相邻片段或超过总上限。点 **应用到时间线** 后可以撤销。字幕匹配可能漏掉同义词，也不能可靠理解「跳过抽奖」等排除要求。复杂条件可以用下面的对话剪辑。

#### 用自己的 AI 对话剪辑

1. 打开视频和配套字幕，点 **开始粗剪**，描述想保留的内容并设置时长上限。字幕很长时可填 1–5 个关键词，每行一个，包含命中句前后约 30 秒的上下文。换题时记得修改或清空关键词。
2. 点 **生成 AI 提示词**，检查字幕范围，再复制到 AI 对话或下载 TXT。网页不会自动上传视频和字幕。主动发给外部 AI 时，对方会收到要求和提示词内的字幕。
3. 将 AI 输出的 JSON 贴回，点 **核对选段**，逐段回看再应用。最多保留 12 段，合计不超过 180 秒。旧提示词的回复、跨过省略字幕的选段、重叠或超时的区间都会被拒绝。
4. 应用后可以撤销，也可继续微调入点和出点，再导出 MP4、SRT 或 OTIO。需要后台转写或直接调用文本模型时，请使用[完整工作台](#用-docker-处理自己的视频)。

点击监看器下的原片时间码，输入 `1:29:35.800` 这样的时间后点 **跳转** 或按 Enter，再用 **−1 秒**、**+1 秒** 微调播放位置并设剪点。回看原片或点击字幕时，成片预览仍保留自己的位置。首次点 **预览成片** 会从第一个保留区间开始，要从中间回看可以直接拖动成片时间轴。

有字幕时，可以添加 UTF-8 SRT 或 WebVTT（最多 1 MiB），在 **按字幕** 模式下搜索原句。点 **看上下文**，在首句点 **从这里选**，翻到末句点 **选到这里**。核对新增句数和成片时长后，点 **保留这些字幕**。两个端点之间未命中搜索词的字幕也会保留。

点 **按时间微调**，就能把当前成片的保留区间复制到时间模式，直接调整每段入点和出点。已有时间选段时，确认后才会替换。切回 **按字幕** 可继续编辑原先勾选的句子。按时间导出的成片 SRT 会包含与保留区间相交的字幕。

读取替换文件失败时，当前原片和剪辑保留。成功换原片后，重新选择与新视频对应的字幕。

要下次继续，点击 **下载草稿**，也可在 MP4 下载提示下点击 **保存剪辑草稿**。把 JSON 和原片一起保留。下次打开编辑器，选择原片和草稿，再点 **恢复草稿**。草稿包含两种模式的选段、已导入的字幕文本、播放位置与音频选项。浏览器会核对原片的完整 SHA-256，同一份原片改名后也能恢复。

需要断网使用时，先联网打开本机剪辑，在页面底部点击 **准备离线使用**。看到就绪提示后，可以关闭页面，断网时在同一浏览器重新打开这个地址，再选择原片和草稿。

点击 **生成 MP4**，可以在支持 H.264 编码的浏览器内导出最长 3 分钟的成片。保留原声需要浏览器支持 AAC 编码，也可以取消勾选 **保留音频**。**下载成片 SRT** 会把保留区间内的字幕裁切并换算到成片时间轴。

要接着剪完整工作台或浏览器导出的时间线，在本机剪辑页点 **打开 OTIO**，选择 LiveCut 导出的单原片时间线和对应原片。核对区间、时长和音轨后，点 **应用时间线**。原片摘要存在时会计算 SHA-256，改名后的同一份原片也能通过。仅带名称和时长的 OTIO 按这两项核对。已有时间选段时，页面会明确提示替换。

导入后可以继续改剪点，导出 MP4 或新 OTIO。需要字幕时，选择和原片时间一致的 SRT 或 WebVTT。也可以把 OTIO 和原片放在同一目录，交给支持 OpenTimelineIO 的剪辑器。 [打开本机剪辑](https://lshiii.github.io/LiveCut-AI/local.html?lang=zh-CN) · [启动完整工作台](#本地启动)

### 用 Docker 启动

启动带 Compose 的 **Docker**，使用 Linux 容器引擎。

#### 从工作台 ZIP 启动免密钥演示

解压当前的快速启动或源码构建 ZIP，在解压目录运行下面的命令。需要 Python 3.11+，首次启动需要联网。演示会打开本机 `127.0.0.1:18180`，使用合成素材和预置候选。复核、确认后可通过 FFmpeg 生成并下载独立 MP4。 [快速启动 ZIP](https://lshiii.github.io/LiveCut-AI/livecut-workbench-fast.zip) · [源码构建 ZIP](https://lshiii.github.io/LiveCut-AI/livecut-workbench.zip)

| 系统 | 启动演示 | 停止演示 |
| --- | --- | --- |
| Windows PowerShell | `.\Start-Workbench.cmd --demo` | `.\Start-Workbench.cmd --stop-demo` |
| macOS 或 Linux | `python3 scripts/start-workbench.py --demo` | `python3 scripts/start-workbench.py --stop-demo` |

演示使用独立的临时存储，`--stop-demo` 只停止这个演示。想保留成片时，停止前请先下载 MP4。需要用真实文本模型分析样片或自己的视频时，启动完整工作台。 [配置模型并启动工作台](#用-docker-处理自己的视频)

#### 下载免登录启动文件

下载 [docker-demo.compose.json](https://lshiii.github.io/LiveCut-AI/docker-demo.compose.json)，在文件所在目录执行。首次启动时 Docker 从固定的公开源码提交构建演示镜像，并拉取所需依赖。

```sh
docker compose -f docker-demo.compose.json up --build --wait
```

启动后打开工作台，在素材库选择「演示素材-缓存课程.mp4」。停止后可以用 `docker compose -f docker-demo.compose.json down` 移除演示容器和网络。 [打开工作台](http://127.0.0.1:18180/)

#### 下载 Linux x64 预制包

登录 GitHub，打开 [Docker 演示下载](https://github.com/Lshiii/LiveCut-AI/actions/workflows/demo-download.yml)，从一次成功运行的 **Summary** 页面下载 `livecut-docker-demo-linux-amd64`。制品保留 14 天。

预制包适用于 Linux/amd64 容器引擎，包括 Windows x64 上使用 Linux 容器模式的 Docker Desktop，以及 x64 Linux 上的 Docker。Windows 解压后，在含有 `compose.json` 的目录用 PowerShell 运行 `.\Start-Demo.ps1`，即可加载镜像并自动打开试剪任务。也可在解压目录直接运行以下 Docker 命令。

```sh
docker image load -i livecut-demo-image.tar.gz
docker compose -f compose.json up --no-build
```

如果本机缺少指定的 MySQL 镜像，Docker 会在首次启动时联网拉取。

#### 从源码构建

也可以从源码构建当前版本。安装 Git 后执行以下命令。首次构建会下载依赖。

```sh
git clone https://github.com/Lshiii/LiveCut-AI.git
cd LiveCut-AI
docker compose -f infra/compose.demo.yml up --build
```

#### 打开并停止演示

终端打印「Open the demo」后，打开后面的链接进入已准备好的样例。也可打开 [127.0.0.1:18180](http://127.0.0.1:18180/)，在素材库选择「演示素材-缓存课程.mp4」。如果端口已被占用，启动前设置环境变量 `LIVECUT_DEMO_HOST_PORT`。

容器的构建和运行流程会准备所需的 Java、Node.js、Python 和 FFmpeg。演示使用临时 MySQL、合成素材和固定模型响应，网页端口绑定 `127.0.0.1`。下载要保留的成片后可以停止演示。预制包在解压目录运行 `docker compose -f compose.json down`，源码构建在仓库根目录运行 `docker compose -f infra/compose.demo.yml down`，即可移除演示容器和网络。

<details>
<summary>已有开发环境时，从本机脚本启动</summary>

需要 PowerShell、JDK 21、Node.js 24.12+、Python 3.11、uv、FFmpeg / ffprobe，以及 Docker Linux 容器引擎或本机 MySQL 8。从 PowerShell 执行。

```powershell
git clone https://github.com/Lshiii/LiveCut-AI.git
cd LiveCut-AI
$bundle = .\scripts\package-workbench.ps1
uv sync --locked --python 3.11
$jar = Join-Path $bundle.PackageDirectory 'livecut-workbench.jar'
uv run --frozen --no-sync python scripts/demo-workbench.py --jar $jar
```

在运行命令末尾加 `--check`，可单独检查 JAR、Java、FFmpeg 编码器和数据库运行环境。加 `--smoke` 则自动保存、确认、导出并完整解码成片，随后退出。已有 MySQL 8 时，可用 `--mysql-bin` 指定 `mysqld` 可执行文件启动独立的临时实例。关闭后可在 `data/demo/…` 查看日志。

</details>

### 从引用回看到导出

浏览器会打开一段 **25 秒的合成缓存课程**。

1. 在「核对方案」展开「双模型有分歧」，点击 **00:15.000** 的原句，回看候选遗漏的复用条件。
2. 勾选另一个候选「改了前缀为什么会失效」，依次点击「保存方案」「确认所选目标」「生成独立 MP4」。
3. 在「成片与字幕」找到「下载 MP4」。也可从这里下载剪辑时间线。

![Docker 工作台在 15 秒处回看漏掉的条件，确认候选并导出 MP4](docs/images/readme/43-evidence-review-demo.gif)

在同一 gzip 测试服务器上，用全新 Chromium 上下文只打开素材首页，浏览器记录的首屏 JS 与 CSS 响应体由 **323,753 B 降至 93,630 B**。工作台在首次进入某个编辑工具时下载对应资源，回到同一任务已打开的标签时可继续编辑草稿。

## 本地启动

### 用 Docker 处理自己的视频

安装 Python 3.11 或更新版本，以及 Docker 和 Compose。快速启动包需要 Compose 2.17 或更新版本。启动本机的 Linux 容器引擎。Windows 上使用 Docker Desktop 的 Linux 容器模式。

- **快速启动包**适合第一次试用，内含该版本已打包的网页和 Java 服务，省去本机编译这两部分的步骤。首次启动仍需联网获取运行镜像、同版本的 Worker 源码及依赖。 [下载快速启动 ZIP](https://lshiii.github.io/LiveCut-AI/livecut-workbench-fast.zip) · [快速包 SHA-256](https://lshiii.github.io/LiveCut-AI/livecut-workbench-fast.sha256)
- **源码构建包**体积较小，首次启动会从固定的源码版本构建工作台。已克隆仓库也可从仓库根目录运行相同命令。 [下载源码构建 ZIP](https://lshiii.github.io/LiveCut-AI/livecut-workbench.zip) · [源码包 SHA-256](https://lshiii.github.io/LiveCut-AI/livecut-workbench.sha256) · [验证记录](https://github.com/Lshiii/LiveCut-AI/actions/workflows/browser-demo.yml)

以下命令适用于上方的当前 Pages 下载包或最新源码。GitHub Releases 上的同名 ZIP 固定在 `v0.1.0-preview.1`，如需复现该版本，请按其发行说明启动。 [固定预览版与 SHA-256](https://github.com/Lshiii/LiveCut-AI/releases/tag/v0.1.0-preview.1)

两个包的启动和模型配置步骤相同。解压后，在包含 `scripts/` 和 `infra/` 的目录打开终端。要在解压前校验下载，可在 PowerShell 运行 `Get-FileHash .\livecut-workbench-fast.zip -Algorithm SHA256`，将结果与对应的校验文件比较。使用源码包时，换成它的文件名和校验文件。

<a id="hosted-text-setup"></a>

要使用云端文本模型，在终端运行 `--setup`。启动器先检查本机运行中的 Docker Linux 引擎，再用向导配置云端文本模型。保存配置后启动工作台，服务就绪即打开浏览器。此流程不请求模型服务。 [免文本 API 密钥启动](#在-docker-中使用本地-gguf-模型)

| 系统 | 配置并启动 | 直接启动 |
| --- | --- | --- |
| Windows PowerShell | `.\Start-Workbench.cmd --setup` | 双击 `Start-Workbench.cmd`，或运行 `.\Start-Workbench.cmd` |
| macOS 或 Linux | `python3 scripts/start-workbench.py --setup` | `python3 scripts/start-workbench.py` |

Windows 入口会选择已安装的 Python 3.11+；也可用 `py -3.11 scripts/start-workbench.py` 运行脚本及上述选项。macOS 或 Linux 可先用 `python3 --version` 核对版本。

向导会在 `.env.workbench` 尚不存在时创建它，并分别生成数据库应用密码、数据库管理员密码和 Worker 口令。可选百炼 **qwen-plus**、DeepSeek **deepseek-flash** 或自定义 **HTTPS OpenAI 兼容服务**。密钥输入不回显，经 Docker Compose 校验后保存在 `.env.workbench`。可用 `--configure-text` 先保存云端设置，再用 `--use-hosted` 启动并应用。需要验证当前 Worker 能否连接模型时，单独运行 `--check-text`。

有匹配的 SRT 或 WebVTT 时，在工作台选择「已有字幕」。如果使用云端语音转写，在 `.env.workbench` 填写 `DASHSCOPE_API_KEY`，重启后选择「云端自动语音转写」。文本模型向导只配置文本服务。 [在本机单独生成字幕](#local-subtitles) · [检查文本模型](#test-text-model)

<a id="hosted-text-local-whisper"></a>

#### 云端文本模型 + 本地 Whisper

有声视频没有字幕时，请使用 [当前 Pages 快速启动 ZIP](https://lshiii.github.io/LiveCut-AI/livecut-workbench-fast.zip) 或 `main` 分支源码。先运行 [`--setup`](#hosted-text-setup) 配置云端文本模型，再在同一目录运行下方命令。已有云端文本配置可直接启用 Whisper。

| 系统 | 启用本地 Whisper |
| --- | --- |
| Windows PowerShell | `.\Start-Workbench.cmd --setup-local-asr` |
| macOS 或 Linux | `python3 scripts/start-workbench.py --setup-local-asr` |

首次联网下载并校验约 142 MiB 的 Whisper base 模型。看到 `Local Whisper transcription: READY` 后，导入有声 MP4，在「转写来源」选「本地 Whisper 转写」。音频由本机 Worker 转写，章节分析和粗剪使用已配置的云端文本模型。之后直接启动即可复用配置。 [启动页操作步骤](https://lshiii.github.io/LiveCut-AI/start.html#hosted-text-local-whisper)

#### 在 Docker 中使用本地 GGUF 模型

处理没有字幕的有声视频时，可同时启用本地 Whisper 和 Qwen。解压最新快速启动包后，Windows PowerShell 运行 `.\Start-Workbench.cmd --setup-local`，macOS 或 Linux 运行 `python3 scripts/start-workbench.py --setup-local-model --setup-local-asr`。首次启动下载并核对 Qwen（约 2.5 GB）与 Whisper base（约 142 MiB）。启动后导入 MP4，在「转写来源」选「本地 Whisper 转写」。有声视频最长 150 分钟。 [启动与操作步骤](https://lshiii.github.io/LiveCut-AI/start.html#local-whisper-setup)

本地转写在 Worker 的 CPU 上执行，云端 ASR 调用为 0。新版 Worker 每 15 分钟保存一段，重试时先核对已保存的分段，再转写剩余部分。话题分析失败后也可复用已完成的转写。可运行 `--disable-local-asr` 停用本地转写并保留已分析任务和下载缓存。

用当前下载包或最新源码，在解压目录或仓库根目录运行下方命令。启动器先检查 Docker，再下载样片实测所用的 **Qwen3-4B-Instruct-2507 Q4_K_M**（约 2.5 GB），核对文件大小和 SHA-256 后启动工作台。首次准备模型和镜像需要联网。文本模型用本机 CPU 做章节分析和粗剪，无需文本 API 密钥。

| 系统 | 下载默认模型并启动 | 启动后检查模型连接 |
| --- | --- | --- |
| Windows PowerShell | `.\Start-Workbench.cmd --setup-local-model` | `.\Start-Workbench.cmd --check-text` |
| macOS 或 Linux | `python3 scripts/start-workbench.py --setup-local-model` | `python3 scripts/start-workbench.py --check-text` |

启动器复用 `~/.cache/livecut-ai/gguf` 中校验通过的模型。Qwen 下载中断后，重跑同一条安装命令即可从缓存续传。直接运行 Python 脚本时，可给 `--setup-local-model` 加上 `--gguf-cache PATH` 来选择缓存目录。本地文本服务就绪后，模型路径会保存在 `.env.workbench.local-model.json` 中。下次双击 `Start-Workbench.cmd`，或运行不带参数的 Python 启动命令，即可复用。启动时不执行文本推理，单独运行 `--check-text` 可发送最多一次固定检查请求。

已有支持 JSON 输出的单文件 GGUF 指令模型时，运行 `--select-local-model` 并粘贴文件路径。用自己的视频时，导入匹配原片的 SRT 或 WebVTT，或者先生成字幕。 [固定版本模型](https://huggingface.co/bartowski/Qwen_Qwen3-4B-Instruct-2507-GGUF/resolve/ae44f08e1392f39c0e474af10c3ff8355c8b6688/Qwen_Qwen3-4B-Instruct-2507-Q4_K_M.gguf) · [本地生成字幕](#local-subtitles) · [试跑 Agent 样片](#first-agent-cut)

要切回已保存的云端配置，在同一入口运行 `--use-hosted`。运行 `--setup` 可配置并启动云端模式。切换后普通启动也会使用云端配置。若只想当前启动临时用另一份 GGUF，直接运行 Python 脚本并传入 `--local-model PATH`，可加 `--check-text` 一起检查。若已有任务还在运行，等它结束后再切换模型或替换 GGUF 文件。

直接启动会复用已保存的设置，也可以先在没有密钥时打开工作台。服务就绪后默认打开 `http://127.0.0.1:18181/`。如果系统未能打开浏览器，可以从终端复制地址打开。修改设置后重跑启动命令，让运行中的 Worker 加载新配置。端口占用时，在 `.env.workbench` 中修改 `LIVECUT_WORKBENCH_PORT`。

- 启动报错时，用当前下载页的安装包在 Windows 运行 `.\Start-Workbench.cmd --diagnose`，或在 macOS / Linux 运行 `python3 scripts/start-workbench.py --diagnose`。可把一行 JSON 贴到 Issue。它只报告版本和检查状态，配置文件缺失也能运行。 [反馈指南](CONTRIBUTING.md)
- `--check` 读取已有配置并检查 Docker 和 Compose，不启动容器。
- `--no-browser` 启动后在终端查看地址。`--env-file PATH` 使用指定配置文件。

偏好手工编辑时，Windows 可先运行 `.\Start-Workbench.cmd --init`，macOS 或 Linux 运行 `python3 scripts/start-workbench.py --init`，再用本地编辑器打开 `.env.workbench`。`--init` 无需 Docker，只在文件不存在时生成配置，不覆盖已有设置。

已有 `.env.workbench` 时，也可直接运行下面的 Compose 命令。完全手工配置时，才需要复制 `infra/.env.workbench.example` 并为两个数据库账户和 Worker 分别设置随机口令。

```sh
docker compose --env-file .env.workbench -f infra/compose.workbench.yml up --build --wait
```

工作台的本地 MP4 分片上传默认支持 **2 GiB**，可把单文件上限配置到 **8 GiB**。可以暂停，关闭页面后重新选择同一个文件，继续上传缺失的分片。也可以从公开链接导入，再创建分析、核对候选和导出。本地 OCR 和视觉核验可按需启用。烧录中文字幕可使用后面的原生开发环境。想用内置素材直接体验剪辑流程，可以打开免密钥 Docker 演示。 [打开工作台](http://127.0.0.1:18181/) · [分片上传与容量](docs/19-持久分片上传.md) · [内置素材演示](#用-docker-启动)

工作台需要一路 H.264 视频，可带一路 AAC 音轨。选文件时会先检查可识别的编码，发现 HEVC（H.265）等不兼容编码时会给出转码命令。

默认使用本地存储；可选用[阿里云 OSS 私有桶](docs/88-阿里云OSS视频存储.md)保存工作台上传的原片和导出 MP4。使用 OSS 时，上传仍由 Java 接收，FFmpeg 仍从本地文件剪辑。

用 `docker compose --env-file .env.workbench -f infra/compose.workbench.yml logs -f` 查看日志。用下方命令停止服务时，Docker 卷会保留素材、任务和成片。更新启动包时，在原目录替换包内文件并保留 `.env.workbench`。如果已选择本地模型，也保留旁边的启动设置文件。从源码启动切换到启动包时，把原有的 `.env.workbench` 复制到解压目录，继续使用原数据库密码和卷。

```sh
docker compose --env-file .env.workbench -f infra/compose.workbench.yml --profile local-model down
```

<a id="test-text-model"></a>

#### 检查文本模型连接

也可以不用向导，直接编辑 `.env.workbench`。已运行过向导时，请编辑专用文本配置块中的对应值，避免被旧设置覆盖。未设置独立文本密钥时，默认百炼模型 `qwen-plus` 可使用 `DASHSCOPE_API_KEY`。手动切换到 DeepSeek 时，设置以下字段，将占位符换成自己的 API Key。保存后用 `--use-hosted` 启动工作台，让 Worker 加载云端设置。 [DeepSeek 官方模型与 API 地址](https://api-docs.deepseek.com/quick_start/pricing/)

```dotenv
LIVECUT_TEXT_API_STYLE=openai
LIVECUT_TEXT_BASE_URL=https://api.deepseek.com
LIVECUT_TEXT_MODEL=deepseek-flash
LIVECUT_TEXT_API_KEY=YOUR_DEEPSEEK_API_KEY
```

启动器的 `Text analysis: CONFIGURED` 和 `--check` 只核对本地配置及启动环境。Docker 工作台就绪后，在同一启动目录执行对应命令，验证正在运行的 Worker 能否从已选的本地或云端文本模型得到预期 JSON。修改设置后先重新启动。

| 系统 | 检查命令 |
| --- | --- |
| Windows PowerShell | `.\Start-Workbench.cmd --check-text` |
| macOS 或 Linux | `python3 scripts/start-workbench.py --check-text` |

检查最多向主文本模型发送一个固定请求，供应商可能计费。请求不包含视频或字幕，也不会创建分析任务或调用备用模型。终端只显示检查结果，隐藏 API Key 和模型原始回答。

原生 Windows 环境完成下文的依赖安装后，在仓库根目录运行以下命令。它和正常 Worker 一样读取 `.env.java` 及当前终端环境。若使用 `DASHSCOPE_API_KEY`，先在同一终端按下文的方式输入。

```powershell
.\scripts\worker.ps1 -CheckText
```

如果已经在终端设置好 Worker 的全部文本模型环境变量，也可在仓库根目录直接运行下面的命令。使用 `local-openai` 时，先启动本机模型服务。 [本地文本模型配置](docs/quickstart.en.md#use-a-local-text-model-with-existing-subtitles)

```sh
uv run --frozen --no-sync python -m livecut check-text
```

<a id="docker-local-ocr"></a>

#### 在 Docker 工作台开启本地 OCR

1. 在启动目录的 `.env.workbench` 中添加 `LIVECUT_WORKBENCH_OCR=1`，再运行上面的工作台启动命令。首次启用时，Docker 会构建带 OCR 依赖的本机镜像，已有素材、任务和成片继续保存在原卷中。
2. 配好文本模型后，终端会显示 `Screen-text analysis (OCR + text): CONFIGURED`。在「新建分析 → 分析选项 → 画面证据」选择「本地 OCR · 识别画面文字」。OCR 在本机执行。已有同源字幕时可以选「已有字幕」跳过 ASR。
3. 完成分析后，在「整片粗剪」选择「Agent 按需看图」，输入课件标题、界面文字或想核对的动作。按需看图还需配置视觉服务。选择画面文字与核对截图的流程见[用画面文字定位](docs/37-按需求检索与剪辑方案.md#用画面文字定位粗剪候选)。

启用后的镜像使用锁定版本的 RapidOCR 和 ONNX Runtime，模型文件由 RapidOCR 软件包随附。构建时校验模型文件，OCR 执行时可离线读取它们。 [RapidOCR 模型及许可说明](https://rapidai.github.io/RapidOCRDocs/main/en/model_licenses/)

#### 用已有 SRT 直接进入 AI 剪辑

可同时选择或拖入 **一个 MP4 和一份配套字幕**。上传完成后，工作台会把字幕带到「已有字幕」，核对后点击「创建分析任务」。也可以先上传 MP4，再在「新建分析」选择字幕。字幕支持 UTF-8 `.srt` 或 `.vtt`，文件上限 1 MiB。WebVTT 会在浏览器转成纯文本 SRT，保留原句时间码。时间码需与原片对齐，按顺序排列且互不重叠。有音轨的视频和无音轨录屏都可使用。章节分析和粗剪使用文本模型，语音转写调用额度为 0。无音轨原片导出的 MP4 和 OTIO 时间线只含画面轨道。 [剪辑流程](docs/37-按需求检索与剪辑方案.md#从已有字幕开始)

<a id="local-subtitles"></a>

#### 用 Whisper 在本机生成字幕

没有配套字幕时，可用 Python 3.11+ 和工作台所用的本机 Docker Linux 容器引擎生成 SRT。`--docker` 会在容器中运行 Whisper 和 FFmpeg，`--download-model` 会在需要时获取固定版本的多语种 Whisper 模型 `ggml-base.bin`（约 142 MiB）。

选中自己的视频后，也可在「新建分析」展开「没有字幕？在本机生成 SRT」，复制对应系统的命令。核对生成的 SRT 后，点击「前往字幕选择」为同一个视频选用字幕。

从当前工作台 ZIP 的解压目录或最新源码根目录运行，将示例路径换成实际文件。首次准备镜像和模型需要联网。转写在本机的无网络容器中运行，无需 API 密钥。MP4 和模型按只读方式挂载。 [下载当前工作台](https://lshiii.github.io/LiveCut-AI/livecut-workbench-fast.zip)

```powershell
py -3.11 scripts/transcribe-local.py "C:\path\video.mp4" --docker --download-model
```

```sh
python3 scripts/transcribe-local.py "/path/video.mp4" --docker --download-model
```

脚本会校验下载文件的大小和 SHA-256，之后直接复用通过校验的缓存。默认目录是 `~/.cache/livecut-ai/whisper`，也可加 `--model-cache DIRECTORY` 指定目录。已有模型时，可用 `--model PATH` 代替 `--download-model`。 [手动下载固定版本的模型](https://huggingface.co/ggerganov/whisper.cpp/blob/0b364b566045a405be7225ee1e415a073e04da77/ggml-base.bin)

原生运行可去掉 `--docker`，保留 `--model PATH`。将官方 whisper.cpp 的 `whisper-cli`、FFmpeg 和 ffprobe 加入 `PATH`，或用 `--whisper`、`--ffmpeg`、`--ffprobe` 指定程序路径。Windows 上若有应用控制策略，请使用管理员批准的 Whisper 可执行文件。 [Whisper 安装说明与发行包](https://github.com/ggml-org/whisper.cpp#quick-start) · [FFmpeg 下载](https://ffmpeg.org/download.html)

脚本处理最长 150 分钟的有声 MP4。需要手动指定语言时可加 `--language zh` 或 `--language en`。字幕默认保存为原片旁的同名 `.srt`，也可用 `--output` 指定新文件，已有字幕文件会保留。用 Docker 时，选择一个已存在、可写且支持硬链接的本地输出文件夹。命令生成字幕后结束。先核对字幕内容与时间，再将原片和字幕一起导入工作台，或在「已有字幕」里选用。章节分析和粗剪可继续使用本地 GGUF 文本模型。 [启动本地文本模型](#在-docker-中使用本地-gguf-模型)

转写长视频时，可在对应命令末尾加 `--resume`，按 15 分钟一段处理。已通过校验的分段保存在目标字幕旁的 `<输出路径>.livecut-chunks` 目录。若失败或中断，重新运行同一条命令。脚本会重新提取首条音轨，复用已完成的分段，从待处理处继续。更换原片、模型或语言时，用 `--output` 指定一个新的字幕路径。

所有分段完成并通过工作台的字幕格式和大小检查后，脚本才写出最终 SRT。跨越分段边界的一句话可能被拆开，导入前可重点核对这些位置。直接运行上面的命令会一次转写整段音频。

<a id="first-agent-cut"></a>

#### 用样片跑一次 Agent 粗剪

用在线试剪的 25 秒无声合成样片生成一份新方案。启动完整工作台并配置文本模型，在首页或左侧素材库点「导入样片与字幕」。已入库时点「选用内置样片」，可接着用已有分析。也可下载两份文件后一起选中或拖入工作台。 [启动工作台](#用-docker-处理自己的视频) · [配置及检查文本模型](#test-text-model) · [下载样片 MP4](https://lshiii.github.io/LiveCut-AI/sample/lesson.mp4) · [下载配套 SRT](https://lshiii.github.io/LiveCut-AI/sample/lesson.srt)

1. 首次分析时，在「已有字幕」下核对配套 SRT，再点「创建分析任务」并等待解析完成。若字幕尚未选用，点击「使用样片字幕」。语音转写调用额度为 0。已有用配套字幕完成的分析时，可直接进入下一步。
2. 样片与配套字幕分析完成后，在「开始剪辑」点「用样片要求试跑」，打开已填好要求的整片粗剪表单。可修改要求，也可选择「生成一条粗剪」并手动粘贴下方文字。核对模型请求上限后，点击「生成粗剪方案」。
3. 在「核对方案」检查两条原句都被保留。**00:13.500–00:18.500** 说明结构版本一致时才能复用旧值，**00:18.500–00:25.000** 说明版本变化时应先取新值。核对后保存、确认并生成 MP4。

> Make one clip under 20 seconds explaining when a stale cache value is safe to reuse and what to do if its schema version changed. Keep the complete explanation.

此前用同一份样片和配套字幕在浏览器实测，DeepSeek Flash 用两次粗剪文本请求保留了 **00:13.500–00:25.000** 的两句。确认后下载的 MP4 时长为 **11.500 秒**。网页回放复用这次选段，无需新请求。后来从内置样片入口复测，模型还保留了前一句，导出成片为 **16.000 秒**。 [回放 11.500 秒结果](https://lshiii.github.io/LiveCut-AI/?lang=zh-CN&case=agent) · [两次浏览器实测](docs/37-按需求检索与剪辑方案.md#first-cut-duration-run) · [本地 Qwen3-4B 实测](docs/38-文本请求自动恢复.md)

### Windows 桌面快捷方式

已在电脑上配置 **LiveCut AI** 桌面快捷方式时，双击后等待启动窗口显示 `Ready`。启动器会检查独立 MySQL、Java API、分析 Worker、链接导入 Worker 和前端，并打开 [工作台](http://127.0.0.1:5173/)。重复启动会复用已运行的服务，关闭启动窗口后后台服务继续运行。

快捷方式和它依赖的启动器是本机配置。首次克隆仓库时，按下面的步骤准备依赖、数据库与模型凭证。

### 首次配置

在 Windows PowerShell 中从仓库根目录执行启动命令。需要 **JDK 21、Python 3.11、uv、Node.js 24.12+、MySQL 8 和 FFmpeg / ffprobe**。将 FFmpeg 工具加入 PATH，确认支持 MP4 编码所用的 `libx264`。Java 构建使用仓库自带的 Maven Wrapper。

数据库可用下面的 Compose 启动（需要 Docker Desktop），也可按[原生 MySQL 配置](docs/13-MVP集成与验收.md)准备独立实例。原生实例的 `.env.java` 应填写其实际库名、端口和应用账号。

```powershell
git clone https://github.com/Lshiii/LiveCut-AI.git
cd LiveCut-AI
```

```powershell
uv sync --locked --no-dev --python 3.11
npm.cmd --prefix frontend ci

if (!(Test-Path .env.compose)) { Copy-Item infra/.env.example .env.compose }
if (!(Test-Path .env.java)) { Copy-Item .env.java.example .env.java }
```

在本地编辑 `.env.compose`，填写应用数据库密码 `LIVECUT_DB_PASSWORD` 和管理员密码 `LIVECUT_DB_ROOT_PASSWORD`。再编辑 `.env.java`，至少核对以下配置：

```dotenv
LIVECUT_DB_URL=jdbc:mysql://127.0.0.1:13306/livecut?useSSL=false&allowPublicKeyRetrieval=true&serverTimezone=UTC
LIVECUT_DB_USER=livecut
LIVECUT_DB_PASSWORD=替换为与.env.compose相同的应用密码
LIVECUT_STORAGE_ROOT=../storage
LIVECUT_WORKER_API_KEY=替换为自行设置的随机本地口令
LIVECUT_API_PORT=8080
LIVECUT_DISPATCH_MODE=poll
```

> `.env.java.example` 默认使用 Compose 的 `livecut` 数据库和轮询调度。配置使用字面的 `NAME=value`，不要给整个值加 shell 引号。按下文在 Worker 终端输入 `DASHSCOPE_API_KEY`。

使用 Compose 时，启动 Docker Desktop，确认本机 `13306` 端口可用。以 `poll` 模式启动数据库并等待 MySQL 显示 `healthy`。

```powershell
docker compose --env-file .env.compose -f infra/compose.yml up -d mysql
docker compose --env-file .env.compose -f infra/compose.yml ps mysql
```

如需体验 Kafka 阶段通知，将 `.env.java` 的 `LIVECUT_DISPATCH_MODE` 改为 `kafka`，按 [Kafka 调度指南](docs/80-Kafka阶段通知与可靠调度.md)核对 broker 与 topic 配置。确认 `19092` 端口可用，再启动 Kafka 和 topic 初始化容器。

```powershell
docker compose --env-file .env.compose -f infra/compose.yml --profile kafka up -d mysql kafka kafka-init
docker compose --env-file .env.compose -f infra/compose.yml --profile kafka ps -a
```

等 Kafka 显示 `healthy` 且 `kafka-init` 以状态码 `0` 退出，再启动 Java 与分析 Worker。两个模式均可执行分析、问答与剪辑，链接导入使用自己的 Worker。

### 用单个 JAR 运行网页与 API

在仓库根目录构建一个包含网页与 Java API 的工作台包，不加载私有模型配置或启动服务：

```powershell
$package = .\scripts\package-workbench.ps1
.\scripts\run-workbench.ps1 -PackageDirectory $package.PackageDirectory -EnvFile '.env.java'
```

数据库健康后打开 **<http://127.0.0.1:8080/>**，网页由 JAR 提供。分析与链接导入仍使用下文各自的 Worker。已打好的 `package/` 目录可单独携带，运行网页与 API 无需 Node 或 Maven。完整构建、外置配置和限制见[单 JAR 工作台指南](docs/76-单JAR工作台交付.md)。

原来 `5173` 入口的本机草稿和未决回执不会自动迁到 `8080`。切换前先核对或导出；也可关闭 Vite 后明确以 `-Port 5173` 使用同一 origin，并核对仍指向原业务来源。

### 开发模式与计算 Worker

等待数据库健康后，分别打开三个 PowerShell 终端，均从仓库根目录执行：

```powershell
# 终端 1：Java API；首次启动自动执行数据库迁移
.\scripts\java.ps1 -Task Run
```

```powershell
# 终端 2：输入 DashScope 凭证，用于 ASR 与默认文本模型
$env:DASHSCOPE_API_KEY = [Net.NetworkCredential]::new('', (Read-Host 'DashScope API key' -AsSecureString)).Password
.\scripts\worker.ps1 -MinimalDependencies
```

```powershell
# 终端 3：前端
npm.cmd --prefix frontend run dev
```

打开 **<http://127.0.0.1:5173/>**，并在 [API 健康检查](http://127.0.0.1:8080/actuator/health)确认状态为 `UP`。日常使用时保持 Worker 终端运行，`-Once` 用于单次阶段执行。

语音转写和文本分析可以用上面的轻量启动方式。需要 OCR 画面文字时，停掉当前 Worker，运行 `.\scripts\worker.ps1` 安装 OCR 依赖并重启。

「分析前检查」会按当前模式给出配置步骤。云端转写配置缺失或有误时，可以点「使用已有字幕」，也可以在本地 Worker 已就绪时点「改用本地 Whisper」。启用 OCR 后，可检查执行器的画面文字与文本模型配置，也可切回「仅使用转写」。若执行器明确报告本次需要的配置缺失或有误，创建前会先请你核对，也可以显式选择继续提交。修改模型配置后重启 Worker。 [状态说明](docs/36-执行器感知与资源调度.md#分析前检查)

可以配置其他 OpenAI-compatible 云文本服务，也可以用原生 Worker 连接本机模型。已有同源字幕时，原生本机模型可以完成文本分析和粗剪，无需云模型密钥。 [文本服务与备用平台配置](docs/38-文本请求自动恢复.md) · [本机模型设置](docs/38-文本请求自动恢复.md#在本机运行文本模型)

**需要从链接导入视频时**，等 Java API 就绪后另开一个 PowerShell 终端，在仓库根目录执行。

```powershell
.\scripts\source-import.ps1
```

该脚本从 `.env.java` 读取共享存储和 Worker 凭证。若 Java 使用自定义端口，用 `-JavaUrl` 指定实际地址。支持的平台、链接格式和失败条件见[视频链接导入指南](docs/81-视频链接导入.md)。

<details>
<summary>需要生成带字幕 MP4 时：安装固定字体</summary>

在启动 Java 前，从仓库根目录运行：

```powershell
uv run --frozen --no-sync python scripts/install-caption-font.py
```

将返回的字体**绝对路径**填入 `.env.java` 的 `LIVECUT_CAPTION_FONT_PATH`，然后启动 Java。字幕烧录额外要求 FFmpeg 支持 `ass / libass`。字体只用于带字幕视频；普通话题、对话与剪辑可先体验。

</details>

完整环境说明见 [本机集成与验收](docs/13-MVP集成与验收.md)、[Java 服务](docs/07-Java视频来源服务.md)和 [Python Worker](docs/09-Python计算Worker.md)。模型凭证只放在本地配置或环境变量中，前端不需要密钥。

## 图文使用指南

### 1. 选择视频并创建分析

**入口为左侧的「上传视频」或「链接导入」。**

1. 通过以下任一方式准备视频。
   - **本地 MP4**。选择文件，等待分片上传与合并。可暂停并用原文件继续。
   - **公开视频链接**。粘贴一条完整链接，点击「导入链接」，完成后点击「使用此视频」。
2. 选择「视频来源」。画面证据默认是「仅使用语音转写」；需要识别画面上的文字时，可选「本地 OCR · 识别画面文字」。
3. 核对「文本请求上限」，点击「创建分析任务」。默认上限为 24 次，自动重试与格式修复也会计入次数。
4. 等待任务显示解析完成，再进入「视频对话」「原句搜索」「话题切分」或「按需剪辑」。

在「素材工作区」或「任务详情」拖动原片时间线时，游标和时间码会即时更新，松手后播放器定位到所选画面。需要精确位置时，可以直接输入 `1:29:35.800` 并按回车。

**结果：** 同一视频已有可复用的转写和话题结果；后续提问、找片段与字幕校对沿用这些来源。

![上传与创建分析：选择来源、画面证据和请求上限](docs/images/readme/02-upload-and-analysis.jpg)

### 原句搜索：直接找词与时间

**入口：解析完成后，点击「原句搜索」。** 窄屏顶部工作区可左右滚动。

1. 留空可分页浏览原始转写；输入关键词或显示时间（如 `缓存 过期`、`02:30`），点击「搜索原句」。空格分隔的词需同时命中同一句，结果按原视频时间排列。
2. 点击结果查看前后各一句；选择不会自动播放。点击「定位所选原句」暂停并定位到起句，或用「连续预览前后文」回听；手动拖动或切页会停止该次预览。
3. 点击「复制所选原句引用」，复制原视频名、精确起止时间和原句。ASR 仍需人工核对，引用带有相应标记。
4. 翻页使用已提交的搜索词，输入框的新草稿会保留。读取失败时保留旧结果并标明范围，点击「重试读取」核对原请求。

这是对已有转写的字面搜索，适合记得原词或时间的定位；需要理解问题或找相关表达时，可进入「视频对话」或「按需剪辑」。搜索、前后文和回看均不新增模型或 ASR 请求，也不修改剪辑草稿。

![真实90分钟视频的原句搜索：关键词高亮、18条命中、原视频回看和相邻原句](docs/images/readme/27-transcript-search.png)

此图读取既有90分钟视频的756条原句，关键词“优惠”命中18句，播放器定位在01:34.046。没有替换业务响应、重新转写或请求模型；详细验收见[全文原句搜索与回看](docs/70-全文原句搜索与回看.md)。

<a id="manual-asr-clips"></a>

### 按原句人工剪辑：直接保留连续区间

**入口：「原句搜索」内的「搜索与回看 / 人工剪辑」两个视图。** 适合已经知道要保留哪些句子的情况，人工范围与原有 AI 剪辑方案、话题草稿分别保存。

1. 在「搜索与回看」用文字或时间找到起句，点击「设为人工起句」；可换搜索词、翻页，再选另一句并点击「设为人工止句」。起止必须属于同一视频及转写来源，倒置时需要明确调整。
2. 点击「查看人工片段」，进入「人工剪辑」，填写「成片标题」并点击「核对完整范围」。核对后显示真实句数、起止时间和预计时长；区间包含起句开头到止句结尾的全部音画、静音和中间未命中的句子。
3. 使用「定位人工片段起点」或「预览完整人工区间」回看，再点击「创建人工剪辑方案」保存为人工 r1。后续修改用「保存为新修订」，形成 r2 等独立版本。
4. 勾选「我已回看并接受句级边界及所选内容」，点击「确认人工 rN」。确认后还需明确点击「生成该版本 MP4」，才会排队编码。
5. 成功后可「预览人工成片」「下载人工 MP4」或「校对人工成片字幕」。仅需视频时，在「仅 MP4 ZIP」明确选择并「核对所选成片」，再「下载所选MP4 ZIP」；字幕与素材包继续使用各自的保存、确认流程。
6. 在「已保存人工方案」中打开历史，或点击某批成片的「查看此版本方案 rN」，重新读取该批冻结的原版本。最新 r2 尚未确认时，已确认 r1 的成片、字幕与 ZIP 仍按 r1 来源核对；有未保存修改或未决提交时不能覆盖当前草稿。

创建、保存或生成 MP4 后若网络中断，先点击「核对原提交」。系统按本机保留的原 key 和内容只读查询回执；只有确切确认原提交不存在时，才允许明确「按原内容重试」。不会因最新版本已变化而把新版本认领为原提交。普通未保存范围在同任务切页时保留，不承诺刷新后已备份；切任务、上传或离开页面也会保护脏稿与未决提交。

![人工原句范围：跨文字和时间搜索选定起止，核对完整连续区间并回看](docs/images/readme/28-manual-asr-range.png)

真实 API 与生产界面已在90分钟、756句的既有视频上核对：从 `01:34.046` 到 `02:21.255` 共4个连续原句，逻辑时长 `47.209s`，保留其中未命中搜索词的中间句。创建成功后模拟丢失回执，仅通过原回执 GET 找回 r1，没有重复 POST；另存未确认 r2 后，r1 仍完成真实编码。普通成片为 H.264/AAC、`3,935,356` 字节，ffprobe 读取时长 `47.233s`。

![人工成片交付：核对已确认旧版 r1、真实 MP4、字幕入口与所选视频 ZIP](docs/images/readme/29-manual-asr-delivery.png)

本轮已实际核对普通 MP4、字幕、素材包及带字幕成片。验收发现并修复了非帧边界剪辑的首PTS偏移和Windows长执行目录问题；保留旧成片与失败记录，另建人工方案重新导出，未覆盖已冻结文件。新普通片为 `3,936,477` 字节，带字幕片为 `3,875,792` 字节，均核对H.264/AAC、零时轴、时长和SHA256，并实际查看烧录字幕。流程复用了已有 ASR，没有新增模型或转写请求。人工剪辑体现人工兜底和交付可靠性，不作为 AI 创新或模型效果提升；完整来源、修订及恢复边界见[按原句人工剪辑](docs/71-按原句人工剪辑.md)。

### 2. 按章节浏览与剪辑

**入口：解析完成后，点击「话题切分」→「选择与编辑」。**

1. 点击话题标题或时间轴回看原视频，展开「原句转写」核对内容。
2. 勾选想保留的章节。点击「编辑」可修改标题、摘要、关键词与开始、结束时间；还可「拆分」或「＋ 在播放位置补片段」。
3. 点击「保存修订」，再点击「确认所选片段」。默认不会替你全选。
4. 切到「成片导出」，选择已确认版本与片段，点击「创建 / 打开导出」。

**结果：** 每个选中章节生成独立 MP4。后续修改会建立新修订，不会改写已经创建的成片。

![话题审核：原视频、时间轴、章节编辑和保存确认](docs/images/readme/03-topic-review.jpg)

### 3. 向视频提问，并按回答原句剪辑

![视频助手中带有来源引用的回答](docs/images/readme/01-video-assistant.jpg)

**入口：「视频对话」。**

1. 输入问题，例如「视频里缓存为什么会失效？」「概括主要观点」，点击「开始提问 ↑」；已有对话中可继续「发送问题 ↑」。
2. 核对回答的「来自视频」「通用知识补充」或「视频证据不足」标记，点击引用中的「回看」定位原视频。
3. 在成功的「来自视频」回答中，勾选「选择此原句」，点击「按所选原句剪辑」。也可以将助手给出的文字建议「送到剪辑要求」。
4. 到「按需剪辑」核对预填内容，再明确点击「查找片段」，进入下一节的候选审核流程。

**结果：** 原句入口会绑定这次回答中选定的发生位置，组成**一个剪辑目标，可含多段**；不会用视频里另一处相似表达替代。两个送入剪辑区的按钮都只预填，不会自动调用模型或导出。

**找回旧对话：** 点击右上「对话记录」，按首个问题、创建时间和轮数辨认会话。用「上一页」「下一页」浏览，或「回到最新」；翻页会保留当前回答、未发送问题和请求上限。想打开另一条对话时，先发送或明确放弃已有输入，再点击对应记录。新选会话详情暂不可读时，保留原回答和草稿，可「重试读取所选会话」或「保留当前会话」。

历史列表按页读取摘要，当前会话的完整回答单独加载。旧服务兼容模式仍受最近100条限制；分页与恢复边界见[视频对话历史说明](docs/68-轻量分页视频对话历史.md)。

![对话记录：按首问、时间和轮数查找旧会话，底部提供分页导航，当前回答继续保留](docs/images/readme/25-agent-session-history.png)

此图来自真实API的4条已有会话，未替换能力或历史响应；采图没有发送新问题或调用模型。更多页的操作使用明确合成的107会话另行验收，不把它们当成真实模型问答。

**结合画面（需单独配置视觉模型）：** 展开提问设置，明确选择“结合画面”，可以问「这张架构图为什么加缓存层？」「演示前后屏幕出现了什么变化？」Agent 可自主搜索字幕、查看指定时间的截图，或以每500ms一帧抽查最长12秒的短片。回答下方分别展示原句与画面依据；点击截图时间定位原视频，展开观察范围核对实际采样位置。画面引用不能直接当作字幕原句剪辑锚点。

想讨论当前屏幕时，在“结合画面”模式点击视频旁的 **“附加当前画面位置”**（窄屏显示“附加位置”），再输入「这张图为什么分两条清理路径？」。提问区会显示固定的位置提示，可移除或重新附加；之后拖动视频进度不会改变它。首次模型请求直接携带该位置的真实取帧，随后助手可继续查原句或补看画面。位置提示尚不是已观察证据，实际截图时间以回答中的来源为准。

如果切回文本模式，已附加的位置会保留，需明确移除或切回画面模式后再提交。网络中断后核对原请求仍使用原位置；你另外编辑的问题和新位置会分别保留。也可以不附加位置，在问题中写明时间和对象，例如「02:42 这张图为什么分两条清理路径？」。详见[位置与回执说明](docs/64-附加当前画面位置.md)。

![附加画面位置：视频已移到02:50，草稿仍保留原先附加的02:42.533定位提示](docs/images/readme/20-agent-frame-focus.jpg)

此图使用真实视频与受控能力接口演示未提交草稿：位置已固定，问题仍待发送，没有获取模型回答或调用真实视觉服务。

服务端未配置时保持文本模式。Java 的 `LIVECUT_AGENT_VISUAL_MODEL` 为新视觉轮次冻结模型；Worker 还需 `LIVECUT_AGENT_VISUAL_BASE_URL` 和 `LIVECUT_AGENT_VISUAL_API_KEY`，使用支持多图输入的 OpenAI-compatible 服务。全部决策、重试和修复都计入本轮模型请求上限；不会将图片转给原来的纯文本备用平台。配置示例见 [.env.java.example](.env.java.example)，完整边界见[按需画面观察](docs/63-Agent按需画面观察.md)。

> 这是按需抽帧观察，不等于连续看完整段视频，也不包含原始音轨。帧数量上限与请求次数上限不能换算为固定金额；后续决策再次携带截图可能再次产生图像 token。已用 DeepSeek Flash 完成给定位置的单张流程图真实小样；自主选帧、复杂代码和连续操作效果仍待分场景验证。

![真实画面问答：DeepSeek解释流程图两条路径，并引用02:42.533实际截图](docs/images/readme/21-agent-real-visual-answer.jpg)

此图来自真实模型试验：附加02:42.533后，1次请求、1张截图得到回答，未新增ASR。首次取帧由用户附加位置触发；图中两条分支及示例TTL已人工核对，不能从这一个样例推算整体准确率。配置可使用 `deepseek-flash` + `https://api.deepseek.com`，密钥只放本地环境。

![画面依据：带真实取帧时间的截图卡片，以及短片的实际采样范围](docs/images/readme/19-agent-visual-evidence.jpg)

此图是**受控界面验收样例**：图片来自实际 FFmpeg 抽帧，问题、回答和工具轨迹由合成 HTTP 夹具提供，没有调用真实视觉模型。用于说明界面与回看方式，不代表模型理解效果。

<a id="structured-evidence"></a>

#### 分项证据回答：区分原话、画面与推断

在提问设置中选择「结合画面」，勾选 **「分项证据回答」**，再点击「检查画面能力」。该模式需要支持它的新执行器；页面会显示可用情况，未上线时明确等待，不把请求交给旧执行器。

可以问：「请分别说明讲者怎样解释缓存有效分支、图上实际显示了什么、哪些结论还只是推断。」需要讨论当前图时，先明确附加播放位置，再发送问题。

![分项证据入口：真实界面的新模式开关、请求上限和未提交草稿](docs/images/readme/30-evidence-answer-option.png)

截图记录的是未发送的草稿与模式入口，没有新增模型调用；分项回答的实际效果以独立真实模型验收为准。

| 回答分项 | 如何阅读 |
| --- | --- |
| 原句依据 | 关联本轮实际查到的ASR，引用可回看或按原句继续剪辑 |
| 画面观察 | 关联实际输入模型的截图，不把图意自动归给讲者 |
| 前后采样 | 对照同一次短片采样的两张有序帧；查看两侧截图与时间 |
| 推断 | 单独标明推断及其依据，不能当作已观察到的因果 |
| 通用解释 | 视频证据之外的知识补充 |
| 证据不足 | 明确列出尚未查到或无法判断的内容 |

缺少所需原句或前后画面时，Agent可在原工具和请求预算内继续补查。正文和引用由这些分项统一生成；采样不能证明间隙中的动作或连续因果。开关只作用于新提问，旧回答和待核对原提交继续保留各自模式，保存学习笔记时也会保留分项标识。

新模式已通过受控工程回归，并完成一次真实DeepSeek Flash单图开发验收：1次请求、1张02:42.533截图，得到4项画面观察、1项推断和1项不足，实际笔记及含图ZIP可交付。该轮没有模型自主追加工具或检索原句，因此讲者解释只得到不足提示，不能据此声称自主补证已验证。

![真实分项回答：四项画面观察、明确标注的推断及讲者原句不足](docs/images/readme/31-evidence-answer-real.png)

上述截图直接来自该真实结果。程序核对来源、模态、时序和引用，并不独立证明语义正确；完整自主补查、操作变化与质量对照仍待分场景评测。完整协议、实际请求用量和当前限制见[分项证据回答](docs/72-分项证据回答.md)。

#### 证据核查摘要：确认本轮实际查过什么

分项回答上方会直接显示原句核查状态。展开「工具轨迹计数」，可以分别看到检索、上下文与话题路径，以及原句用于讲者依据还是推断；用户附加位置与模型选图也单独计数。学习笔记同样保留该摘要。

![证据核查摘要：同一真实结果未请求原句检索，只有用户定位取图，保留证据缺口](docs/images/readme/32-evidence-review-real.png)

这张图复看上面的既有真实回答，没有重新请求模型：虽然模型文字写了“未检索到”，实际轨迹没有原句检索或上下文，因此程序明确提示 **「本轮未请求原句检索或上下文」**。空返回也不能解释成查无匹配；存在原句分项则仍需核对它是否回答了问题。摘要只反映已有轨迹，不会自动补查、增加费用或改写旧结果。完整规则见[证据核查摘要](docs/73-证据核查摘要.md)。

#### 回答前核对讲者原句

需要核对“讲者到底怎么解释”时，在「结合画面 → 分项证据回答」下的查证策略中选择 **「回答前核对讲者原句」**，再检查画面能力并发送。默认策略保持「按需查证」，原句预查需要升级后的 Java 服务端和支持执行协议 2 的 `AGENT_EVIDENCE` Worker；页面会单独核对可用情况。

程序会先复用既有 ASR 做一次有限预查，再把实际取得的完整原句交给模型。有附加位置时优先取附近上下文；没有附近原句或未附加位置时按问题本地检索。长问题若只搜索了前缀会明确提示，完整问题仍交给模型。这一步不新增 ASR 或隐藏模型请求，计入原工具步骤，也能在模型请求上限为 1 时工作。

![受控工程验收：真实视频和ASR经程序预查向首个输入提供三句，模型响应明确为合成](docs/images/readme/33-speech-lookup-controlled.png)

图中是新生产构建、真实 Java API、真实课程视频/ASR 与受控模型的工程验收：首个请求确实取得第 24、25、26 句，原句回看、笔记和含图 ZIP 已打通；没有调用实际供应商，不作为真实模型回答效果样例。

查看 **「程序原句预查」** 可核对实际范围、裁剪情况和提供的原句 ID；下方 **「证据核查摘要」** 则说明回答是否真的把它们作为原句依据。预查由程序执行，后续工具由模型选择，两者分别记录；有原句不保证一定相关或足以回答，仍允许明确不足。完整协议和恢复边界见[回答前原句预查](docs/74-回答前原句预查.md)。

#### 按画面上的文字找图

想找课件标题、代码标识或图表标签时，可以问「找一下屏幕中的 KV Cache，说明截图里有哪些模块」。此方式需要当前任务已有完整、已发布的 OCR 分析；创建分析时选择「本地 OCR · 识别画面文字」。

1. 在视频助手打开 **「结合画面 → 分项证据回答」**，查证策略选择 **「搜索画面文字并看图」**。
2. 发送问题后，模型可以选择画面文字查询。程序在已采样的 OCR 文字中定位，再重新抽取最多 3 张标准截图交给模型观察；一次检索和取图计一个工具步骤。
3. 在 **「画面文字定位记录」** 查看查询、命中数量及实际看过的帧；展开 OCR 文字核对定位线索，再到图片卡回看实际画面、继续提问或保存学习笔记。

没有 OCR 索引会在提交前提示，不会自动重新解析。OCR 可能错字、漏过短暂画面；无命中只描述此次有限查询。需要同时继续核对原句或操作过程时，可按需提高本轮请求上限，重试与格式修复仍计入该上限。

![受控工程验收：模型回包明确标记为合成，实际课程截图已进入本轮输入并绑定引用](docs/images/readme/38-screen-search-actual-frame.png)

图中是实际 Java / Worker、已有课程转写、本地 OCR 和真实截图的工程验收，文本使用本地合成响应。它证明检索、取图、预算与引用链路，尚未评估真实视觉模型的检索选择或回答质量。策略选择、定位记录截图与完整边界见[画面文字定位指南](docs/78-Agent画面文字定位.md)。

#### 模型已回答却校验失败：复用已收回答

部分画面问答虽然已经收到模型响应，仍可能因输出格式不合法而失败。对于支持恢复的失败轮次，可先点击 **「核对可复用回答」**；核对通过后，再明确选择恢复。

恢复会建立单独的派生轮次，标明来自哪次失败回答，**新增模型 / ASR 请求均为 0**。原失败、原请求额度和原始响应保留；成功后可继续回看引用、导出学习笔记或选择原句。当前输入框里的问题、模式和预算不会参与恢复。

![真实已收首答恢复为独立成功轮次：原失败及2/4额度保留，恢复新增请求为0](docs/images/readme/34-cached-answer-replay.png)

图中复用的是上一轮已经收到的真实模型回答，恢复本身没有新增推理或转写；它证明恢复与来源链路，不是一次新的回答质量评测。

首版只恢复 `speech_lookup_v1` 画面问答中，已经完整收到且当前解码规则能接受的首答。缓存缺失、证据不合法、请求结果未知，或仍需模型继续执行工具时，会明确提示不可恢复。提交回执不明时先核对原标识，不自动重新生成或改用另一个平台。执行器配置、完整限制和协议见[零调用恢复指南](docs/75-已收回答零调用恢复.md)。

#### 按回答中的截图继续提问

想继续讨论某张引用图时，点击截图卡上的 **“在此时间继续提问”**，再写具体问题，例如「有效缓存这条路径为什么还要通知服务端？」。程序会把该截图的实际时间附到下一轮，并切到“结合画面”，保留你已输入的问题和请求上限；最后由你点击发送。

如果草稿已附加其他位置，先选择“使用此时间”或“保留原提示”。截图入口不依赖播放器当前停在哪儿，也不需要先展开视频；采用时间时暂停预览，不跳转播放。发送后会重新取帧，旧截图不会直接作为新一轮的图片。能力未配置或尚未核对时，先配置模型并点击“检查画面能力”。详见[引用画面继续提问](docs/67-按引用画面时间继续提问.md)。

![按截图时间继续提问：播放器仍在0秒，下一轮已附加引用帧02:42.533，问题尚未发送](docs/images/readme/24-agent-frame-followup.png)

此图使用已有真实回答和截图，仅受控开启界面能力；草稿明确未发送，截图与采用时间均未新增模型请求。

#### 保存本轮学习笔记

在已完成的回答下点击「学习笔记」，核对视频文件名、回答类别和原句／截图数量。

- 「复制文字笔记」：保留本轮问题、原回答、原句全文与时间、截图说明和来源信息，适合粘贴到自己的笔记中。
- 「下载含图 ZIP」：包含 `note.md`、`source.json` 和被引用的实际 JPEG。解压后，在支持 Markdown 相对图片的工具中打开 `note.md`，即可离线阅读图文依据。没有截图的轮次只包含前两个文件。

笔记直接整理成功结果，不新增模型或 ASR 请求。通用知识、证据不足和用户位置提示会保留原标记；截图时间与原句时间分别记录。复制失败时预览仍保留，可以选择文字手动复制或下载 ZIP。详见[笔记内容与来源说明](docs/65-问答学习笔记.md)。

![学习笔记：核对本轮来源、复制文字，并下载含实际引用截图的ZIP](docs/images/readme/22-agent-study-note.jpg)

从缓存恢复生成的笔记，还会标明原失败轮次与“新增模型请求为 0”；下载的 `source.json` 保留相同的派生来源，不把历史回答写成新生成。

![恢复后的学习笔记：保留原轮次、派生来源与零新增请求说明](docs/images/readme/35-cached-answer-replay-success.png)

此图来自已有真实 DeepSeek 成功回答的实际笔记导出。该 ZIP 已下载、解包并离线核对截图，导出与截图过程没有新增模型请求。

**画面文字来源核对失败：** 发送前的只读检查若超时、断网或暂时不可用，会明确提示「本次未提交」。问题和设置仍保留；恢复连接后可再次发送，重新核对来源。此时没有新建对话或提问，不需要查找不存在的提交回执。

**提问提交后超时或网络中断：** 页面会保留原提交，在「待核对提交」中使用「核对原提交」。系统先查原记录，只有明确尚无记录时才按原标识与原问题重试；你另写的草稿和请求上限不会替换原提交。找回会话或轮次后不会自动再提问。新对话和新提问需先完成核对，避免把没有收到回执当作没有提交。

**切换页面后继续看回答：** 离开视频对话或隐藏页面时暂停自动读取，服务端任务继续执行；返回后立即核对最新结果，也可以点击「刷新对话」。刷新只读取已有状态，不会重新发送问题；未发送文字、请求上限和附加位置会保留。刷新频率和边界见[前台刷新说明](docs/66-视频对话前台刷新.md)。

![返回视频对话后：原回答和未发送草稿仍在，可用刷新对话手动核对](docs/images/readme/23-agent-refresh.png)

此图使用真实已完成会话，输入框明确是未发送的验收草稿；返回后只读核对，未新建问题或调用模型。

<details>
<summary>查看原提交核对与草稿保留</summary>

![原提交核对：原问题及上限独立保留，本页草稿可以修改，核对前保护新提问](docs/images/readme/18-agent-submission-recovery.jpg)

图中使用既有成功轮次模拟本机未决回执：原请求上限为 4 次，本页另写的草稿改为 7 次。核对只查询并找回原轮次，不发送这份新草稿，也没有新增模型调用。

</details>

![回答引用：回看原句，选择需要保留的位置送到剪辑区](docs/images/readme/04-answer-citations.jpg)

送入剪辑区后，能看到原句文字、发生时间与回答来源。下图仍是**待提交要求**，点击「查找片段」后才开始生成候选。

![原句绑定：核对回答来源、所选原句和预填的待提交要求](docs/images/readme/05b-anchor-request.jpg)

> 原句候选先核对所选句及有限相邻上下文。你可以再手工扩展区间，但必须完整保留所选原句；这不代表系统已经读完所有上下文或证明了解释完整。

### 4. 用自然语言找片段

如果要一条成片，可以写“把开头的发布介绍和后面的模型演示剪辑到一起”。核对方案会列出各项素材的依据，并将保留的区间放在同一个目标中，方便连续试听。想要多个独立视频时，可以写“分别剪出发布介绍和模型演示”。[合片规则](docs/37-按需求检索与剪辑方案.md)

配置独立复核模型后，可以在「剪辑要求」开启 **双模型复核**。第二个模型检查待剪区间是否漏掉关键词之外的前置条件。有分歧的候选会显示复核理由和可回看的原句。[启用方式与验收](docs/84-多模型剪辑核对.md)

直播回放可以在「核对方案」展开「按商品画面比较口播候选」，输入“主播手里举着鱼柳包装”之类的描述。工作台从候选的原句区间抽取原片帧，用本地 Chinese-CLIP 排序，并提供带原片时间的截图。点图可以回看。匹配值表示画面与描述的相似程度，报价和规格仍需查对应的口播。同一帧可在下次查询时复用特征。

在运行 Java 工作台的机器上准备一次模型。以下命令在仓库根目录执行，需要已安装 FFmpeg。

```powershell
uv sync --frozen --extra product-frames --inexact
uv run --frozen --no-sync python scripts/prepare-product-frame-model.py
```

权重来自固定版本的 [Chinese-CLIP ONNX 转换](https://huggingface.co/Xenova/chinese-clip-vit-base-patch16/tree/f26904860903e70e050b8f48255e5f48401816e9)，下载脚本核对 SHA-256。独立部署时，启动 Java 前可通过 `LIVECUT_PRODUCT_FRAME_PYTHON` 和 `LIVECUT_PRODUCT_FRAME_MODEL_DIR` 指定安装了 LiveCut 的 Python 解释器及权重目录。

**入口：「按需剪辑」→「剪辑要求」。**

1. 描述目标和取舍，例如：**「把视频里缓存失效原因和解决方法分别剪出来，保留完整解释，跳过关注引导。」**
2. 需要一条样片时，选中「整片粗剪（生成一条成片）」，点击「生成粗剪方案」。例如「把课程里的表单、响应式布局和 Sass 各留一个最清楚的例子，不超过 2 分钟」。按不同目标分别出片时，使用「查找片段」。
3. 等待候选生成，进入「核对方案」。本次查找复用已完成的语音转写，不重新提交 ASR。

**结果：** 整片粗剪产出一条由多个原片区间组成的候选。可以连续回看，核对原句和剪点后确认并生成 MP4。无法找到或无法安全确定的部分会明确标记。 [整片粗剪与长视频验收](docs/37-按需求检索与剪辑方案.md#整片粗剪)

需要剪到实际操作、画面变化时，在整片粗剪中选「Agent 按需看图」。Agent 先用章节与转写定位，再决定是否看图。知道画面大概在哪时，可以填写起止时间。即使转写检索没找到该时段内的候选，也可按原句时间补充短段供 Agent 挑选。每次粗剪最多一次视觉请求、四张原片截图，单个核验区间最长 15 秒。核验结论和原片时间会保存在初稿中，点击即可回看。该功能需单独配置视觉服务。 [按需核验画面](docs/37-按需求检索与剪辑方案.md#按需核验画面)

不记得画面在哪时，可以让 Agent 检索这次分析已经识别出的课件文字或代码标识。新建分析时开启「本地 OCR」，随后在整片粗剪打开「Agent 按需看图」。画面文字负责定位，候选仍要用同一时间的实际截图核对。 [用画面文字定位](docs/37-按需求检索与剪辑方案.md#用画面文字定位粗剪候选)

![剪辑要求：输入想找的内容和请求上限，再查找片段](docs/images/readme/05-intent-request.jpg)

### 5. 核对候选，保存并确认

**入口：「按需剪辑」→「核对方案」。**

1. 查看目标状态与理由，展开「依据原句」「排除内容」，结合原视频判断是否符合要求。
2. 使用「预览全部区间」连续回看，或「预览本段」检查某一段；可修改成片标题、增减保留区间。
3. 勾选需要交付的「已找到证据」目标，点击「保存方案」。
4. 若还要保留「需进一步核对」的候选，点击「批量人工核对与选用」：逐项回看、填写说明，明确接受当前整句边界，再提交。这会另存一个新版本；弹窗展示的是该版本的全部人工选用项。
5. 关闭核对窗口，再点击「确认所选目标」，随后「生成独立 MP4」。

**结果：** 方案和选用内容绑定到确认版本，每个所选目标输出一个文件；同一目标的多个保留区间按原视频顺序拼接。

![候选方案：状态、保留区间、证据、排除内容和确认操作](docs/images/readme/06-intent-review.jpg)

<a id="paper-edit"></a>

#### 逐句粗剪与剪点试听

1. 选中已解析的视频，点 **继续剪辑**。链接素材可点标题旁的「备注」起一个本机名字，之后可用备注或原文件名查找。在「核对方案」打开候选的 **逐句粗剪**。点击正文可回看该句开头，播放时会标出当前原句；删句后可直接试听接缝。勾选第一句，再按住 Shift 选最后一句，即可批量剪掉连续几句。预计时长随编辑更新，支持撤销和重做。
2. 想调整内容，展开 **按要求修改当前草稿**，例如输入“保留定义和结论，删掉中间的举例，压到一分钟”。可另填时长上限。点击 **生成 AI 建议** 后，先比较删句和时长，再试听，满意后点 **采用本次删句**。只需要按秒数压缩时，可用 **生成时长建议** 在浏览器本地计算。
3. 点击 **试听草稿** 回看，满意后点 **应用到方案**。有多个保留区间时，点击时间线上的剪点编号，再点 **试听剪点**，可连续听前段末尾和后段开头，各最多 1.5 秒。如果话接得太早或太晚，直接调整前段结尾或后段开头，在弹窗里前移、后移一句；用 **听开头**、**听结尾** 或 **听整段** 比较，再应用区间。
4. 在成片时间轴上拖动游标，两侧读数分别给出成片位置和对应的原片位置。点 **放大** 查看局部，方向键移动 1 毫秒，Shift 加方向键移动 100 毫秒。试听会依次播放保留区间。
5. 勾选目标、保存并确认，在该目标上点 **人工精剪**。选一段，拖动入点或出点修掉句首停顿、句尾空白。也可在大画面下方沿原片找到准确位置，按 **I** 设入点、按 **O** 设出点，再试听接缝。原片游标覆盖本段完整粗剪范围，先前裁短的开头或结尾可再放回来。剪点自动保存到当前浏览器，重新打开同一确认版本即可继续。
6. 点 **导出精剪 MP4**，用当前剪点在浏览器生成最长 3 分钟的成片。勾选 **保留原声** 需要浏览器支持 AAC 编码。要交给剪辑器，可点 **下载精剪时间线 (.otio)**，将文件和对应原片放在同一目录。工作台的 **生成独立 MP4** 使用服务器已确认的版本，支持画幅设置与后续字幕处理。

![按 60 秒目标查看拟删除的原句，再决定是否采用建议](docs/images/readme/42-duration-suggestion.png)

![成片 56.417 秒处的剪点对应原片两个不同时间位置](docs/images/readme/41-edit-join.png)

上图的剪点位于成片 **00:56.417**。这里从原片 **09:49.180** 切到 **10:06.007**。OTIO 文件按相同的源区间组织音轨与画面轨，并将保留的依据原句作为标记写入画面片段。句内混有广告或话题转换时，可以把原片带进专业剪辑器微调。[实现与验收](docs/83-逐句粗剪与可编辑时间线.md)

在「核对方案」选中剪点，点 **检查剪点黑帧**，浏览器会抽查两侧各最多 400 毫秒的保留画面。发现疑似黑帧时，点提示中的成片时间可定位原片回看。检查不调用模型，是否调整剪点由你决定。

| 候选状态 | 当前可以做什么 |
| --- | --- |
| 已找到证据 `FOUND` | 回看、编辑、勾选；保存并确认后导出 |
| 需进一步核对 `NEEDS_REVIEW` | 先回看并保存合法区间；有保留区间和依据原句时，可通过独立的「批量人工核对与选用」操作交付 |
| 未找到 `NOT_FOUND` | 查看原因，调整要求后另建请求；不能用无关片段填充 |

**人工选用需要重新核对的时机：** 修改标题、保留区间或普通勾选并保存后，旧人工选用不会继承。重新打开核对窗口，核对新版本的全部人工选用项；不再需要时使用「清空人工选用」。人工选用保留原 AI 状态，既不把候选改成 `FOUND`，也不代表系统证明了解释完整。

提交后网络中断时，使用「核对原操作」找回结果。系统保留原标识和输入，先查已有记录；不会因为没有收到回执就建立另一批人工选用。

<details>
<summary>查看「批量人工核对与选用」窗口</summary>

![人工核对：回看完整原句，填写取舍说明并接受整句边界；保存后仍需确认和导出](docs/images/readme/17-manual-review.jpg)

图中是开发验收样例：补回缓存过期后的清理分支，明确接受该句末尾的混合话术。它展示的是人的取舍，不代表系统已经去除句内引导或证明覆盖了全部解决方法。

</details>

### 6. 按文字选择准确的起止原句

**入口：候选「保留第 N 段」中的开始或结束「调整 ↗」。**

1. 在「选择区间原句」中切换「起句」「止句」，搜索文字或时间，例如 `02:30`。
2. 阅读候选及「查看前后原句」，选择从哪一句开始、到哪一句结束。
3. 点击「应用区间」或「应用并预览」，返回本页方案。

**结果：** 时间自动取起句开头至止句末尾。应用仅修改本页草稿，仍需保存和确认；不能覆盖同一目标中已排除的原句，也不能移除已绑定的回答原句。

![原句范围选择：文字搜索、起句止句与应用预览](docs/images/readme/07-utterance-picker.jpg)

### 7. 查看和下载生成的 MP4

**入口：话题的「成片导出」，或按需剪辑的「成片与字幕」。**

1. 查看导出批次和各片段的执行状态；等待成片成功。
2. 点击「预览」或「预览成片」检查真正生成的文件，再「下载 MP4」。
3. 需要批量下载时，展开「仅 MP4 ZIP」中的「选择成片」，手动勾选或「全选已完成」，再点击「核对所选成片」→「下载所选MP4 ZIP」。默认不勾选；每包最多 100 片，可只选同批已完成项，无需先确认字幕。
4. 需要字幕时，点击该成片上的「校对字幕」。话题导出还可下载「文件清单 JSON」留档。

**结果：** 获得基于确认版本生成的独立文件。浏览器中的原视频区间预览不等于已生成 MP4。

核对只重新读取所选成片的登记信息；显式点击下载后，服务端才校验实际文件并构建 ZIP。改选、隐藏或切换来源后需重新核对。包内只含所选 MP4、说明和来源清单，保留原视频自带的硬字幕。详见[批量 MP4 交付与验收](docs/69-批量下载已完成MP4.md)。

![按需剪辑的成片区：明确选择两段已完成视频，核对后下载仅 MP4 ZIP](docs/images/readme/26-export-video-package.png)

上图来自已有双片批次的真实只读验收：两片字幕尚未确认，仍可单独打包 MP4。截图没有重新生成成片或调用模型。

![正式成片：导出状态、文件预览、字幕入口与下载](docs/images/readme/08-clip-delivery.jpg)

### 8. 校对字幕，并确认版本

**入口：已成功成片上的「校对字幕」。**

1. 回看成片，可从当前播放位置定位字幕，也可以搜索并点开一句修改。编辑框内按 `Alt + ↑ / ↓` 可切到上一句或下一句。字幕从**成片的 00:00** 开始计时。
2. 对「边界截断待核对」的字幕逐条回看，勾选「我已回看并核对这条截断句」；只改文字不会解除标记。
3. 点击「保存字幕」，再勾选「我已核对字幕文字与时间」。
4. 点击「确认字幕版本」，然后下载字幕，或进入「带字幕视频」。

**结果：** 字幕有独立的保存和确认版本。它由既有转写映射生成，不会再次识别语音，也不会覆盖原 MP4。

![字幕编辑：成片回看、文字时间与版本确认；此样例没有待核对截断句](docs/images/readme/09-caption-editor.jpg)

### 9. 批量修正重复错词

**入口：「校对字幕」中的查找框与「批量替换」。**

1. 查找错词，可勾选「忽略大小写」，并结合「只看待核对」筛选。
2. 展开「批量替换」，填写「替换为」，选择「全部字幕」或「当前筛选结果」。范围覆盖所有分页。
3. 点击「预览替换」，核对完整的替换前后文字，再「应用到本页字幕」。
4. 需要时「撤销最近替换」，确认后继续保存字幕。

**结果：** 只替换文字，时间、原始转写和逐句核对标记保持原样。保存、恢复草稿或关闭后，最近替换的撤销记录会清除。

![批量术语校对：替换范围、影响数量与前后文字预览](docs/images/readme/10-caption-replace.jpg)

### 10. 让 AI 提出字幕纠错建议

**入口：字幕面板的「AI 校对建议」；有未保存修改时先保存。**

1. 核对起始字幕、文本请求上限与可选的「校对要求与术语提示」，点击「开始本批校对」。
2. 查看本批实际覆盖范围，逐条核对「本轮输入」「建议改为」、理由及原句依据。
3. 勾选可采纳纠错项，点击「采纳所选到本页字幕」，再回到字幕列表保存和确认。
4. 长稿使用「选择下一批」继续，下一批仍需你明确发起。

**结果：** AI 只提出建议，不直接改服务端字幕。每批最多 20 条，且受文字长度限制；「建议回听」不能直接采纳，一批完成不等于整片校对完成。

![AI 字幕校对：真实术语纠错、需要回听的建议与手动采纳入口](docs/images/readme/11-caption-ai.jpg)

### 11. 生成真正带字幕的 MP4

**入口：字幕面板的「带字幕视频」。**

1. 选择「已确认字幕版本」，设置「白字黑描边」或「深色底字幕」。
2. 选择输出画幅：保留原画幅、横屏 16:9、竖屏补边或竖屏背景柔化。
3. 拖动「成片时间」，点击 **预览这一帧**。工作台用所选字幕版本、字体和画幅渲染真实画面，方便先检查字幕是否遮住人脸、商品或课件。
4. 确认画面后点击「生成带字幕 MP4」，可查看编码进度并下载成片。

**结果：** 字幕实际写入一个新的 MP4。竖屏背景柔化保留完整清晰前景，用同源画面柔化填充背景；不是智能裁掉背景或删除原视频中已有字幕。

![字幕烧录：确认版本、样式、画幅及生成后的成片](docs/images/readme/12-caption-render.jpg)

### 12. 下载字幕和素材包

**入口：字幕面板中「下载已确认版本与素材包」，或导出批次上的素材包操作。**

只需要视频时，可在成片区使用上一节的「仅 MP4 ZIP」。下列字幕素材包继续要求确认所交付的字幕版本。

1. 选择已确认的字幕版本，下载 SRT、VTT、TXT 或字幕 JSON。
2. 单片点击「原视频＋字幕 ZIP」；其中视频是已生成的原 MP4，字幕作为独立文件交付。
3. 整批交付时，先让本批所有成片成功并确认各自字幕，再点击「核对并准备素材包」→「下载本批素材包」。

**结果：** 取得版本明确的视频与字幕附件。未保存的本页改字不会进入下载包；烧录版 MP4 从上一节单独下载。

![交付下载：已确认字幕版本、文本格式与原视频字幕 ZIP](docs/images/readme/13-caption-download.jpg)

<details id="history-and-drafts">
<summary><strong>历史请求、本机草稿与恢复</strong></summary>

**入口：按需剪辑的「历史请求」，以及剪辑或字幕面板的本机草稿备份区。**

1. 历史请求每页 20 条，使用「较新一页」「更早一页」「回到最新」浏览。翻页不会切换当前编辑，也不会覆盖草稿。
2. 未完成内容可以「下载当前草稿」。在本机备份区「查看历史草稿」，再明确「恢复到编辑器」。
3. 从 JSON 文件恢复时，点击「导入备份文件」→「恢复导入草稿」。文件只在本页读取。

**结果：** 恢复的内容仍是草稿，需核对后保存。浏览器备份不等于服务端保存；来源或基础版本变化时，只能下载旧稿保留，不能强行覆盖新版。

![历史与草稿：浏览请求列表时，本页修改和已备份提示仍保留](docs/images/readme/14-history-and-drafts.jpg)

</details>

<details id="task-status-and-recovery">
<summary><strong>任务进度、失败与恢复</strong></summary>

**入口：「任务详情」，或按需剪辑的「核对方案」。**

1. 任务等待执行时，先看执行器是否在线、是否支持对应能力；Java 接受了任务并不代表计算 Worker 已启动。
2. 分析失败且已有完整转写时，可「复用转写重新分析」。如果还有待派发的预约，也可以点「复用转写并接续粗剪」，沿用原要求和粗剪预算。按需剪辑失败或取消后，可点「继续查找」建立新的剪辑请求，旧记录仍可查阅。 [复用转写与接续预约](docs/40-普通分析复用转写重新执行.md#resume-with-rough-cut)
3. 遇到「核对保存结果」或「核对原提交」，先使用对应核对入口，保留原要求和原请求标识。

**结果：** 有限自动重试和备用服务在原预算内处理临时故障；恢复不会清空已有转写，也不会无限增加模型调用。确认的旧成片继续可用。

![任务详情：此样例已经完成，执行器当前离线；任务结果与执行器在线状态分别展示](docs/images/readme/15-task-status.jpg)

向下查看请求预算和恢复操作。「复用转写重新分析」使用新文本预算。云端转写失败时，可以用「已有字幕」为同一原片新建分析，提交时间匹配的 SRT / WebVTT，云端 ASR 调用为 0 次。如果服务端仍有已知任务 ID，重试会优先查原转写任务。新建并选择「云端自动语音转写」才会启用新的云端 ASR 预算。

没有配套字幕的长视频，可在新建分析时勾选 **按 15 分钟分段转写**，默认使用整段转写。浏览器能读到原片时长时，超过 15 分钟且不超过 150 分钟的视频会显示首轮预计最多分几段，以及首轮若占满该估算时还剩多少次提交额度。例如 **2:03:31.625** 预计最多 **9 段**，首轮若提交 9 次，剩余 **1 次**额度，能否补交取决于执行结果。超过 150 分钟时，勾选项旁会提示使用配套字幕，或核对整段转写服务支持的时长。浏览器暂时读不到时长时仍可选择转写方式。

首段保存后，可在工作台「任务详情 → 语音转写」查看已保存段数和总段数。达到总段数后，系统还要合并全文和原片时间码，才能开始话题分析。遇到中断时，点击「重试失败阶段」会沿用进度并跳过已保存的区间。有任务 ID 时继续查询原任务，回执不明时会暂停提交。只有供应商已明确报告原任务失败，且给其他区间留足首轮额度后还有余量，才会对该区间补交一次。整次分析最多提交 10 次。固定切分点可能落在一句话中间。

![转写复用：原调用次数、新文本请求上限与两种分析入口](docs/images/readme/16-task-recovery.jpg)

</details>

## 常见问题与能力边界

**视频两小时，处理也要两小时吗？** 不是按播放速度逐秒等待。实际耗时受抽音频、ASR 服务、文本请求、视频长度和本机编码资源影响，没有固定完成时间承诺；页面分别显示阶段与执行器状态。

**是不是直接把视频画面交给多模态模型？** 普通分析以 ASR 转写为依据，可选本地 OCR。视频助手明确选择“结合画面”后，视觉模型可以按需读取程序实际抽取的 JPEG 与时间标签，再补充证据、回答；不上传整场视频，也不代表逐帧理解。默认未配置视觉服务时不会发起视觉请求。

**为什么还需要人工确认？** ASR 可能有错字，模型也可能漏掉条件或上下文。「保留完整解释」是剪辑目标，程序能检查来源和区间，不能据此证明语义完整。

**能精确删除一句话里的关注引导吗？** 当前主要使用 ASR **句级**边界，不提供可信词级精切。正文与引导混在同一句时，候选可能保持「需进一步核对」。你可以调整为其他合法整句，或回看后明确接受当前整句并人工选用；这不会删除句内引导，也不会把 AI 判断改写为 `FOUND`。

**模型请求上限就是费用上限吗？** 是调用次数上限，不是金额。格式修复、自动重试和备用服务尝试都会占用次数；实际计费取决于所配置服务。

**提问失败后可以改几个字直接再发吗？** 请求结果未知时，请先「核对原提交」。当前草稿可以继续编辑，但新提问会暂时受保护；原问题、原请求上限和原标识分别保存，不能用改字或调预算的方式替换未知请求。详情见[提交结果核对](docs/62-视频对话提交结果核对.md)。

**AI 校对会自动确认字幕吗？** 不会。采纳只进入本页文字草稿，不修改原 ASR、时间或核对标记；保存、逐句核对、确认仍是独立操作。

**已经有字幕的视频能去字幕吗？** 当前不做去字幕。新字幕烧录到独立文件中，原画面里的字幕仍会保留。

**可以跨视频问答、联网找资料或直接自动发布吗？** 当前围绕单个视频，Agent 工具为只读；不提供跨视频知识库、联网搜索或自动发布流程。来源入口接收本地 MP4，以及独立导入 Worker 处理的 YouTube / Bilibili / 抖音公开单条视频链接，具体限制与实测状态见[链接导入指南](docs/81-视频链接导入.md)。

## 技术实现

```mermaid
flowchart TD
    UI[Vue 3 / TypeScript 工作台] --> API[Java 21 / Spring Boot]
    API --> DB[("MySQL<br/>任务 / 版本 / 调用账本")]
    API --> STORE[(视频 / 转写 / 冻结成片)]
    WORKER[Python Worker] -->|领取 / 心跳 / 提交结果| API
    WORKER --> FFMPEG[FFmpeg / ffprobe]
    WORKER --> ASR[文件 ASR]
    WORKER --> TEXT["文本模型<br/>有限重试与备用服务"]
    WORKER --> VLM["可选视觉模型<br/>按需多图观察 / 同轮请求账本"]
    WORKER --> SEARCH[BM25 / 可选本地 BGE]
    WORKER --> STORE
```

- **有依据的视频 Agent**：模型自主选择搜索转写、展开上下文、读取话题等白名单工具，在有界循环内回答；引用映射到原视频时间。采用严格 JSON 动作协议，视频依据与通用知识分别标记。
- **按需补充画面证据**：视觉模式增加关键帧和短片采样工具，由同一视觉模型观察后再决策；原始 PTS、实际图片、工具轨迹与回答引用绑定，Java 验证后提供同源截图回看。已完成给定位置的真实单图小样，完整质量评测仍待开展。
- **按画面文字定位再看图**：独立 1.5 模式冻结同任务已发布 OCR 的来源与索引摘要，Agent 可一步完成字面 AND 检索与实际取图；用原采样请求时间定位、精确有理 PTS 核对同一帧，定位文字与图片证据分别记录，复用原调用账本和重试上限。
- **离线必要证据评测**：为同一问题冻结必要原句与画面时间窗，分别核对轨迹取得、实际引用和首次取得路径；使用实际有理 PTS，区分用户定位、程序预查和模型取证。提供 JSON / HTML 报告与未标注模板，正文语义保持 N/A。[运行与口径](docs/79-Agent必要证据覆盖评测.md)。
- **两种按需定位方式**：普通要求使用 BM25 与可选 BGE 向量融合检索；回答引用剪辑直接绑定选中的发生位置和邻句，避免重新检索到另一处同词内容。
- **Java 持久调度与资源控制**：感知 Worker 能力与容量，原子领取阶段，使用租约、attempt 与 run_token 拒绝迟到结果；模型预算和调用状态持久化。
- **Kafka 阶段通知**：READY 与事务 Outbox 一起提交，broker ACK 后确认发布，Worker 持续消费并唤醒领取；保留容量释放通知、重复执行保护和低频补偿。[配置与可靠性说明](docs/80-Kafka阶段通知与可靠调度.md)
- **长视频 OCR 结果完整发布**：OCR 分析最多携带 120 帧，Java 对完整 OCR 清单单独校验容量、连续帧编号、路径与文件摘要，避免分析已完成却因通用文件数上限被拒收；其他类型仍使用原限制。[边界与验收](docs/77-OCR高帧结果发布.md)。
- **可核对的原文搜索**：独立只读接口验证 ASR 与时间轴来源，以有界分页提供原句；文件读取放在短元数据事务之外，返回前再次核来源身份，其他任务进度不会误使同一转写失效。播放器、搜索和前后文各自隔离迟到操作。
- **独立人工方案与不可变回执**：从明确选定的 ASR 起止句创建 `MANUAL_ASR` 方案，不伪造 AI 候选或规划阶段。创建、修订和导出先持久保存原 key/body，再发送业务请求；未知结果先查原回执，读取其精确修订核对 hash。确认与导出冻结来源和版本，新 head 不替换旧提交或已确认成片；多窗口本机回执按请求独立保留。
- **版本与交付来源**：自动结果、人工修订、确认版本和导出各自保留；人工选用有独立批次，与方案、原句来源及确认版本绑定；按有序区间冻结 MP4，字幕按成片时间轴映射。
- **编辑与恢复**：本机备份、保存回执核对、按任务和版本隔离迟到响应；剪辑历史仅分页读取摘要，选中后再加载完整转写与方案。
- **视频对话历史**：Java用只读一致性快照和微秒keyset游标读取摘要、批量统计轮数；全任务活动数与所选全文独立。翻页不覆盖当前稿，详情失败不隐式新建对话，旧提交按完整来源另行核对。

这些是当前实现机制，不代表独立识别准确率、吞吐量提升或付费需求已经得到验证。真实样例与合成测试的范围记录在各功能文档中。

<details>
<summary>查看离线证据评测报告（合成样例）</summary>

![必要证据组的取得、引用及首次取得路径；合成输入不代表模型效果](docs/images/readme/39-agent-evidence-evaluation.png)

运行命令、参考标注和真实文件核验见[必要证据评测指南](docs/79-Agent必要证据覆盖评测.md)。报告保留未取得的画面缺口，语义正确性显示 N/A。

</details>

### 目录

```text
backend-java/   Java 业务 API、MySQL 持久化、调度与版本管理
worker-python/  ASR、检索、Agent、FFmpeg 与计算 Worker
frontend/       Vue / TypeScript 工作台
contracts/      Java、Python、前端共同数据契约
scripts/        本机启动、依赖检查与验证脚本
fixtures/       可提交的小型合成测试样例
docs/           设计、操作细节与验收记录
```

### 继续阅读

| 主题 | 文档 |
| --- | --- |
| 话题解析与章节剪辑 | [当前需求与技术路线](docs/32-通用视频话题解析.md) |
| 视频对话与引用剪辑 | [视频 Agent](docs/45-视频对话Agent.md) · [回答原句联动剪辑](docs/58-回答原句联动剪辑.md) |
| 直接搜索和回听转写 | [只读分页、原句前后文和播放定位](docs/70-全文原句搜索与回看.md) |
| 从起止原句直接剪辑 | [独立人工方案、原提交恢复与版本交付](docs/71-按原句人工剪辑.md) |
| 粘贴链接导入视频 | [支持的来源、启动方式与真实样例](docs/81-视频链接导入.md) |
| 逐句粗剪与跨工具交接 | [时长建议、剪点试听与 OTIO 时间线](docs/83-逐句粗剪与可编辑时间线.md) |
| 按需看图与视觉证据 | [多图工具、采样边界与部署配置](docs/63-Agent按需画面观察.md) |
| 找课件、代码和图表中的字 | [画面文字检索、实际截图与来源记录](docs/78-Agent画面文字定位.md) |
| 对照文字与画面方案的必要证据 | [离线参考模板、取得与引用覆盖评测](docs/79-Agent必要证据覆盖评测.md) |
| 讨论播放器当前画面 | [附加位置、首次取帧与原位置恢复](docs/64-附加当前画面位置.md) |
| 继续讨论回答中的截图 | [按引用画面时间准备下一轮问题](docs/67-按引用画面时间继续提问.md) |
| 查找旧对话 | [轻量分页、完整详情与未决提交恢复](docs/68-轻量分页视频对话历史.md) |
| 按需剪辑与恢复 | [需求检索](docs/37-按需求检索与剪辑方案.md) · [人工核对与选用](docs/61-待核对候选人工选用.md) · [有限自动恢复](docs/38-文本请求自动恢复.md) · [保存结果核对](docs/53-剪辑方案保存结果核对.md) |
| 字幕和成片交付 | [仅 MP4 批量下载](docs/69-批量下载已完成MP4.md) · [字幕与素材包](docs/47-字幕校对与素材包.md) · [带字幕 MP4](docs/49-带字幕成片导出.md) · [竖屏柔化](docs/50-竖屏柔化背景.md) |
| 校对与本机编辑 | [批量术语校对](docs/55-字幕搜索与批量术语校对.md) · [AI 纠错建议](docs/56-AI字幕纠错建议.md) · [本机草稿](docs/54-本机草稿备份与恢复.md) |
| 调度、上传与历史 | [执行器感知](docs/36-执行器感知与资源调度.md) · [分片上传](docs/19-持久分片上传.md) · [轻量历史分页](docs/60-轻量分页剪辑历史.md) |
| 长视频 OCR | [采样与缓存预算](docs/31-OCR帧预算与长视频覆盖.md) · [高帧结果发布](docs/77-OCR高帧结果发布.md) |
| 数据契约与完整索引 | [共同契约](contracts/README.md) · [文档总览](docs/README.md) |

历史直播商品版本、CLI 实验和逐轮验收保留在文档索引中；当前工作台主线是通用长视频理解与切分。功能交互参考过 [DOVideo-AI](https://github.com/Xiaoc7r/DOVideo-AI)，具体能力与限制以本仓库实现和文档为准。

[反馈与贡献](CONTRIBUTING.md)
