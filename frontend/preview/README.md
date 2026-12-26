# LiveCut AI 浏览器试剪

浏览器试剪共用工作台的成片时间轴、区间映射和连续预览逻辑。`index.html` 的候选、复核和台词来自固定合成样例。保留或移除原句会更新当前链接，刷新或在另一个浏览器打开可以恢复同一套时间区间。完整工作台的 FFmpeg 导出见[免模型密钥演示](../../README.md#用-docker-启动)。

分享链接带上语言和示例候选。修改过的版本还会带上当前保留的原句标识。切换语言会保留编辑。点 **重置演示** 会恢复当前模式的默认时间轴，原句模式为 9 秒，画面文字模式从空白开始。[默认候选](https://lshiii.github.io/LiveCut-AI/?lang=en&case=short) · [补齐条件后的 14 秒版本](https://lshiii.github.io/LiveCut-AI/?lang=en&case=short&keep=stale-while-refresh%2Cbackground%2Csame-schema)

在时间轴下点击 **生成 MP4**，浏览器会下载并校验固定样片，再用当前保留区间生成 `livecut-demo.mp4`。样片没有音轨，成片沿用样片画面中的字幕。浏览器缺少 H.264 编码支持时，可以下载时间线 ZIP。

点 **继续精剪这份样片**，可把当前选段直接放进本机编辑器的时间选段，微调起止时间，再导出。编辑器验证随页面发布的样片，并带入它的配套字幕。链接只包含固定样片的原句标识；自己的视频仍通过本机文件选择器打开。

## 分享课程剪辑 / Share a course cut

[CSS 和 Sass 五段版](https://lshiii.github.io/LiveCut-AI/course.html) · [讲解加演示](https://lshiii.github.io/LiveCut-AI/minute.html) · [Five clips](https://lshiii.github.io/LiveCut-AI/course.en.html) · [Rule and demo](https://lshiii.github.io/LiveCut-AI/minute.en.html)

点 **分享当前剪辑**，收件人可继续改剪点。分享某句保留成片内的毫秒位置，例如[从 49 秒看页面变蓝](https://lshiii.github.io/LiveCut-AI/minute.html?at=49000)。页面不会自动播放。旧链接仍能打开。剪点改变后，链接会携带原片区间，不含剪辑要求或原片地址。自定义剪辑使用通用封面。

**Share this cut** keeps the applied intervals. A [timestamped link](https://lshiii.github.io/LiveCut-AI/minute.en.html?at=49000) also keeps the position within the edit. Your brief and video URL stay out of the link. Only exact published ranges use the named pages and their covers. Anyone with the link can play and adjust the cut.

## 接点对比 / Compare cuts

打开[一分钟样片](https://lshiii.github.io/LiveCut-AI/minute.html)，点「对比两种剪法」。当前接点前后各播 3 秒，补回版会连续播放中间略掉的 8.4 秒。对比时不会改动分享链接，退出后仍然使用已应用的剪点。「确认补回」会把相邻两段连成一段，总长从 59.65 秒变成 68.05 秒。可逐次撤销，也可以单独微调。

只有 30 秒以内的间隔提供整段补回。超过剪辑要求会显示差额，超过网页的 3 分钟上限只能试听。有尚未应用的手动剪点时先处理该修改。刷新后按链接打开最后应用的时间线，不保留撤销记录。

当原要求中的时长上限已知，课程回放和本机编辑器的导出区会持续提示已应用成片的超出时长。比如[完整操作](https://lshiii.github.io/LiveCut-AI/replay.html?lang=zh-CN&cut=5328150-5396200)超出 8.05 秒，可在新标签页打开[59.03 秒人工版](https://lshiii.github.io/LiveCut-AI/replay.html?lang=zh-CN&cut=5328150-5364870%2C5366240-5388550)对照。也可以继续调剪点或按当前长度导出。自定义链接只分享剪点，重新打开后仅已知样片能还原原定时长。

Open the [one-minute cut](https://lshiii.github.io/LiveCut-AI/minute.en.html) and choose **Compare cuts**. Switch between three seconds on each side of the join and a continuous preview that includes the missing 8.4 seconds. **Restore footage** merges both clips into a 68.05-second interval. You can undo each restore until you leave or apply a different edit. Gaps up to 30 seconds can be compared. The player flags time over the brief and prevents restores that exceed the three-minute export limit.

Both editors flag the extra time near export when the brief has a known duration. The [continuous take](https://lshiii.github.io/LiveCut-AI/replay.html?lang=en&cut=5328150-5396200) runs 8.05 seconds over. Open the [59.03-second manual edit](https://lshiii.github.io/LiveCut-AI/replay.html?lang=en&cut=5328150-5364870%2C5366240-5388550) in a separate tab to compare. Custom links only carry the edit, so only recognized examples can recover the original time limit on reload.

### 剪点旁的字幕 / Captions at cut points

课程回放用官方英文字幕，和自动转写的时间可能略有差异。如果一句话被剪到不足 250 毫秒，且只剩整条字幕时长的四分之一或更少，播放器和成片 SRT 默认略去这条残句。完整短句会保留。点「看选段原句」可查标有「仅供核对」的片段，勾选列表上方的选项可让它们重新显示并写入 SRT。这个选项不会改变视频、OTIO、分享链接或本地文件。

In course playback and SRT downloads, clipped captions are hidden when the remaining fragment is shorter than 250 ms and at most one quarter of the cue. Complete short lines stay visible. **Read transcript** shows every fragment and lets you include them again. The setting does not change media intervals or shared links.

## 在长视频里找原句 / Find a line in a long video

在[本机剪辑页](https://lshiii.github.io/LiveCut-AI/local.html?lang=zh-CN)打开视频和 UTF-8 字幕。SRT 和 WebVTT 最多 10,000 条，原文件和转换后的 SRT 各不超过 1 MiB。

字幕超过一页时，拖动原片进度条，再点 **定位到播放处** 查看当前原句。两句之间会定位到下一句，片尾会定位到最后一句。已选内容不变，点 **返回搜索结果** 可回到原来的搜索页。

相接或重叠的字幕会合并为一个视频区间。合并后若超过 3,000 个区间，仍可下载草稿和成片 SRT。要按时间微调或导出 OTIO，请先减少区间数。浏览器生成 MP4 的成片限 10 分钟。

Open a video with UTF-8 SRT or WebVTT captions in the [local editor](https://lshiii.github.io/LiveCut-AI/local.html?lang=en). It accepts up to 10,000 cues. Both the source file and the converted SRT must fit within 1 MiB each.

For subtitles spanning multiple pages, scrub the source video and click **Find playhead** to see the current line, the next one in a gap, or the last one at the end. Your selection stays intact. **Back to search results** restores your previous results page.

Touching or overlapping cues form a single video range. If more than 3,000 ranges remain, you can still save your draft and cut SRT. Reduce the range count before refining by time or exporting OTIO. Browser MP4 exports are limited to ten minutes.

## 无字幕视频本机转写 / Transcribe a video in your browser

1. 打开[本机剪辑页](https://lshiii.github.io/LiveCut-AI/local.html?lang=zh-CN)，只选择有声 MP4、MOV 或 WebM，点 **本机转写**。已有 SRT 或 WebVTT 可以直接导入，跳过转写。
2. 首次使用点 **下载 Whisper Base 模型（57 MiB）**，从 Hugging Face 保存下方指定的文件，再点 **选择模型文件**。浏览器核对字节数和 SHA-256。请用支持 WebAssembly 和原片音频解码的桌面浏览器。视频和音频留在本机，单线程 CPU 转写可能比原片播放更耗时。
3. 选中文、英语或自动检测，设置原片起止时间，每次最多 150 分钟。点 **开始转写**，长视频也可 **先试转一段（最多 30 秒）**。点时间码回听原声，核对人名、数字和分段处的语句。可以直接改字，清空一行会跳过该句。试转后点 **继续转写** 处理余下部分。
4. 点 **下载原片 SRT** 保存原片时间码，再点 **使用这些字幕 → 开始粗剪**。输入主题，点 **生成粗剪**，核对后 **应用到时间线 → 预览成片**。可分别生成 MP4（最长 10 分钟）、下载成片 SRT 和 OTIO。成片 SRT 按剪辑后的时间排列。

**续转与离线。** 每段最多 30 秒，默认只在当前页记住进度。分段后若末段不足 5 秒，会从前一段划出少量原声补足 5 秒，两段不重叠。点 **停止并保留进度** 或某段失败后，在当前页继续会从首个未完成段开始。**下载已完成部分** 后仍可继续，**仅使用已完成部分** 会结束这次转写。想在刷新或换片后续转，先按下文开启保存，或下载字幕留底。SRT 最多 10,000 条、1 MiB，超限时缩短范围。要断网使用，先联网下载模型，再点 **准备离线使用** 并等待就绪。离线包包含转写程序，模型文件需单独保留并重新选择。

**关页后续转**　点 **保存或找回进度**，等原片核对完成。此后每段转写和手动校对都会存到当前浏览器。等看到“已存到此浏览器”再关闭。重新打开同一原片，点 **本机转写 → 保存或找回进度 → 恢复字幕和进度**。还有没转完的部分时，重选原模型文件，点 **继续转写**。中断时正在处理的那段需要重做。

每条原片保存一份记录，按内容核对，改文件名也能找回。记录包含原片摘要、时间、语言、字幕和进度，保存在本机 IndexedDB，不含视频、音频和模型文件。共享设备建议保持关闭。使用 **清除本机记录** 删除该片的备份，本页内容不变。清理站点数据、隐私模式和浏览器存储回收都可能让备份失效，请另存重要的 SRT。

1. [Open the local editor](https://lshiii.github.io/LiveCut-AI/local.html?lang=en) with an MP4, MOV or WebM containing speech. Choose **Transcribe locally**. If you already have SRT or WebVTT captions, import them and skip transcription.
2. Use **Download Whisper Base (57 MiB)** to save the file below from Hugging Face, then **Choose model file**. The browser checks the size and SHA-256. Use a desktop browser with WebAssembly and support for the source audio codec. Media stays on your device. Transcription uses one CPU thread and may take longer than playback.
3. Choose Chinese, English or auto-detection and a source interval of up to 150 minutes. Select **Start transcription** or **Try up to 30 seconds** for a sample. Click a timestamp to listen. Check names, numbers and lines near chunk boundaries. Edit the text or clear a line to omit it. After a sample, choose **Continue** to process the rest.
4. **Download source SRT** to keep the original timestamps. Select **Use these subtitles → Start a rough cut**, enter a topic and choose **Suggest a cut**. Review the result, then **Apply to timeline → Preview cut**. Export MP4 (up to ten minutes), cut SRT and OTIO separately. Cut SRT uses the edited timeline.

**Resume and offline use.** By default progress stays in this tab after each chunk of up to 30 seconds. If the final chunk would be shorter than five seconds, it borrows time from the previous chunk to reach five seconds without overlap. After **Stop and keep progress** or a failure, resume from the first unfinished chunk. **Download partial SRT** preserves the option to continue. **Use completed part only** ends the run. Save captions before reloading, closing, resetting or changing videos. Shorten the range if the SRT exceeds 10,000 cues or 1 MiB. While online, download the model and select **Prepare offline use**. Once ready, the editor includes the speech runtime. Keep the model separately and select it again when reopening offline.

**Resume after closing the tab**  Select **Save or find progress**. Wait for the video check. Each finished chunk and correction is saved in this browser. Wait for the saved status before leaving. Later reopen the same file and choose **Transcribe locally → Save or find progress → Restore transcript**. Choose the model again and select **Continue** if any chunks remain. An interrupted chunk runs again.

The editor keeps one record per video in IndexedDB, keyed by content even if the file is renamed. The record includes a digest, timing, language, progress and subtitles. Media and model files stay out of storage. Avoid this option on shared devices. **Clear saved copy** deletes that video's backup and keeps the current tab intact. Clearing site data, private browsing and storage eviction can remove backups. Download important SRT files separately.

**模型文件 / Model file** · [`ggml-base-q5_1.bin`](https://huggingface.co/ggerganov/whisper.cpp/resolve/5359861c739e955e79d9a303bcbc70fb988958b1/ggml-base-q5_1.bin?download=true) · 59,707,625 bytes · SHA-256 `422f1ae452ade6f30a004d7e5c6a43195e4433bc370bf23fac9cc591f01a8898`

## 按主题粗剪 / Cut by topic

打开 [CS50 课程](https://lshiii.github.io/LiveCut-AI/replay.html?lang=zh-CN)，修改要求或直接点 **按要求试剪**。浏览器会读取并核验官方英文字幕，在本机匹配 1–5 个英文主题或课程词表中的中文主题，不调用模型。试试「讲讲 Flex 换行和网格列宽，90 秒以内」。未识别的中文主题会单独列出，可改用英文。点 **试剪两个主题** 还能切换五个例子。用 **改主题与时长** 设置 1–180 秒的上限，若要求里也写了明确的成片时长，取较短值。点 **回看** 核对原句，**返回候选** 后按句调整。点 **应用到时间线**，再在播放器上方选择 **导出有声 MP4**。第一次用完整预设替换未改过的默认回放时可以直接应用并撤销。已有的分享剪点、手动编辑和自定义要求仍需确认替换。

[Open the CS50 lecture](https://lshiii.github.io/LiveCut-AI/replay.html?lang=en) and choose **Suggest a cut** or edit the brief first. The browser fetches and verifies the official English captions and matches up to five topics locally without a model. Try “Explain flex wrap and grid template columns in 90 seconds.” The course glossary also supports common Chinese topics. Rewrite any unrecognized terms in English. Choose **Try two topics** for five presets. **Edit topics & limit** accepts a limit of 1–180 seconds. If the brief also specifies a cut duration, the shorter limit applies. Play a match, return to the candidates and trim by sentence. Choose **Apply to timeline** and **Export MP4 with audio**. A complete preset can replace the untouched default in one click with undo. Replacing a shared cut or manual edits still needs confirmation.

首次播放和跨段缓冲时，播放器会标出当前片段与原片时间。开启字幕且原句已就绪时，可以先读相关字幕。等待约 4.5 秒后可另开同站短片。连续 40 秒无法播放会停止本次连接，点 **从中断处重试** 可在同一选段范围内继续。切换页签会停止播放，回到页面后需手动播放。

While the course buffers, the player shows the requested clip and source time. Verified captions appear when available and enabled. After 4.5 seconds you can open the bundled short sample. An uninterrupted 40-second wait stops playback. **Retry from here** resumes the original selection without changing the cut. Hiding the tab stops playback.

在播放器中拖动进度条可以从成片任一位置播放。两个时间码分别对应成片和原片，预览候选时只在该段内跳转。英文字幕随画面显示，可单独导出 SRT。网页按词检索，无法保证同义词、前置条件或排除项完整。预设不调用模型，工作台实测回放保留独立的原始剪点。

Drag the playhead to seek on the cut. The two clocks show cut and source time. Candidate playback stays within the auditioned range. Toggle English captions or export a separate SRT. Keyword search can miss synonyms, prerequisites and exclusions. Presets run without a model and are independent of the recorded Workbench cut.

The search groups overlapping cues and nearby sentence fragments. It scores windows of up to 96 groups per topic by term coverage, proximity, repetition, pauses and context. A gap over five seconds ends an automatic window. Each topic gets an equal share of the limit and up to three non-overlapping alternatives. For “why” questions, recent setup lines can help rank a short explanation. They never count as matches inside the clip. The selected ranges merge in source order. Trims protect every displayed quote and the total budget. Use time editing for finer changes.

### 按候选范围生成提示词 / Focus the AI prompt

在网页里按主题粗剪后，可以只把当前候选和每段前后各 30 秒内的原句写入提示词。所有主题都找到候选且未填写关键词时，这个选项才会出现。课程试剪默认开启，本机视频需手动勾选。换段或微调后重新生成提示词，核对新范围后再复制。已经粘贴回复时，点「返回已有 AI 回复」可继续核对原来的选段。

Once all topics have matches, leave the keyword field blank to enable the option to include only the current clips and 30 seconds around each one. It starts on for the lecture and off for local files. Changing clips or trim points changes the next prompt. An existing pasted reply stays paired with its original prompt. Nothing is sent automatically.

### 跳过指定内容 / Skip phrases

在「跳过含这些词的句子」中填写原词，每行一个，最多 5 个，每个最多 100 字。主题末尾也可加一行 `跳过抽奖、右下角` 或 `Skip Bootstrap, orange, red instead`。排除词不占主题数和时长。匹配忽略全半角和英文大小写，区分完整英文单词，同一句中跨字幕的短语也能命中。点「查看跳过的原句」核对时间码和原文。

候选、换段、按句补上下文和生成 AI 提示词都会跳过命中词所在的整组字幕。AI 返回的区间不能穿过隐藏的原句。工作台 Agent 和手动改时间独立运行。请检查未命中提示，字幕错字、同义词、没有说出来的画面信息都可能漏掉。需要去掉某个报价时，可以用字幕中出现的具体金额。

Use **Skip sentences containing** for up to five phrases of 100 characters each, one per line. You can also add a line such as `Skip Bootstrap, orange, red instead`. Exclusions use whole English words and ignore case and character width. A phrase can span adjacent cues in one sentence. Check the timestamps under **Review skipped lines**.

The browser withholds matching sentence groups from all topic candidates, sentence extensions and generated AI prompts. It rejects replies that cross omitted lines. Exclusions take no time from the topic budget. Check any missing terms, spelling errors, synonyms and details visible only on screen. Manual time edits and the separate Workbench Agent do not inherit these filters.

<a id="proof"></a>
### 校对原片字幕 / Review source captions

[试改两处错字](https://lshiii.github.io/LiveCut-AI/local.html?lang=zh-CN&sample=lesson&proof=1) · [Try the spelling exercise](https://lshiii.github.io/LiveCut-AI/local.html?lang=en&sample=lesson&proof=1)

练习在 25 秒无声样片的两条字幕里故意写错同一个词。确认修改后，「版本」或 “version” 会命中 00:13.500–00:25.000。用自己的视频时，可以在采用本机转写或导入配套 SRT、WebVTT 后点时间码回听，逐句修改或预览全文替换。预览默认勾选所有页的匹配行。不同含义的同音词要取消勾选，价格需要自己听清后改。

- 输入 2–12 个连续汉字时，即使已有命中，也会按普通话拼音查同音写法，忽略声调。多音字可能误配。每个主题最多统计先出现的 1,024 种写法，显示最多 3 项。首次使用才加载拼音词典。
- 输入 5–32 个英文字母且未命中时，检查相差一次增删、替换或相邻字母换位的完整单词。建议保留原文大小写。手动查找按原字匹配，区分大小写。
- 改字保留时间码、手选字幕和已应用的剪点，重新计算当前主题，清除尚未应用的微调与旧 AI 回复。本页可撤销最近 5 次改字。刷新前下载原片 SRT 或保存草稿。字幕单独导出，原始文件保持不变。

The 25-second silent exercise includes two intentional errors. After review, “version” matches 00:13.500–00:25.000. With your own media, click a timestamp to check the audio after accepting a local transcript or importing SRT or WebVTT. Batch previews select matching lines across all pages. Uncheck any you want to keep.

- A topic of 2–12 Han characters triggers an on-demand Mandarin dictionary lookup, even if some mentions already match. Tone is ignored and ambiguous pronunciations can be wrong. The first 1,024 distinct spellings per topic are counted. Up to three are shown.
- For a missed English word of 5–32 letters, suggestions allow a single insertion, deletion, substitution or adjacent swap. They match whole words with the source spelling. Manual search is literal and case-sensitive. The number filter helps you check prices by ear. It never changes them automatically.
- Confirming an edit reruns the current topic search and clears pending trims and past AI replies. Timestamps, manual selections and applied cuts stay intact. Undo covers the last five edits on the page. Download a separate source SRT or save a draft before reloading. Original files are untouched.

### 复跑字幕选段检查 / Reproduce the caption checks

在 `frontend` 下安装依赖后，将 [CS50 Web 2020 第 0 讲官方英文字幕](https://cdn.cs50.net/web/2020/spring/lectures/0/lang/en/lecture0.srt) 原样保存到仓库外。用 Node.js 24 执行以下命令，路径替换为下载的文件。

After `npm ci` in `frontend`, save the [original SRT](https://cdn.cs50.net/web/2020/spring/lectures/0/lang/en/lecture0.srt) outside the repository. Run this command in `frontend` with Node.js 24 and the path to that file.

```sh
node --experimental-strip-types scripts/check-topic-cuts.mjs /path/to/lecture0.srt
```

九组已知回归样例包括四个基础剪法、三个带排除词的要求，以及两个同样提到红色与蓝色的不同问题。脚本核对必留原句、无关区间、总时长和顺序，也检查排除词对其他候选和 AI 回复的约束。未调用模型，结果不代表其他视频的准确率。

The nine known cases include four original cuts, three briefs with exclusions and two different questions about red and blue. The script checks required passages, unwanted intervals, duration, order, alternatives and rejection of AI replies containing hidden cues. It runs without a model. These development cases do not measure quality on unseen videos.

## 用自己的 AI 对话剪辑 / Edit with your own AI chat

[25 秒样片](https://lshiii.github.io/LiveCut-AI/local.html?lang=zh-CN&sample=lesson&chat=1)和带字幕的本机视频都可生成提示词。手动复制给常用的 AI，贴回 JSON 后核对字幕序号和实际画面，最后应用到时间线。网页不会自动向模型发送信息。示例按钮会填入已知的选段，改要求、关键词或时长后需重新询问。

[Try the 25-second sample](https://lshiii.github.io/LiveCut-AI/local.html?lang=en&sample=lesson&chat=1) or open a local video with subtitles. Build a prompt, send it to your own chat, then paste the JSON and review each clip before applying. The sample reply uses saved ranges. This chat workflow makes no automatic requests to an AI service.

## 搜索画面文字 / Search on-screen text

进入画面文字模式搜索 `Version gate`，在 **00:17.500** 处回看画面上的标题。选择只保留这一段后，成片会使用原片 **00:13.500–00:18.500** 的区间。搜索使用预先识别的样片画面文字，时间戳指向对应原片帧。保留区间和模式会写入分享链接，输入的搜索词保留在当前页面。[打开画面文字模式](https://lshiii.github.io/LiveCut-AI/?lang=zh-CN&mode=screen)

Search for `Version gate` in the sample's precomputed OCR results, then jump to the frame at **00:17.500**. Keeping that scene selects **00:13.500–00:18.500** for export. The share link reproduces the selected interval and view. Search terms stay in the current page. [Try the screen search](https://lshiii.github.io/LiveCut-AI/?lang=en&mode=screen)

## 下载可编辑时间线 / Download an editable timeline

保留至少一条原句后，在成片时间轴下方点击 **下载时间线 ZIP**。将包内的 `livecut-demo.otio` 和原片 `lesson.mp4` 解压到同一文件夹，在支持 OpenTimelineIO 的剪辑器中打开 `livecut-demo.otio`。如需重新链接素材，选择同目录的 `lesson.mp4`。

Keep at least one source sentence, then click **Download timeline ZIP** below the cut timeline. Extract `livecut-demo.otio` and `lesson.mp4` into the same folder. Open `livecut-demo.otio` in an editor that supports OpenTimelineIO. If prompted to relink the source, select `lesson.mp4` in that folder.

## 本地构建

从仓库根目录构建和预览。第二条命令构建独立页面，第三条用和 GitHub Pages 一样的子路径来浏览。

```sh
npm --prefix frontend ci
npm --prefix frontend run build:demo
npm --prefix frontend run serve:demo -- --base /LiveCut-AI/
```

打开终端打印的本机地址。内置合成示例是 `index.html`，本机剪辑页是 `local.html`，中英文项目导览是 `start.html` 和 `start.en.html`。CS50 粗剪连续回放是 `replay.html`，可用 `?lang=zh-CN` 或 `?lang=en` 选语言。构建输出在 `frontend/preview/dist`。Pages 工作流发布固定源码版本的示例 Compose 文件和完整工作台 ZIP。发布前会在独立目录验收示例导出，并验证完整工作台的无声视频上传、已有字幕和跨重启复用。分享图取自英文工作台在 **13.500 秒**的实际界面。

在 CS50 回放页主动加载后，浏览器从官方 360p 课程原片串播 **01:19:41.000–01:20:31.890** 与 **02:00:17.360–02:01:20.330** 两段。时间线总长 **113.860 秒**，实测当时的导出文件为 **113.917 秒**。回放页也可以直接修改两个原片区间，试听并导出有声 MP4 或 OTIO。MP4 导出使用已校验的 2 MiB 分块，限制在同一官方文件，单次导出请求上限为 64 MiB。生成的 MP4 记录课程署名与许可，OTIO 保留原片的 SHA-256。 [CS50 课程原片](https://cs50.harvard.edu/web/weeks/0/) · [课程许可](https://cs50.harvard.edu/web/license/)

点击 **应用剪点** 后，地址栏和 **分享当前剪辑** 会保留 1–12 个区间。链接中的 `cut` 只接受原片毫秒区间，例如 [41.560 秒手动精简版](https://lshiii.github.io/LiveCut-AI/replay.html?lang=zh-CN&cut=4807910-4823690%2C7245950-7271730)。各段须按时间顺序排列、互不重叠，总长不超过 3 分钟。无效剪点会提示并回到实测版。接收者可以恢复实测剪点，也可以带着调整后的时间线选择本机原片继续精剪。

点 **看选段原句** 可按成片时间逐句回放、关闭或开启跟随播放，也可以下载成片 SRT。只保留了部分音频的字幕会标注「部分保留」，请回听确认。点原句右侧的链接图标可分享该句起点，例如[从 00:28.340 回看 Sass 继承](https://lshiii.github.io/LiveCut-AI/replay.html?lang=zh-CN&cut=7205610-7233950%2C7245950-7271730&at=28340)。接收方点播放才会连接课程视频。链接里的 `at` 是成片毫秒位置，修改并应用剪点后会清除。位置无效时保留有效剪点，从头播放。**分享当前剪辑** 始终分享完整选段。链接不带字幕文本、提示词或本机文件。

[55.120 秒 CSS 选段](https://lshiii.github.io/LiveCut-AI/replay.html?lang=zh-CN&cut=4518980-4524510%2C4533930-4548320%2C4553270-4561670%2C4570580-4597380)来自一次英文对话剪辑实测。切到 English，点 **Custom & AI example** 加载[CS50 英文字幕](https://cdn.cs50.net/web/2020/spring/lectures/0/lang/en/lecture0.srt)，核验字节数和 SHA-256 后在内存解析。保留预填要求、60 秒上限和两个关键词，点 **Build AI prompt**。实测 Codex 仅收到这份带 57 条字幕的提示词，选中第 1441–1443、1447–1450、1453–1454、1458–1465 条。选 **Use sample reply** 可复核这次的四段，或把提示词发给自己的 AI 做独立对比。导出的 SRT 按已应用的成片时间重排。本页看原句、试剪和自定义剪辑共用已核验的字幕。

项目导览中的两张预览图来自 Brian Yu 的 CS50 Web 第 0 周课程。取帧后以 640×360 JPEG 保留在 `public/visual-proof`。蓝色网页与编辑器截图分别取自原片 **01:29:45.333** 和 **01:29:56.625**，两张图均沿用课程的 CC BY-NC-SA 4.0 许可。 [原片及字幕](https://cs50.harvard.edu/web/weeks/0/) · [课程许可](https://cs50.harvard.edu/web/license/)

本地需要验证导览页的 Docker 下载时，可在浏览器打包后从仓库根目录执行生成命令。生成步骤需要 Compose 命令行。将 `<commit-sha>` 替换为已推送到公开仓库的完整提交号。

```sh
python scripts/make-public-demo-compose.py --output frontend/preview/dist/docker-demo.compose.json
python scripts/make-public-workbench.py --revision <commit-sha> --output frontend/preview/dist/livecut-workbench.zip
```

本机剪辑页支持 MP4、MOV 和 WebM，浏览器需能解码视频并读取时长。读取替换文件失败时，保留当前原片和选段。手动剪点可用原片播放位置或时间码，也可读取 UTF-8 SRT 或 WebVTT 按字幕选段。视频使用对象 URL，字幕在浏览器中解析。WebVTT 保存为纯文本 SRT，保留时间码和重叠区间。手动模式将原片字幕按保留区间裁切，字幕模式使用用户勾选的原句。成片 SRT 与 OTIO 共用剪辑后的时间轴。OTIO 用相对地址引用原片，可与原片放在同一目录。页面的内容安全策略禁用网络连接，视频元素只接受本地对象 URL。

试用跨页选段时，把 [CS50 官方 360p 视频](https://cdn.cs50.net/web/2020/spring/lectures/0/lecture0-360p.mp4)和[英文 SRT](https://cdn.cs50.net/web/2020/spring/lectures/0/lang/en/lecture0.srt) 一起拖进本机剪辑页。在 **按字幕** 模式搜索 `ul li`，点 **看上下文**。在第 1523 条点 **从这里选**，翻到第 1539 条点 **选到这里**，核对后点 **保留这些字幕**。再选第 2286 至 2306 条，合计 38 条，时间线应为 113.860 秒。**返回搜索结果** 会回到刚才的命中页。

在 **按字幕** 模式勾选想保留的句子，再用 **按时间微调** 把成片的原片区间复制到时间模式。已有时间选段时，页面会要求确认替换。可以编辑复制后的入点和出点，也可以切回 **按字幕** 继续编辑原先的勾选。

点击原片时间码可以直接定位到视频中的时间，例如 `1:29:35.800`。按 Enter 或点 **跳转** 应用，用前后 1 秒按钮微调后再将播放位置设为入点或出点。原片定位与成片预览使用各自的播放位置。

**打开 OTIO** 可读取 LiveCut 导出的单原片、毫秒时间码硬切工程（最大 16 MiB、3,000 段）。先预览来源和成片信息，再选原片并应用时间线。工程带有原片 SHA-256 时（包括 CS50 回放页导出的 OTIO），会校验文件摘要。没有摘要的工程按名称与原片时长核对。应用时复制时间区间和音轨设置，当前字幕及其勾选仍可编辑。工程中的原句标记和签核信息可在原 OTIO 查阅。

**下载草稿** 把选段、当前模式、已导入的字幕文本、播放位置和预览选项写入 JSON。原片单独保留。**打开草稿** 可先核对选段数量，点击 **恢复草稿** 后会分块计算当前所选视频的 SHA-256。内容一致、选段在可播放时长内才会应用。草稿文件最多 16 MiB，最多包含 3,000 个手动区间。

**生成 MP4** 在浏览器内解码保留的片段，并以 H.264 重编码，最长保留 10 分钟。可保留单声道或双声道原声并编码为 AAC。视频与成片 SRT 分开下载。浏览器缺少所需编解码器时仍可下载 OTIO 与成片 SRT。

超过 3 分钟的本地选段通过分块编码导出，成片上限 512 MiB。文件完整生成后才发起下载，中途取消可以直接重试。设备内存不足时，可使用[命令行导出](../../docs/rough-cut-cli.md#render-local)。在线课程剪点链接仍限 3 分钟。

**准备离线使用** 会安装本机剪辑页的静态依赖、编码组件和 Whisper 转写程序，安装前逐项核对 SHA-256。断网后可以重新打开剪辑页，再选择原片和草稿或模型文件。更新准备好后，关闭本机剪辑的标签页，再打开地址即可切到新版本。清除浏览器网站数据后，可以联网重新准备离线资源。

浏览器转写和 MP4 导出共用未修改的 Mediabunny 1.66.5，以 MPL 2.0 许可分发。转写程序包含 `@fugood/node-whisper-wasm` 1.2.0-rc.3 与 whisper.cpp。 [Mediabunny 源码](https://github.com/Vanilagy/mediabunny/tree/52ca0157194bad6ae3f2a4238cf7cffaa7b8449a) · [Mediabunny 许可](https://github.com/Vanilagy/mediabunny/blob/52ca0157194bad6ae3f2a4238cf7cffaa7b8449a/LICENSE) · [Whisper runtime notices](whisper.NOTICE.md) · [打包依赖许可声明 / Third-party notices](https://lshiii.github.io/LiveCut-AI/THIRD-PARTY-NOTICES.md)

## 重建素材

课程是 25 秒静音画面，字幕已合入视频。生成命令需要 Python 3.11、支持 `drawtext` 和 `libx264` 的 FFmpeg，以及[固定字幕字体](../../scripts/install-caption-font.py)。可以用 `--font` 指定字体文件。

```sh
python scripts/make-browser-preview-media.py
```

修改课程时间或台词时，同步更新 [demoFixture.ts](demoFixture.ts) 和[素材生成脚本](../../scripts/make-browser-preview-media.py)。

**CS50 分享卡片**　构建时，[静态页面](../scripts/replayPages.ts)沿用同一个播放器模块和安全策略。更改[固定剪点](courseExamples.ts)后，在已安装 Node 24、Playwright 和 Chromium 的环境从仓库根目录执行 `node frontend/scripts/replayCards.mjs`，检查中英文 PNG 和时长。生产构建直接使用已提交的卡片，不需要 Playwright。
