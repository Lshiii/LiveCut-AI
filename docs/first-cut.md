# 从 2 小时的 CS50 课程剪出 1 分 57 秒

[播放并修改样片](https://lshiii.github.io/LiveCut-AI/course.html) · [English](#english) · [返回项目](../README.md)

这是一次真实的选段记录。点播放时，浏览器从 CS50 读取课程视频与英文字幕，按 5 个时间区间连播。页面不发起模型请求。没有密钥也可以回听接点、改剪点、下载成片字幕和 OTIO。在支持 WebCodecs 和相应编码器的浏览器里，还可以导出有声 MP4。

## 先听两个接点

- 在第 2 段点 **从接点前 3 秒听**。上一段交代了嵌套结构，下一段从转折开始。听听从介绍列表直接跳到限制选择器，是否漏了比较对象。
- 在第 5 段点同一个按钮。讲者从通用定义跳到各类提示的区别，随后举例说明如何继承样式，再把背景改成绿色。想保留完整的公共属性说明，可在 **在网页改剪点** 中把第 4 段的出点延长到 `02:00:38.090`，应用后回听。这样会增加 11.880 秒，超过两分钟，需再从其他段落取舍。
- **恢复这条样片** 会回到这次记录的 5 段。只要改动一个剪点，页面就不再把调整后的选段标成原测试结果。分享链接只保存课程选段、语言和可选的起播位置。

## 实际提交的要求

> Make one beginner-friendly recap in at most 2 minutes. Keep the nested list example that explains which items ul > li and ul li match, then keep the Sass success-message example that explains how it inherits shared message styles and sets its own background color. Keep the original order. Skip the Bootstrap section, the separate warning and danger examples, and the course recap.

这段要求没有提供时间码。首页的一句话是便于阅读的概括。用简短中文要求测试[课程词表匹配](https://lshiii.github.io/LiveCut-AI/replay.html?lang=zh-CN)会得到另一份草稿。

## 原片到时间线

| 主题 | 原片时间 | 官方字幕序号 | 保留时长 | 核对内容 |
| --- | --- | --- | ---: | --- |
| 嵌套列表 | 01:18:50.610 – 01:19:11.050 | 1508–1513 | 20.440 s | 有序列表和子列表 |
| 直接子项 | 01:19:33.860 – 01:20:07.910 | 1521–1530 | 34.050 s | `ul > li` 如何限制选择范围 |
| 所有后代 | 01:20:12.280 – 01:20:23.690 | 1532–1535 | 11.410 s | 去掉大于号后的区别 |
| 共享样式 | 02:00:17.360 – 02:00:26.210 | 2286–2287 | 8.850 s | 用百分号定义可复用的占位符 |
| 成功提示 | 02:00:38.090 – 02:01:20.330 | 2293–2306 | 42.240 s | 继承字体、边框等属性，设置绿色背景 |

[Brian Yu 讲授的 CS50 Web，Week 0](https://cs50.harvard.edu/web/weeks/0/) · [课程许可 CC BY-NC-SA 4.0](https://cs50.harvard.edu/web/license/) · [官方 360p 原片](https://cdn.cs50.net/web/2020/spring/lectures/0/lecture0-360p.mp4) · [英文字幕](https://cdn.cs50.net/web/2020/spring/lectures/0/lang/en/lecture0.srt)。以上为选段和拼接说明。课程内容的归属、使用和再发布请遵守课程许可。

## 本次运行记录

1. **定位。** 原片长 2:03:31.625，使用 2,350 条现成字幕。[本地索引](../worker-python/src/livecut/transcript_index.py)生成 48 组定位提示，检索使用 BM25。没有调用 ASR、章节生成或视觉服务。
2. **选段。** Python 选段器向 `deepseek-flash` 发起两次真实请求，使用协议 39、`rough-cut-clips-v7`，先拆目标，再选原句。初稿合计 136.290 秒，超过 120 秒。
3. **压缩和复核。** [时长处理](../worker-python/src/livecut/rough_cut_compaction.py)在模型选中的范围内，按字幕边界收短，去掉 7 条被引用的原句，成片时间线为 **116.990 秒**。状态为 `NEEDS_REVIEW`。工作台等待人工选用，未替用户确认。
4. **对照。** 5 组参考区间中有 4 组完整落在选段内。公共样式原本标在 02:00:17.360–02:00:38.090，这里只保留了开头，后面从成功提示段补到了继承的属性。没有与预标的 Bootstrap、警告和危险示例、课程回顾区间重叠。第 2、5 段的转折仍需试听。标题、提示和试听位置是对这次结果的编辑说明。
5. **交付。** 在隔离的 Java 工作台和 CLI 中复用两次模型回复，重新运行检索、结果校验和时间线生成。保存的 5 个区间一致。再用网页下载草稿、字幕与 OTIO，运行 `render-draft` 得到 117.084 秒的 MP4。独立的课程回放页从官方原片按需取数，导出 116.992 秒的 MP4。两份均为 H.264 + AAC，640 × 360，完整解码通过。两端的 SRT 逐字节一致，OTIO 音视频轨道的源区间一致。编码按帧和音频采样对齐，容器时长会有小幅差异。

该记录只描述这一条输入。不同模型、提示、ASR 误差和服务状态可能改变结果。两次请求是这次的实际用量，不能用来推算任意长视频的总成本。

<a id="restore-context"></a>

## 如果把前一句补回来呢？

把上面这份初稿与同一原片拖入[本机编辑器](https://lshiii.github.io/LiveCut-AI/local.html?lang=zh-CN)，在播放器下点 **检查接点**。每次从原初稿开始对比。

| 接点 | 提前入点 | 新总长 | 超出两分钟 |
| --- | ---: | ---: | ---: |
| 第 1 → 2 段 | 19.760 秒 | 02:16.750 | 16.750 秒 |
| 第 4 → 5 段 | 4.140 秒 | 02:01.130 | 1.130 秒 |

第 2 段的前提横跨 6 条字幕，只补紧邻一条会从半句话开始。第 5 段的前文短得多，仍会超时。可以点 **试听补回后** 再决定。测试时只确认补回第 5 段，下载草稿后用 `render-draft` 导出有声 MP4，编码后 121.250 秒。撤销后草稿恢复。上方在线回放仍是 116.990 秒的原草稿。

## 怎么复现

- **核对固定结果**　[回放 5 个区间](https://lshiii.github.io/LiveCut-AI/course.html)，点 **看选段原句** 可核验 36 条字幕。网络无法访问 CS50 时，可[试剪内置的无声示例](https://lshiii.github.io/LiveCut-AI/local.html?lang=zh-CN&sample=lesson&keep=same-schema%2Cnew-schema)。
- **重新让模型选**　按 [命令行指南](rough-cut-cli.md) 准备原片、同名字幕和文本模型，把上面的完整英文要求传给 `--brief`。这会产生新的模型请求，剪点可能变化。
- **比较两次运行**　[早期两段版](https://lshiii.github.io/LiveCut-AI/start.html#whole-course-cut)复用了 14 条章节回复，选段共 113.860 秒。两次运行的检索输入不同，不能据此判断哪种配置普遍更好。另见[离线评测与失败样例](85-剪辑候选离线对照评测.md)。

<a id="video-only"></a>

## 只有 MP4，能把规则和画面剪到一起吗？

[播放 59.65 秒样片](https://lshiii.github.io/LiveCut-AI/minute.html) · [看同一要求下的助手三段版](https://lshiii.github.io/LiveCut-AI/replay.html?lang=zh-CN&cut=5309760-5315590%2C5328340-5366460%2C5375800-5388700) · [自己试一遍](rough-cut-cli.md#local-speech)

> 用不超过 60 秒讲清网页缩窄为什么会从红色变成蓝色，保留 600 和 599 像素两个条件，再展示页面变化。

从同一门课的原始 MP4 开始，没有提供字幕、时间码、章节或原句编号。先听恰好 600 像素时是哪种颜色，再看第 49 秒左右的页面。

点 **对比两种剪法**，听听第 37.99 秒的接点。**听当前接点** 从前 3 秒跳到后 3 秒，**听补回后** 会多播 8.4 秒打开文件的过程。补回后全片 68.05 秒，超过要求 8.05 秒。可点 **返回成片** 保持原样，或 **确认补回** 后再微调。补回和撤销只改本页时间线。

| 选段 | 原片时间 | 本机转写序号 | 成片位置 |
| --- | --- | --- | --- |
| 讲解最小宽度 600、最大宽度 599 | 01:28:48.150 – 01:29:26.140 | 1496–1504 | 00:00.000 |
| 由红变蓝的窗口缩放演示 | 01:29:34.540 – 01:29:56.200 | 1508–1513 | 00:37.990 |

1. 本机运行 SenseVoiceSmall。477 个音频窗口生成 2,079 条英文字幕，建立 48 个可检索段落。两次 `deepseek-flash` 文本请求分别拆解要求、选择原句。没有发送画面或音频。
2. 模型选了 56.40 秒的讲解和 21.66 秒的演示。旧的超时处理只保留了第一段。我们修正了过渡语判断与时长组合，**用保存的两次回复离线重放**，没有重采样。新规则跳过开场的 18.41 秒，两个选段都在模型给出的范围内。模型新选的结果可能不同。
3. 命令行和独立工作台都得到 59.65 秒的待核对草稿。抽查本机渲染的 MP4，约在第 38 秒出现红色页面、48.8 秒首次变蓝。音视频都能解码。首句直接进入举例，省略了部分语法背景，片尾还有颜色反复切换，建议回听。

网页按上述剪点播放 [CS50 官方原课](https://cs50.harvard.edu/web/weeks/0/)，展示和导出的是课程官方字幕。它的编号、文字和边界会与本机识别略有差异。参见[课程署名与许可](https://cs50.harvard.edu/web/license/)。区间配对使用[文本规则](37-按需求检索与剪辑方案.md)，实际画面在剪辑后另行核对。

**既想保留操作，又要控制在一分钟内怎么办？** [补回后连续播放 68.05 秒](https://lshiii.github.io/LiveCut-AI/replay.html?lang=zh-CN&cut=5328150-5396200)，导出区会提醒超出原要求 8.05 秒。[打开 59.03 秒的人工精剪](https://lshiii.github.io/LiveCut-AI/replay.html?lang=zh-CN&cut=5328150-5364870%2C5366240-5388550)，听听从蓝色规则到打开文件是否顺畅。这版手动去掉 1.37 秒插入语和停顿，再去掉结尾 7.65 秒重复演示。原片区间为 01:28:48.150–01:29:24.870 和 01:29:26.240–01:29:48.550。两个版本可以分别打开，互不覆盖。

官方字幕与这两段共相交 18 条，其中首尾只剩 190 和 80 毫秒。网页播放和 SRT 默认保留 16 条，点「看选段原句」仍可查到全部 18 条，也可勾选保留这两条残句。补回打开文件的过程后，默认保留 19 条。视频和时间线不受字幕显示选项影响。

<a id="english"></a>

## Two hours of CS50 in under two minutes

[Play the five clips](https://lshiii.github.io/LiveCut-AI/course.en.html) · [Run the CLI](rough-cut-cli.md#english) · [Back to the project](../README.en.md)

The player streams Brian Yu’s [CS50 Web lecture](https://cs50.harvard.edu/web/weeks/0/) and English captions from the official source after you press play. The edit retains five intervals from the lecture, in order. See the [course license](https://cs50.harvard.edu/web/license/) for attribution and sharing terms. Opening the replay makes no model calls.

**What to listen for.** Play from three seconds before clips 2 and 5. Both open with a contrast. The cut explains child and descendant selectors, then shows how a success message inherits shared properties and adds a green background. Extending clip 4 to `02:00:38.090` restores more of the shared style definition, but costs 11.880 seconds and puts the cut over budget.

**What the agent saw.** The [exact English prompt](#实际提交的要求) contains no timestamps. The [table](#原片到时间线) gives the source times, cue IDs and durations. LiveCut indexed 2,350 existing captions into 48 passages and used BM25 retrieval. The planner made two live `deepseek-flash` calls with protocol 39 and `rough-cut-clips-v7`. No speech recognition, chapter generation or vision calls were needed.

**What needed review.** The initial selection lasted 136.290 seconds. LiveCut trimmed within the selected intervals to 116.990 seconds, dropping seven cited cues. The result remains marked `NEEDS_REVIEW`. Four of the five reference intervals are present in full. The shared style definition is shorter, with the inherited properties explained later. The cut did not overlap the marked exclusions. These observations describe one run.

**What we verified.** Replaying the two saved responses through the workbench and CLI yielded the same intervals. The downloaded browser edit rendered locally to 117.084 seconds. The course player exported a 116.992-second MP4 from the official source. Both files decoded fully with H.264 video and AAC audio. Their SRT exports were byte-identical and their OTIO tracks used the same source ranges. Rerunning a model can produce a different cut. [Compare the earlier two-clip run](https://lshiii.github.io/LiveCut-AI/start.en.html#whole-course-cut).

<a id="video-only-en"></a>

In the [local editor](https://lshiii.github.io/LiveCut-AI/local.html?lang=en), **Check joins** lets you compare the original and extended cuts. The lead-in to clip 2 spans six captions and would add 19.76 seconds. Moving only clip 5 back by 4.14 seconds brings the cut to 121.13 seconds, already over budget. We rendered that variant locally and verified undo. The linked replay keeps the original five ranges.

## From MP4 to a rule and a demonstration

[Play the 59.65-second edit](https://lshiii.github.io/LiveCut-AI/minute.en.html) · [Compare a three-clip edit with frame checks](https://lshiii.github.io/LiveCut-AI/replay.html?lang=en&cut=5309760-5315590%2C5328340-5366460%2C5375800-5388700) · [Transcribe your recording](rough-cut-cli.md#speech-en)

We supplied the lecture MP4 and [one Chinese brief](#video-only) asking for the 600 and 599 pixel thresholds and a demonstration in 60 seconds. Listen for the color at exactly 600 pixels, then watch the change at about 0:49. Playback uses the original video and CS50 captions. Caption numbering and timing differ from the local transcript in the table.

Choose **Compare cuts** at 00:37.990. The current join jumps over 8.4 seconds of opening the file. **With context** includes that step and brings the cut to 68.05 seconds. **Back to cut** leaves the edit alone. **Restore footage** changes the timeline and lets you undo the change.

The first and last CS50 captions overlap the cut by only 190 ms and 80 ms. The player and SRT omit those fragments by default, leaving 16 captions for the original cut and 19 after restoring the footage. Open **Read transcript** to inspect or include the fragments. This does not change the media or OTIO.

SenseVoiceSmall ran locally over 477 windows, producing 2,079 cues. The planner indexed 48 passages and made two live text requests. Its selections totaled 78.06 seconds. The old fallback dropped the demonstration. We revised the timing logic and **replayed the saved replies offline**. The CLI and workbench both retained 37.99 seconds of explanation and all 21.66 seconds of the demonstration. Source times are [above](#video-only).

The result needs review. The edit drops some syntax at the start, skips opening the file and keeps repeated changes at the end. We checked the red and blue frames in the rendered MP4 separately. The planner only saw text. A fresh model run may select different excerpts.

Compare the [continuous 68.05s take](https://lshiii.github.io/LiveCut-AI/replay.html?lang=en&cut=5328150-5396200) with a [59.03s manual edit](https://lshiii.github.io/LiveCut-AI/replay.html?lang=en&cut=5328150-5364870%2C5366240-5388550). Both show the instructor opening the file. To fit the one-minute brief, a human editor can remove the 1.37s aside and pause, then end after the first change to blue, saving another 7.65s. The export area flags any excess over a known limit. It leaves your selection intact.
