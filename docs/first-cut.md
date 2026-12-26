# 从 2 小时的 CS50 课程剪出 1 分 57 秒

[播放并修改样片](https://lshiii.github.io/LiveCut-AI/replay.html?lang=zh-CN&cut=4730610-4751050%2C4773860-4807910%2C4812280-4823690%2C7217360-7226210%2C7238090-7280330) · [English](#english) · [返回项目](../README.md)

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

## 怎么复现

- **核对固定结果**　[回放 5 个区间](https://lshiii.github.io/LiveCut-AI/replay.html?lang=zh-CN&cut=4730610-4751050%2C4773860-4807910%2C4812280-4823690%2C7217360-7226210%2C7238090-7280330)，点 **看选段原句** 可核验 36 条字幕。网络无法访问 CS50 时，可[试剪内置的无声示例](https://lshiii.github.io/LiveCut-AI/local.html?lang=zh-CN&sample=lesson&keep=same-schema%2Cnew-schema)。
- **重新让模型选**　按 [命令行指南](rough-cut-cli.md) 准备原片、同名字幕和文本模型，把上面的完整英文要求传给 `--brief`。这会产生新的模型请求，剪点可能变化。
- **比较两次运行**　[早期两段版](https://lshiii.github.io/LiveCut-AI/start.html#whole-course-cut)复用了 14 条章节回复，选段共 113.860 秒。两次运行的检索输入不同，不能据此判断哪种配置普遍更好。另见[离线评测与失败样例](85-剪辑候选离线对照评测.md)。

<a id="english"></a>

## Two hours of CS50 in under two minutes

[Play the five clips](https://lshiii.github.io/LiveCut-AI/replay.html?lang=en&cut=4730610-4751050%2C4773860-4807910%2C4812280-4823690%2C7217360-7226210%2C7238090-7280330) · [Run the CLI](rough-cut-cli.md#english) · [Back to the project](../README.en.md)

The player streams Brian Yu’s [CS50 Web lecture](https://cs50.harvard.edu/web/weeks/0/) and English captions from the official source after you press play. The edit retains five intervals from the lecture, in order. See the [course license](https://cs50.harvard.edu/web/license/) for attribution and sharing terms. Opening the replay makes no model calls.

**What to listen for.** Play from three seconds before clips 2 and 5. Both open with a contrast. The cut explains child and descendant selectors, then shows how a success message inherits shared properties and adds a green background. Extending clip 4 to `02:00:38.090` restores more of the shared style definition, but costs 11.880 seconds and puts the cut over budget.

**What the agent saw.** The [exact English prompt](#实际提交的要求) contains no timestamps. The [table](#原片到时间线) gives the source times, cue IDs and durations. LiveCut indexed 2,350 existing captions into 48 passages and used BM25 retrieval. The planner made two live `deepseek-flash` calls with protocol 39 and `rough-cut-clips-v7`. No speech recognition, chapter generation or vision calls were needed.

**What needed review.** The initial selection lasted 136.290 seconds. LiveCut trimmed within the selected intervals to 116.990 seconds, dropping seven cited cues. The result remains marked `NEEDS_REVIEW`. Four of the five reference intervals are present in full. The shared style definition is shorter, with the inherited properties explained later. The cut did not overlap the marked exclusions. These observations describe one run.

**What we verified.** Replaying the two saved responses through the workbench and CLI yielded the same intervals. The downloaded browser edit rendered locally to 117.084 seconds. The course player exported a 116.992-second MP4 from the official source. Both files decoded fully with H.264 video and AAC audio. Their SRT exports were byte-identical and their OTIO tracks used the same source ranges. Rerunning a model can produce a different cut. [Compare the earlier two-clip run](https://lshiii.github.io/LiveCut-AI/start.en.html#whole-course-cut).
