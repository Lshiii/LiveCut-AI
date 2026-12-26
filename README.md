# LiveCut AI

**用一句话粗剪长视频。** LiveCut AI 从课程、访谈和直播里找出你想保留的片段。点原句回看，按句改剪点，再导出有声 MP4、字幕或可继续精剪的 OTIO 时间线。

[**试剪两小时课程**](https://lshiii.github.io/LiveCut-AI/replay.html?lang=zh-CN) · [**剪自己的视频**](https://lshiii.github.io/LiveCut-AI/local.html?lang=zh-CN) · [下载 AI 工作台](#用-docker-处理自己的视频) · [English](README.en.md)

> **示例要求**　用两分钟讲清嵌套列表的选择器和 Sass 成功提示，跳过 Bootstrap。

打开上面的课程，点 **按要求试剪**。浏览器用课程词表匹配 2,350 条英文字幕，找到两段讲解，合计 **117.230 秒**。点 **回看** 核对原句，再点 **应用到时间线**，确认替换后 **导出有声 MP4**。无需安装或密钥。也可以换个要求试试「用一分钟讲清图片替代文字，跳过猫的例子」。

[![25 秒合成样片操作演示。回看漏掉的条件，补回原句，再导出 14 秒 MP4](docs/images/readme/browser-demo-zh.gif)](https://lshiii.github.io/LiveCut-AI/?lang=zh-CN&case=short)

## 从哪里开始

- **先试一下**　[打开动图里的 25 秒样片](https://lshiii.github.io/LiveCut-AI/?lang=zh-CN&case=short)。点 `00:13.500`，选择「保留这条原句」，让 9 秒的粗剪补回一个关键条件。
- **剪本机视频**　[浏览器剪辑](https://lshiii.github.io/LiveCut-AI/local.html?lang=zh-CN)支持配套字幕或[本机 Whisper 转写](#browser-whisper)。找词、改字、导出都在本机完成。
- **已有 MP4 和 SRT**　[一条命令生成可编辑初稿](docs/rough-cut-cli.md)。无需 Docker 和数据库，默认最多调用 2 次文本模型，随后把原片和草稿一起拖进网页。
- **让 Agent 自己选段**　[下载快速启动包](https://lshiii.github.io/LiveCut-AI/livecut-workbench-fast.zip)，按 [Docker 启动指南](#用-docker-处理自己的视频)配置本地或云端模型。可上传文件，也可导入 B 站、抖音和 YouTube 的公开单条链接。

[工作台图文指南](docs/workbench-guide.md) · [免密钥 Docker 演示](#用-docker-启动) · [第一次 Agent 粗剪](#first-agent-cut) · [技术实现](#技术实现) · [预览版与校验文件](https://github.com/Lshiii/LiveCut-AI/releases/tag/v0.1.0-preview.1)

## 真实样例与实现

**[看 54 秒实剪，成功提示为什么是绿色？](https://lshiii.github.io/LiveCut-AI/replay.html?lang=zh-CN&cut=7205610-7233950%2C7245950-7271730)** 给 Agent 90 秒上限，要求讲清 Sass 继承、跳过 Bootstrap。第一段演示怎样定义公共样式。[从第二段 00:28.340 开始看](https://lshiii.github.io/LiveCut-AI/replay.html?lang=zh-CN&cut=7205610-7233950%2C7245950-7271730&at=28340)，看成功提示怎样继承样式并加上绿色背景。点 **看选段原句**，就能逐句回放或分享某一句。[查看原始要求和剪点](docs/85-剪辑候选离线对照评测.md#sass-coverage)

**同一堂课，两种选段方式。** 播放器初始展示工作台 Agent 的实测结果。它复用官方字幕和已有章节，用 **2 次文本模型请求**从 **2 小时 3 分钟**的课程里选出两个区间，时间线合计 **113.860 秒**，确认后导出 **113.917 秒** MP4。[复跑记录](docs/37-按需求检索与剪辑方案.md#whole-course-bridge-run) 里的请求不含时间戳。浏览器的「试剪两个主题」用英文关键词找到嵌套列表和 Sass 继承的入门讲解，合计 **95.900 秒**。

**试试去掉不想要的内容。** 在[课程试剪](https://lshiii.github.io/LiveCut-AI/replay.html?lang=zh-CN)中点「试剪两个主题」，切换到「选择器与成功提示 · 含排除词」。浏览器跳过含 `Bootstrap`、`orange` 或 `red instead` 的句子，保留列表选择器的差异和绿色成功提示的实现。[回放这两个区间（117.230 秒）](https://lshiii.github.io/LiveCut-AI/replay.html?lang=zh-CN&cut=4773860-4831890%2C7212530-7271730)

在 [47 分钟的带货直播回放](https://lshiii.github.io/LiveCut-AI/start.html#commerce-replay)中，要求保留两件商品的介绍和用途、去掉报价。Agent 用两次文本请求选出 **37.7 秒**内容。[查看直播粗剪实测](docs/85-剪辑候选离线对照评测.md#commerce-replay-evaluation)

<details>
<summary>更多可操作的样例，包括画面搜索、纠错、分享和 AI 对话剪辑</summary>

**[看 55 秒成片，为什么蓝色规则写在后面，Hello 仍是红色？](https://lshiii.github.io/LiveCut-AI/replay.html?lang=zh-CN&cut=4518980-4524510%2C4533930-4548320%2C4553270-4561670%2C4570580-4597380)** 在两小时的 CS50 课程中，用 `ID is Foo` 和 `flip these around` 把 2,350 条字幕缩小到 57 条。Codex 只读到英文要求和这 57 条字幕，选出 4 段，共 **55.120 秒**。网页回放这次的剪点。也可以[用自己的 AI 选段](#用自己的-ai-对话剪辑)。

**对比两个剪法。** [回放实测选段（113.860 秒）](https://lshiii.github.io/LiveCut-AI/replay.html?lang=zh-CN) · [看手动精简版（41.560 秒）](https://lshiii.github.io/LiveCut-AI/replay.html?lang=zh-CN&cut=4807910-4823690%2C7245950-7271730)。在网页修改入点和出点，点 **应用剪点** → **分享当前剪辑**，对方打开链接就能回放已应用的选段。也可直接导出有声 MP4 或 OTIO。浏览器按需读取官方原片，无需安装或密钥。 [选择本机原片编辑](https://lshiii.github.io/LiveCut-AI/local.html?lang=zh-CN&timeline=cs50) · [实测与复跑步骤](docs/37-按需求检索与剪辑方案.md#whole-course-bridge-run)

**[改两处错字，找回 11.5 秒](https://lshiii.github.io/LiveCut-AI/local.html?lang=zh-CN&sample=lesson&proof=1)**。点 **板本 · 2 处 → 应用所选替换 → 应用到时间线**。无声样片故意写错了两处「版本」，无需下载模型。

**试试字幕里找不到的字。** 搜索样片画面的 `Version gate`，回到 **00:17.500** 核对，再只保留这一段，生成 **5 秒** MP4。示例使用样片上预先提取的 OCR 文字，搜索和导出都在浏览器内完成。[打开画面文字搜索](https://lshiii.github.io/LiveCut-AI/?lang=zh-CN&mode=screen)

在线试剪使用同一份 25 秒合成课程，可打开预设候选，也可回放 DeepSeek Flash 实测选出的 **11.500 秒**区间。回放会载入那次选中的两句。原片定位、改剪和 MP4 导出在浏览器中执行，无需发起新的模型请求。 [回放 Agent 实测结果](https://lshiii.github.io/LiveCut-AI/?lang=zh-CN&case=agent)

[在 25 秒样片上按主题试剪](https://lshiii.github.io/LiveCut-AI/local.html?lang=zh-CN&sample=lesson&chat=1)

</details>

<details>
<summary>本地模型、转写断点续跑、按需视觉和人工精剪的实测</summary>

用一段 **73.470 秒、无字幕的 CS50 有声视频**跑通工作台内的免云端密钥粗剪。Worker 内的 Whisper 生成 22 条时间戳转写，云端 ASR 请求为 0。CPU 上的 Qwen3-4B 执行 2 次章节请求和 2 次粗剪请求，保留表单字段名如何对应提交值及全名字段示例，跳过占位提示和提交按钮讲解。确认后导出 **26.750 秒有声 MP4**，音视频完整解码通过。 [本地模型启动步骤](https://lshiii.github.io/LiveCut-AI/start.html#local-whisper-setup) · [真实验收与产物摘要](https://github.com/Lshiii/LiveCut-AI/actions/runs/48748326409) · [课程来源](https://cs50.harvard.edu/web/weeks/0/)

**本地转写断点续跑。** 用 CS50 语音和静音拼成一条 **16 分 13 秒**的双段测试视频。第一段写入检查点后强制停止 Worker，重启后复用原有 22 条转写，只处理第二段。合并后有 42 条时间戳转写，云端 ASR 和文本模型请求均为 0。 [真实 Whisper 重启测试](https://github.com/Lshiii/LiveCut-AI/actions/runs/48763470285)

在一条 **2 小时 3 分钟**的 CS50 课程中，转写检索没能在指定时段给出候选。程序沿原句时间补出短段，Agent 用两次文本请求和**一次视觉请求**，根据两张截图核对网页由红变蓝。人工确认后导出 **6.250 秒**样片。 [核对两张原片截图](https://lshiii.github.io/LiveCut-AI/start.html#focused-vision) · [免密钥复现取帧和导出](docs/87-按需视觉粗剪公开复现.md#local-verification) · [双候选画面对照](https://lshiii.github.io/LiveCut-AI/start.html#visual-comparison)

在 **59 分 13 秒**的 Qwen3-Embedding 课程中，人工从 7 句候选中删去两句。两个保留区间计划长 77.273 秒，实测 MP4 长 77.281 秒。[真实课程走查](docs/83-逐句粗剪与可编辑时间线.md) · [逐句剪辑的操作截图](docs/workbench-guide.md#paper-edit)

项目提供[双模型剪辑核对流程](docs/84-多模型剪辑核对.md)和[离线评测](docs/85-剪辑候选离线对照评测.md)。评测可复跑必留原句覆盖、排除项命中和人工核对量。Java 负责阶段领取、租约、资源容量和模型预算，Python Worker 处理转写、检索及 FFmpeg 导出。[调度实现](docs/86-容量感知阶段领取.md) · [技术实现](#技术实现)

新纯文本问答默认按问题分项核对并补取有界相邻原句；回答引用剪辑也扩大了锚点前后的解释范围。旧任务和未决提交保持原版本，仍需核对候选后确认导出。版本、预算与真实复测边界见[问答覆盖与锚点上下文补全](docs/82-问答覆盖与锚点上下文补全.md)。

</details>

<details>
<summary>工作台功能与操作入口</summary>

支持 YouTube、Bilibili 和抖音公开单条链接。Bilibili 和抖音已有真实导入走查，实际可用性取决于站点与网络。YouTube 链接附带一条可确认的公开创作者字幕时，可直接选用它来创建分析。分析围绕单条视频，也支持语音转写、本地 OCR 或按需视觉证据。 [链接导入与实测](docs/81-视频链接导入.md) · [能力边界](#常见问题与能力边界)

首次打开可将 MP4 拖入中央区域，也可点 **从链接导入**。从素材库选中已解析的视频后，点 **生成一条粗剪** 进入整片剪辑，或点 **按需求找片段** 查找独立候选。也可以点 **按原句选片段** 自己圈选范围。点击监看器的时间码，输入 `12:30.125` 并回车可精确定位。在素材页和剪辑要求间切换会记住当前素材的位置。

导入视频后，选择 **按要求粗剪**，写下要保留和跳过的内容，核对预算后点击 **生成粗剪草稿**。[快速粗剪](docs/37-按需求检索与剪辑方案.md#quick-cut) 先在本地建立全片原句索引，跳过逐段生成章节。粗剪默认最多 2 次文本请求，包含重试。语音转写单独计数，有配套字幕时可以跳过。已在分析的视频也可从 **任务详情** 预约。收到保存确认后可以关闭网页。工作台和执行器继续运行时，分析完成便会开始粗剪。回来后在素材库选中原视频，从 **粗剪预约** 查看原任务进度或打开对应的候选，核对片段再导出。 [粗剪预约与恢复](docs/37-按需求检索与剪辑方案.md#deferred-rough-cut)

| 你想做什么 | 使用入口 | 指南 |
| --- | --- | --- |
| 已有本地视频或公开视频链接 | **上传视频 / 链接导入** | [选择视频并创建分析](docs/workbench-guide.md#1-选择视频并创建分析) |
| 先看整段视频讲了哪些内容 | **话题切分**：选择、编辑、拆分或补充章节 | [按章节剪辑](docs/workbench-guide.md#2-按章节浏览与剪辑) |
| 记得某个词，想直接回到那句话 | **原句搜索**：文字 / 时间搜索、分页、前后文和复制引用 | [搜索与回看原句](docs/workbench-guide.md#原句搜索直接找词与时间) |
| 已选好起止原句，直接保留这一段 | **按原句选片段 → 起句 / 止句 → 核对所选片段** | [按原句人工剪辑](docs/workbench-guide.md#manual-asr-clips) |
| 先提问，再追到具体位置 | **视频对话**：回答引用回看、选择原句送去剪辑 | [问视频与按引用剪辑](docs/workbench-guide.md#3-向视频提问并按回答原句剪辑) |
| 把有用的问答保存为资料 | 回答下的 **学习笔记**：复制文字或下载含图 ZIP | [保存问答笔记](docs/workbench-guide.md#保存本轮学习笔记) |
| 已经知道自己想剪什么 | **按需剪辑**：输入要求，获取候选和排除依据 | [按需求找片段](docs/workbench-guide.md#4-用自然语言找片段) |
| 粗剪后想精调接缝 | **核对方案 → 人工精剪**，沿底部成片时间线选段，调整入点、出点并试听 | [逐句粗剪与剪点试听](docs/workbench-guide.md#paper-edit) |
| 修正成片字幕并交付 | 成片上的 **校对字幕** | [字幕与成片交付](docs/workbench-guide.md#8-校对字幕并确认版本) |
| 换设备前保留未完成编辑 | **下载当前草稿 / 导入备份文件** | [历史与草稿恢复](docs/workbench-guide.md#history-and-drafts) |
| 一次下载多个已完成视频 | 成片区的 **仅 MP4 ZIP** | [选择成片并下载](docs/workbench-guide.md#7-查看和下载生成的-mp4) |
| 任务等待或失败 | **任务详情**与执行器状态 | [进度与恢复](docs/workbench-guide.md#task-status-and-recovery) |

确认后可在 **人工精剪** 中拖动入点、出点并试听衔接，直接导出套用当前剪点的 MP4，或下载 OTIO 交给支持该格式的剪辑器。已确认的粗剪方案支持独立 MP4、画幅设置、字幕校对与烧录、批量下载。

截图取自实际运行的开发样例，输入框与本机草稿用于演示填写方式。仓库不附带这些视频、转写或模型响应。按照[本地启动](#本地启动)打开工作台后，上传 MP4 或导入一条公开视频链接即可开始。

工作台界面打磨参考了 Damir Sokolovsky 的 [unslop](https://github.com/heydamir/unslop)（CC BY 4.0）。

</details>

<details>
<summary>视频从导入到交付的流程图</summary>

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

</details>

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

浏览器用 CPU 按段处理，每段最多 30 秒，可能比播放更慢。中途停止或失败后，留在当前页可以从未完成段继续。刷新或换片会清空这次进度。单次范围最多 150 分钟，字幕最多 10,000 条、1 MiB。建议使用能解码原片音轨的桌面浏览器。[离线准备和模型校验](frontend/preview/README.md)

**按主题粗剪**

点 **开始粗剪**，每行填一个字幕里出现过的主题，最多 5 个，设定 1–180 秒的总上限，再点 **生成粗剪**。例如把「鱼排」和「玉米油」分两行写。浏览器按主题平分时长，按原片顺序合并重复区间，不调用模型。每个主题最多给出 3 个备选。未命中的词会单独标出，在本机剪辑页，点同音词或英文拼写建议可以回听原句，逐条勾选要改的字幕。搜价格时会核对完整数字和指定的单位，找不到时可筛选含数字的字幕。

**校对原片字幕** 支持单句修改和批量替换。确认后会按原主题和时长重新选段，保留时间线上的剪点。最近 5 次改字可在本页撤销。离开前下载原片 SRT 或保存草稿。[匹配规则与限制](frontend/preview/README.md#proof)

想跳过抽奖或报价时，在 **跳过含这些词的句子** 中每行填一个原词，最多 5 个。也可以在主题下方加一行 `跳过抽奖、154.9`。点 **查看跳过的原句**，通过时间码核对原片。排除词按字幕字面匹配，写「报价」不会自动过滤只读了数字的句子。未命中时请换成字幕里的说法。

点 **查看字幕与调整剪点**，可以按句补上下文、去掉首尾闲聊。调整会保留命中原句，避开排除项和相邻片段，并遵守总上限。点 **应用到时间线** 后可以撤销。手动改时间时仍需自己检查。需要判断同义词或复杂条件时，可用下面的对话剪辑。

#### 用自己的 AI 对话剪辑

1. 打开视频和配套字幕，点 **开始粗剪**，描述想保留的内容并设置时长上限。字幕很长时可填 1–5 个关键词，每行一个，包含命中句前后约 30 秒的上下文。换题时记得修改或清空关键词。如果所有主题都有候选，清空关键词后可以勾选「只给 AI 当前选段和前后各 30 秒的字幕」。
2. 点 **生成 AI 提示词**，检查字幕范围，再复制到 AI 对话或下载 TXT。网页不会自动上传视频和字幕。主动发给外部 AI 时，对方会收到要求和提示词内的字幕。
3. 将 AI 输出的 JSON 贴回，点 **核对选段**，逐段回看再应用。最多保留 12 段，合计不超过 180 秒。旧提示词的回复、跨过省略字幕的选段、重叠或超时的区间都会被拒绝。
4. 应用后可以撤销，也可继续微调入点和出点，再导出 MP4、SRT 或 OTIO。需要后台转写或直接调用文本模型时，请使用[完整工作台](#用-docker-处理自己的视频)。

点击监看器下的原片时间码，输入 `1:29:35.800` 这样的时间后点 **跳转** 或按 Enter，再用 **−1 秒**、**+1 秒** 微调播放位置并设剪点。回看原片或点击字幕时，成片预览仍保留自己的位置。首次点 **预览成片** 会从第一个保留区间开始，要从中间回看可以直接拖动成片时间轴。

有字幕时，可以添加 UTF-8 SRT 或 WebVTT（最多 10,000 条，原文件与转换后的 SRT 各不超过 1 MiB），在 **按字幕** 模式下搜索原句。拖动原片进度条，点 **定位到播放处** 可直接翻到当前原句。

点 **看上下文**，在首句点 **从这里选**，翻到末句点 **选到这里**。核对新增句数和成片时长后，点 **保留这些字幕**。两个端点之间未命中搜索词的字幕也会保留。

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

可同时选择或拖入 **一个 MP4 和一份配套字幕**。上传完成后，工作台会把字幕带到「已有字幕」，核对后填写要求，点击「生成粗剪草稿」。也可以先上传 MP4，再选择字幕。字幕支持 UTF-8 `.srt` 或 `.vtt`，文件上限 1 MiB。WebVTT 会在浏览器转成纯文本 SRT，保留原句时间码。时间码需与原片对齐，按顺序排列且互不重叠。有音轨的视频和无音轨录屏都可使用。章节分析和粗剪使用文本模型，语音转写调用额度为 0。无音轨原片导出的 MP4 和 OTIO 时间线只含画面轨道。 [剪辑流程](docs/37-按需求检索与剪辑方案.md#从已有字幕开始)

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

1. 首次分析时，在「已有字幕」下核对配套 SRT，选「只分析章节」并点「生成完整章节」，等待解析完成。若字幕尚未选用，点击「使用样片字幕」。语音转写调用额度为 0。已有用配套字幕完成的分析时，可直接进入下一步。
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

[打开完整工作台指南](docs/workbench-guide.md)，或直接跳到需要的操作。

- **开始**　<a id="1-选择视频并创建分析"></a>[导入视频](docs/workbench-guide.md#1-选择视频并创建分析) · <a id="原句搜索直接找词与时间"></a>[搜索原句](docs/workbench-guide.md#原句搜索直接找词与时间) · <a id="manual-asr-clips"></a><a id="按原句人工剪辑直接保留连续区间"></a>[按原句选段](docs/workbench-guide.md#manual-asr-clips) · <a id="2-按章节浏览与剪辑"></a>[按章节剪辑](docs/workbench-guide.md#2-按章节浏览与剪辑)
- **问答**　<a id="3-向视频提问并按回答原句剪辑"></a>[从回答剪辑](docs/workbench-guide.md#3-向视频提问并按回答原句剪辑) · <a id="structured-evidence"></a><a id="分项证据回答区分原话画面与推断"></a>[区分证据](docs/workbench-guide.md#structured-evidence) · <a id="证据核查摘要确认本轮实际查过什么"></a>[核查摘要](docs/workbench-guide.md#证据核查摘要确认本轮实际查过什么) · <a id="回答前核对讲者原句"></a>[预查原句](docs/workbench-guide.md#回答前核对讲者原句)
- **追问**　<a id="按画面上的文字找图"></a>[搜画面文字](docs/workbench-guide.md#按画面上的文字找图) · <a id="按回答中的截图继续提问"></a>[追问截图](docs/workbench-guide.md#按回答中的截图继续提问) · <a id="模型已回答却校验失败复用已收回答"></a>[恢复回答](docs/workbench-guide.md#模型已回答却校验失败复用已收回答) · <a id="保存本轮学习笔记"></a>[保存笔记](docs/workbench-guide.md#保存本轮学习笔记)
- **剪辑**　<a id="4-用自然语言找片段"></a>[描述要求](docs/workbench-guide.md#4-用自然语言找片段) · <a id="5-核对候选保存并确认"></a>[核对候选](docs/workbench-guide.md#5-核对候选保存并确认) · <a id="paper-edit"></a><a id="逐句粗剪与剪点试听"></a>[试听剪点](docs/workbench-guide.md#paper-edit) · <a id="6-按文字选择准确的起止原句"></a>[调整起止句](docs/workbench-guide.md#6-按文字选择准确的起止原句)
- **字幕**　<a id="8-校对字幕并确认版本"></a>[校对字幕](docs/workbench-guide.md#8-校对字幕并确认版本) · <a id="9-批量修正重复错词"></a>[批量替换](docs/workbench-guide.md#9-批量修正重复错词) · <a id="10-让-ai-提出字幕纠错建议"></a>[AI 纠错](docs/workbench-guide.md#10-让-ai-提出字幕纠错建议) · <a id="11-生成真正带字幕的-mp4"></a>[烧录字幕](docs/workbench-guide.md#11-生成真正带字幕的-mp4)
- **导出与恢复**　<a id="7-查看和下载生成的-mp4"></a>[下载 MP4](docs/workbench-guide.md#7-查看和下载生成的-mp4) · <a id="12-下载字幕和素材包"></a>[下载素材包](docs/workbench-guide.md#12-下载字幕和素材包) · <a id="history-and-drafts"></a>[恢复草稿](docs/workbench-guide.md#history-and-drafts) · <a id="task-status-and-recovery"></a>[排查任务失败](docs/workbench-guide.md#task-status-and-recovery)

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

[反馈与贡献](CONTRIBUTING.md) · [第一次贡献网页试剪案例](CONTRIBUTING.md#browser-demo)
