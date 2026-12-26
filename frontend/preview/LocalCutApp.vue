<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import CutScrubber from '../src/CutScrubber.vue'
import { editSpans, editToSource } from '../src/editTimeline'
import { SequencePreview, type SequencePreviewPart, type SequencePreviewPlayer, type SequencePreviewState } from '../src/sequencePreview'
import { parseTopicTime, topicTime } from '../src/topics'
import LocalDraftPanel from './LocalDraftPanel.vue'
import LocalChatCut from './LocalChatCut.vue'
import LocalProofPanel from './LocalProofPanel.vue'
import type { ProofHint } from './localCorrections'
import LocalSpeechPanel from './LocalSpeechPanel.vue'
import LocalManualRanges from './LocalManualRanges.vue'
import LocalJoinReview from './LocalJoinReview.vue'
import { reviewJoins, joinAudition, restoreLead, cutLimitMs, type JoinReview } from './cutJoins'
import LocalOfflinePanel from './LocalOfflinePanel.vue'
import LocalOtioPanel from './LocalOtioPanel.vue'
import { localOtio } from './demoOtio'
import { indexLocalCaptions, localCaptionTimeMs, localCutParts, localCutSrt, localSrtForParts, maxLocalCutRanges, type LocalCue } from './localCut'
import { readLocalSubtitles, readPairedDraft, selectLocalMediaPair, type BrowserEdit, type LocalMediaPair,
  type LocalSubtitleIssue, type LocalSubtitles } from './localMediaPair'
import { loadLocalDemoTransfer, localDemoDurationMs, readCs50Timeline, readLocalDemoTransfer } from './localDemoTransfer'
import { bufferedLimitMs, maxLocalMp4Ms, prepareLocalMp4 } from '../src/localMp4'
import { localVideoMime } from '../src/localVideo'
import { manualCutParts, type ManualCutEntry } from './manualCut'
import { useLocalBrowserDraft } from './useLocalBrowserDraft'
import { useLocalOtioImport } from './useLocalOtioImport'
import { downloadBlob, useMp4Export } from '../src/useMp4Export'
import './preview.css'
import './local-cut.css'

const copy = {
  'zh-CN': {
    local: '本地剪辑', title: '试剪自己的视频', language: '显示语言', back: '返回演示样例',
    notices: '第三方许可', mediabunny: 'Mediabunny 源码',
    intro: '先导入字幕或转写，再按主题选段，或用你常用的 AI 对话剪辑。视频留在本机。',
    openMore: '分开导入素材、草稿或 OTIO', mediaTools: '素材与草稿', closeTools: '收起素材',
    localOnly: '仅在浏览器内剪辑', tryLesson: '没有素材？', dropTitle: '拖入视频开始剪辑',
    sourceOnly: '支持 MP4、MOV、WebM，可同时添加一份字幕或剪辑草稿',
    draftFlag: '初稿待核对', draftFound: '初稿已选段', originalBrief: '初稿要求', reviewReason: '生成时的提示',
    join: '试听当前接点', contextPreview: '试听补回前文，尚未应用', stopJoin: '停止试听',
    saveFile: '下载草稿',
    chatTry: '用 25 秒样片试试按主题粗剪', chatReady: '样片和 5 条英文字幕已就绪。试试下面的剪辑要求，或改写成自己的想法。',
    practice: '试试改错字找回漏剪片段',
    practiceTitle: '改两处错字，找回 11.5 秒',
    practiceNote: '无声样片故意写错了两处字幕。点开建议词，核对并应用替换，再把找到的片段放进时间线。练习不调用语音识别。',
    privacy: '素材在此页面内处理。下载草稿可保留选段，下次重新选择原片即可恢复。',
    demoLoading: '正在载入样片和所选片段…', demoReady: '样片和所选片段已载入，可调整剪点。',
    demoFailed: '未能载入样片。可以重载本页再试，也可以选择自己的视频。',
    demoCancel: '取消载入样片', demoReload: '重载样片',
    cs50Title: 'CS50 课程粗剪',
    cs50Next: '时间线已就绪。选择官方 360p 原片，再点击「应用时间线」。',
    cs50Choose: '选择 CS50 原片', cs50Download: '下载官方原片（约 568 MB）',
    aiWorkbench: '需要后台转写或直接调用文本模型？', aiRequirements: '完整工作台支持本地 GGUF 或云端模型。需 Docker Linux 容器、Compose 2.17+ 和 Python 3.11+，首次启动需联网。',
    aiDownload: '下载快速启动 ZIP', aiSetup: '用 AI 粗剪自己的视频',
    aiSetupUrl: './start.html#own-video-ai',
    files: '本地素材', video: '视频（MP4、MOV、WebM）', srt: 'SRT 或 WebVTT 字幕（可选）', choose: '选择文件', replace: '更换文件',
    pairChoose: '选择素材', pairHelp: '拖入原视频，可以一起放入 SRT、WebVTT 字幕或 LiveCut 草稿 JSON。',
    pairReplace: '导入新视频会替换当前素材和选段。',
    pairInvalid: '请选择一个视频，可配一份字幕或一份 LiveCut 草稿。',
    draftInvalid: '无法读取这份草稿。请选择 LiveCut 导出的草稿 JSON。',
    draftMismatch: '草稿与视频不匹配，请选择生成这份草稿时的原视频。',
    checkingDraft: '正在核对草稿与原片',
    pairFailed: '未导入这批文件。', pairBusy: '请等当前读取、草稿操作或导出完成后再导入。',
    pairChanged: '素材或剪辑已变更，请重新选择要导入的文件。',
    noVideo: '请选择浏览器可播放的视频。', noSrt: 'UTF-8 编码，最多 10,000 条、1 MiB。WebVTT 在本机转为 SRT。',
    loadingVideo: '正在读取视频信息…', checkingVideo: (name: string) => `正在检查 ${name} 是否可播放…`,
    cancelVideo: '取消检查视频', loadingSrt: '正在读取字幕…',
    invalidVideo: '请选择 MP4、MOV 或 WebM 视频。', unreadableVideo: '浏览器无法播放所选视频。请试试其他文件。',
    keptVideo: '当前原片和选段仍可使用。',
    SRT_WRONG_TYPE: '请选择 .srt 或 .vtt 字幕文件。', SRT_READ_ERROR: '字幕无法读取，请确认文件使用 UTF-8 编码。',
    SRT_TOO_LARGE: '字幕不能超过 1 MiB。', SRT_EMPTY: '文件中没有字幕条目。',
    SRT_TOO_MANY_CUES: '字幕不能超过 10,000 条。', invalidVtt: '请检查 WebVTT 文件头和字幕时间码。',
    rangeLimit: '按时间微调和 OTIO 最多支持 3,000 个区间。请缩减选段，或保存草稿和成片 SRT。',
    badCue: (block: number) => `第 ${block} 个字幕条目的格式或时间不正确。`,
    monitor: '视频监看', chooseVideo: '选择视频后可以预览原片。', source: '原片', cut: '成片',
    playSource: '播放原片', pauseSource: '暂停原片', sourcePosition: '原片播放位置',
    goToSourceTime: '定位原片时间', sourceTime: '原片时间', go: '跳转', cancelSourceSeek: '取消定位',
    sourceTimeInvalid: '请输入有效的原片时间，例如 01:29:44.833。',
    sourceTimeOutside: (end: string) => `请输入从 00:00.000 到 ${end} 的原片时间。`,
    nudgeSource: '微调原片位置', sourceBack: '原片后退 1 秒', sourceForward: '原片快进 1 秒', backSecond: '−1 秒', forwardSecond: '+1 秒',
    playCut: '预览成片', pauseCut: '暂停成片', failedPlayback: '暂时无法播放，请调整播放位置后重试。',
    showSubtitles: '显示字幕',
    editMethod: '剪辑方式', byTime: '按时间', bySubtitles: '按字幕',
    refineTime: '按时间微调', refineHelp: '微调时可以调整剪点，并使用保留区间内的字幕。',
    replaceRangesTitle: '替换时间选段？', replaceRanges: '替换时间选段', cancelRefine: '取消',
    replaceRangesHelp: '现有的时间选段会被替换，原字幕选择会保留。',
    rangesCopied: '已将字幕选段复制到按时间剪辑。',
    transcript: '原片字幕', search: '搜索字幕', noMatches: '没有匹配的字幕。',
    locate: '定位到播放处', locateHelp: '查看播放处的原句，遇到空白时定位到下一句，片尾定位到最后一句。',
    context: '看上下文', contextCue: (id: number) => `查看第 ${id} 条字幕的上下文`, backToHits: '返回搜索结果',
    startRange: '从这里选', endRange: '选到这里', startCue: (id: number) => `从第 ${id} 条字幕开始选择`,
    endCue: (id: number) => `选到第 ${id} 条字幕`,
    rangeHint: (time: string) => `已选 ${time}。可以翻页或搜索另一句，再点「选到这里」。`,
    rangeSummary: (count: number, added: number, duration: string) => `含首尾共 ${count} 条，新增 ${added} 条。保留后成片 ${duration}。`,
    applyRange: '保留这些字幕', cancelRange: '取消选段', rangeKept: (n: number) => `已新增 ${n} 条字幕。`,
    chooseSrt: '选择字幕文件后可以按句定位和选段。', needVideo: '选择视频后可以定位和保留字幕。',
    count: (kept: number, total: number) => `保留 ${kept} / ${total} 条`,
    outside: (n: number) => `${n} 条字幕的起点在视频结尾之后，无法保留。`,
    clipped: (n: number) => `${n} 条字幕跨过视频结尾，剪辑会在视频结尾处截断。`,
    outsideCue: '超出视频范围', clippedCue: '保留到视频结尾',
    keep: '保留', keepCue: (id: number) => `保留第 ${id} 条字幕`,
    previous: '上一页', next: '下一页', page: (at: number, total: number) => `第 ${at} / ${total} 页`,
    timeline: '成片时间轴', selectCues: '勾选字幕后，时间轴会显示保留的区间。',
    selectRanges: '添加一个保留区间，即可查看成片时间轴。',
    previewLimit: '每轮最多连续预览 12 段。暂停在分组边界后，再次点「预览成片」可继续。',
    more: '这组预览结束。再次点「预览成片」可继续。', finished: '成片预览结束。',
    audio: '保留音频', download: '下载 OTIO', defaultTimeline: '本地剪辑时间线',
    renderMp4: '生成 MP4', cancelMp4: '取消导出', mp4Progress: 'MP4 导出进度',
    mp4Hint: (minutes: number) => `在浏览器内生成最长 ${minutes} 分钟的成片。`,
    overTime: (seconds: number, excess: number) => `超出原要求 ${excess} 秒（上限 ${seconds} 秒）`,
    mp4Long: '较长的成片将分块编码，上限 512 MiB。导出时请保持本页打开。',
    mp4Alternative: '设备内存不足时，可下载草稿，用原始 MP4 在本机导出。',
    mp4TooLong: '成片超过浏览器的时长上限。可下载时间线，保留全部选段。',
    renderLocal: '本机导出指南', saveForRender: '下载草稿到本机导出',
    renderTip: '把草稿和原始 MP4 放进同一目录。用 LiveCut 命令行和 FFmpeg 生成视频及独立字幕，无需再调用模型。',
    mp4Unavailable: '此浏览器不支持本地 MP4 编码，可以下载 OTIO 时间线。',
    mp4Rendering: '正在生成 MP4…', mp4Stopping: '正在取消 MP4 导出…',
    mp4Downloaded: '已发起 MP4 下载。', mp4Canceled: '已取消 MP4 导出。',
    postExportLinks: '导出后的项目链接', postExportGithub: '查看 GitHub', postExportFeedback: '反馈问题',
    postExportDraft: '保存剪辑草稿',
    postExportDraftSaving: '正在生成草稿…', postExportDraftSaved: '已发起草稿下载，请同时保留原片。',
    postExportDraftFailed: '未能生成草稿，请重试。', postExportDraftHashFailed: '无法读取原片，请重新选择同一个文件后重试。',
    postExportDraftCanceled: '已取消草稿保存。',
    mp4DraftChanged: '素材或剪辑已更改，已停止之前的导出。',
    mp4VideoError: '当前浏览器无法解码原片或编码 H.264。可以下载 OTIO，在支持该格式的剪辑器中生成 MP4。',
    mp4AudioError: '当前浏览器无法处理此音频或编码 AAC。取消勾选「保留音频」可生成无声 MP4。',
    mp4CutError: '无法导出这些区间，请检查剪点并重试。',
    mp4SourceError: '无法读取原片，请重新选择视频。',
    mp4Failed: 'MP4 生成失败，可以重试或下载 OTIO 时间线。',
    downloadSrt: '下载成片 SRT', srtHandoff: '成片 SRT 使用剪辑后的时间轴。',
    noCutSrt: '导入字幕后，可以下载所选区间内的成片 SRT。',
    emptyCutSrt: '保留区间内没有可导出的字幕。',
    handoff: '将时间线与原片放在同一目录，在支持 OpenTimelineIO 的剪辑器中打开。如需重新链接，选择原片。',
    downloaded: '已发起 OTIO 下载。', failedDownload: '时间线生成失败，请核对原片名称和所选区间。',
    downloadedSrt: '已发起成片 SRT 下载。', failedSrtDownload: '成片 SRT 下载失败，请重试。',
  },
  en: {
    local: 'Local editing', title: 'Cut your own video', language: 'Display language', back: 'Back to sample',
    notices: 'Third-party notices', mediabunny: 'Mediabunny source',
    intro: 'Bring captions or transcribe locally. Match topics or use your own AI chat. Video stays on your device.',
    openMore: 'Import files separately, open a draft or OTIO', mediaTools: 'Media & drafts', closeTools: 'Close media',
    localOnly: 'In-browser editing', tryLesson: 'No footage handy?', dropTitle: 'Drop a video to start',
    sourceOnly: 'MP4, MOV or WebM. Optionally add a subtitle file or an edit draft.',
    draftFlag: 'Review suggested', draftFound: 'Draft ready', originalBrief: 'Original brief', reviewReason: 'Note from the initial cut',
    join: 'Current join', contextPreview: 'Preview with context, not applied', stopJoin: 'Stop preview',
    saveFile: 'Download draft',
    chatTry: 'Try a topic cut on the 25-second sample', chatReady: 'The sample and five English subtitles are ready. Try the brief below or write your own.',
    practice: 'Try fixing a missed match',
    practiceTitle: 'Fix two typos to recover 11.5 seconds',
    practiceNote: 'This silent sample has two deliberate spelling errors. Review the suggestion, apply the changes and add the clip to your timeline. No speech recognition runs.',
    privacy: 'Media stays in this tab. Download a draft to resume after reselecting the source video.',
    demoLoading: 'Loading the sample and selected ranges…', demoReady: 'Sample and selected ranges are ready to edit.',
    demoFailed: 'The sample could not be loaded. Reload to try again, or choose your own video.',
    demoCancel: 'Cancel loading sample', demoReload: 'Reload sample',
    cs50Title: 'CS50 lecture rough cut',
    cs50Next: 'The timeline is ready. Choose the official 360p video, then apply the timeline.',
    cs50Choose: 'Choose the CS50 source', cs50Download: 'Download the official video (about 568 MB)',
    aiWorkbench: 'Need background transcription or a text model?', aiRequirements: 'The full Workbench runs local GGUF or hosted models. It requires Docker Linux containers, Compose 2.17+, Python 3.11+ and internet for initial setup.',
    aiDownload: 'Download quick-start ZIP', aiSetup: 'Use AI to cut your own video',
    aiSetupUrl: './start.en.html#own-video-ai',
    files: 'Local media', video: 'Video (MP4, MOV, WebM)', srt: 'SRT or WebVTT subtitles (optional)', choose: 'Choose file', replace: 'Replace file',
    pairChoose: 'Choose files', pairHelp: 'Drop a video here. Add an SRT, WebVTT or LiveCut draft JSON with it.',
    pairReplace: 'Importing a new video replaces the current media and cuts.',
    pairInvalid: 'Choose one video with at most one subtitle file or one LiveCut draft.',
    draftInvalid: 'Could not read the draft. Choose a LiveCut draft JSON.',
    draftMismatch: 'The video does not match this draft. Choose the original video.',
    checkingDraft: 'Verifying draft and source',
    pairFailed: 'These files were not imported.', pairBusy: 'Wait for the current file read, draft operation, or export to finish.',
    pairChanged: 'The media or edit changed. Choose the files again to import them.',
    noVideo: 'Choose a video your browser can play.', noSrt: 'UTF-8, up to 10,000 cues and 1 MiB. WebVTT converts to SRT in your browser.',
    loadingVideo: 'Reading video information…', checkingVideo: (name: string) => `Checking whether ${name} can play…`,
    cancelVideo: 'Cancel video check', loadingSrt: 'Reading subtitles…',
    invalidVideo: 'Choose an MP4, MOV, or WebM video.', unreadableVideo: 'Your browser could not play the selected video. Try another file.',
    keptVideo: 'Your current video and cuts are still open.',
    SRT_WRONG_TYPE: 'Choose an .srt or .vtt subtitle file.', SRT_READ_ERROR: 'The subtitles could not be read. Check that the file is encoded in UTF-8.',
    SRT_TOO_LARGE: 'The subtitles must be 1 MiB or smaller.', SRT_EMPTY: 'The file has no subtitle cues.',
    SRT_TOO_MANY_CUES: 'The file must contain at most 10,000 subtitle cues.', invalidVtt: 'Check the WEBVTT header and subtitle timestamps.',
    rangeLimit: 'Time editing and OTIO support up to 3,000 ranges. Select fewer ranges, or save the draft and cut SRT.',
    badCue: (block: number) => `Subtitle block ${block} has an invalid format or time range.`,
    monitor: 'Video monitor', chooseVideo: 'Choose a video to preview it here.', source: 'Source', cut: 'Cut',
    playSource: 'Play source', pauseSource: 'Pause source', sourcePosition: 'Source playback position',
    goToSourceTime: 'Go to source time', sourceTime: 'Source time', go: 'Go', cancelSourceSeek: 'Cancel source seek',
    sourceTimeInvalid: 'Enter a valid source time, for example 01:29:44.833.',
    sourceTimeOutside: (end: string) => `Enter a source time from 00:00.000 to ${end}.`,
    nudgeSource: 'Adjust source position', sourceBack: 'Back 1 second in source', sourceForward: 'Forward 1 second in source', backSecond: '−1s', forwardSecond: '+1s',
    playCut: 'Preview cut', pauseCut: 'Pause cut', failedPlayback: 'Playback failed. Seek to another position and try again.',
    showSubtitles: 'Show subtitles',
    editMethod: 'Cut by', byTime: 'By time', bySubtitles: 'By subtitles',
    refineTime: 'Refine cut by time', refineHelp: 'Adjust the cut points and use subtitles within the retained ranges.',
    replaceRangesTitle: 'Replace time ranges?', replaceRanges: 'Replace time ranges', cancelRefine: 'Cancel',
    replaceRangesHelp: 'This replaces your existing time ranges and keeps your subtitle selections.',
    rangesCopied: 'Subtitle ranges copied to time editing.',
    transcript: 'Source subtitles', search: 'Search subtitles', noMatches: 'No matching subtitles.',
    locate: 'Find playhead', locateHelp: 'Show the current subtitle, the next one in a gap, or the last one at the end.',
    context: 'Context', contextCue: (id: number) => `Show context for subtitle ${id}`, backToHits: 'Back to search results',
    startRange: 'Start here', endRange: 'Select to here', startCue: (id: number) => `Start selection at subtitle ${id}`,
    endCue: (id: number) => `Select through subtitle ${id}`,
    rangeHint: (time: string) => `Started at ${time}. Browse or search for the other end and choose “Select to here”.`,
    rangeSummary: (count: number, added: number, duration: string) =>
      `${count} ${count === 1 ? 'subtitle' : 'subtitles'} selected, ${added} new. The cut will run ${duration}.`,
    applyRange: 'Keep these subtitles', cancelRange: 'Cancel selection',
    rangeKept: (n: number) => `Added ${n} ${n === 1 ? 'subtitle' : 'subtitles'}.`,
    chooseSrt: 'Choose a subtitle file to seek and select by subtitle.', needVideo: 'Choose a video to seek and keep subtitles.',
    count: (kept: number, total: number) => `Kept ${kept} of ${total}`,
    outside: (n: number) => `Subtitles starting at or after the video ends: ${n}. These cannot be kept.`,
    clipped: (n: number) => `Subtitles spanning the end of the video: ${n}. Their cuts end with the video.`,
    outsideCue: 'Outside the video', clippedCue: 'Kept up to the video end',
    keep: 'Keep', keepCue: (id: number) => `Keep subtitle ${id}`,
    previous: 'Previous page', next: 'Next page', page: (at: number, total: number) => `Page ${at} of ${total}`,
    timeline: 'Cut timeline', selectCues: 'Keep a subtitle to add its interval to the timeline.',
    selectRanges: 'Add a range to put it on the cut timeline.',
    previewLimit: 'Preview plays up to 12 segments at a time. Select Preview cut again at a group boundary to continue.',
    more: 'This preview group ended. Select Preview cut again to continue.', finished: 'Cut preview finished.',
    audio: 'Keep audio', download: 'Download OTIO', defaultTimeline: 'Local cut timeline',
    renderMp4: 'Render MP4', cancelMp4: 'Cancel export', mp4Progress: 'MP4 export progress',
    mp4Hint: (minutes: number) => `Render up to ${minutes} minutes of selected footage in this browser.`,
    overTime: (seconds: number, excess: number) => `The applied cut exceeds the ${seconds}s brief by ${excess}s`,
    mp4Long: 'Longer cuts are encoded in chunks, up to 512 MiB. Keep this tab open until the file is ready.',
    mp4Alternative: 'Low on memory? Download a draft and render it locally with the original MP4.',
    mp4TooLong: 'This cut exceeds the browser limit. Download the timeline to keep all your selections.',
    renderLocal: 'Local render guide', saveForRender: 'Download draft for local rendering',
    renderTip: 'Place the draft next to the original MP4. The LiveCut CLI and FFmpeg render video and a separate subtitle file without a model.',
    mp4Unavailable: 'This browser cannot encode MP4 locally. You can download an OTIO timeline.',
    mp4Rendering: 'Rendering MP4…', mp4Stopping: 'Canceling the MP4 export…',
    mp4Downloaded: 'MP4 download requested.', mp4Canceled: 'MP4 export canceled.',
    postExportLinks: 'Project links after export', postExportGithub: 'View GitHub', postExportFeedback: 'Report a problem',
    postExportDraft: 'Save an editable draft',
    postExportDraftSaving: 'Preparing the draft…', postExportDraftSaved: 'Draft download requested. Keep the original video with it.',
    postExportDraftFailed: 'The draft could not be created. Try again.', postExportDraftHashFailed: 'The original video could not be read. Choose the same file and try again.',
    postExportDraftCanceled: 'Draft save canceled.',
    mp4DraftChanged: 'The media or edit changed, so the previous export was stopped.',
    mp4VideoError: 'This browser cannot decode the source video or encode H.264. Download OTIO to render in a compatible editor.',
    mp4AudioError: 'This browser cannot process the audio or encode AAC. Uncheck Keep audio to render a silent MP4.',
    mp4CutError: 'These intervals could not be exported. Check the cut points and try again.',
    mp4SourceError: 'The source video could not be read. Choose the video again.',
    mp4Failed: 'The MP4 could not be rendered. Try again or download the OTIO timeline.',
    downloadSrt: 'Download cut SRT', srtHandoff: 'The cut SRT follows the edited timeline.',
    noCutSrt: 'Add subtitles to download a cut SRT for the selected ranges.',
    emptyCutSrt: 'The selected ranges have no subtitles to export.',
    handoff: 'Put the timeline beside the original video and open it in an editor that supports OpenTimelineIO. Relink the video if prompted.',
    downloaded: 'OTIO download requested.', failedDownload: 'The timeline could not be generated. Check the source filename and selected intervals.',
    downloadedSrt: 'Cut SRT download requested.', failedSrtDownload: 'The cut SRT could not be downloaded. Try again.',
  },
}

type Locale = keyof typeof copy
type Media = { file: File; url: string }
type PairIssue = 'pairInvalid' | 'pairBusy' | 'pairChanged' | 'unreadableVideo' | 'draftInvalid' | 'draftMismatch' | LocalSubtitleIssue
type MonitorMode = 'source' | 'cut'
type EditMode = 'manual' | 'subtitles'
const requestedLocale = new URL(location.href).searchParams.get('lang')
const locale = ref<Locale>(requestedLocale === 'en' || requestedLocale === 'zh-CN'
  ? requestedLocale : /^zh(?:-|$)/i.test(navigator.language) ? 'zh-CN' : 'en')
const t = computed(() => copy[locale.value])
const sampleUrl = computed(() => './?' + new URLSearchParams({ lang: locale.value, case: 'short' }))
const media = shallowRef<Media | null>(null)
const draftReview = shallowRef<BrowserEdit['draft']['review']>()
const expandedFiles = ref(false)
const cs50Timeline = readCs50Timeline(location.href)
const cs50Handoff = ref(cs50Timeline !== null)
const demoSelection = readLocalDemoTransfer(location.href)
const practice = demoSelection?.length === 0 && new URL(location.href).searchParams.has('proof') ? locale.value : undefined
const practiceTopic = ref('')
const chatLesson = shallowRef<LocalSubtitles | null>(null)
const demoStatus = ref<'demoLoading' | 'demoReady' | 'demoFailed' | null>(null)
let demoOwner: AbortController | null = null
let demoPending: { media: Media; subtitles: LocalSubtitles } | null = null
const videoInput = ref<HTMLInputElement | null>(null)
const pairInput = ref<HTMLInputElement | null>(null)
const pairDragOver = ref(false)
const pairIssue = shallowRef<PairIssue | null>(null)
const pendingVideo = shallowRef<{ filename: string; controller: AbortController; paired: boolean } | null>(null)
const pairProgress = ref<number | null>(null)
let pendingEdit: { url: string; edit: BrowserEdit } | null = null
const subtitles = shallowRef<LocalSubtitles | null>(null)
const srtIssue = shallowRef<LocalSubtitleIssue | null>(null)
function subtitleMessage(issue: LocalSubtitleIssue | null) {
  if (!issue) return ''
  if (issue.code !== 'SRT_INVALID_CUE') return t.value[issue.code]
  return issue.block === undefined ? t.value.invalidVtt : t.value.badCue(issue.block)
}
const srtMessage = computed(() => subtitleMessage(srtIssue.value))
const pairMessage = computed(() => typeof pairIssue.value === 'string' ? t.value[pairIssue.value] : subtitleMessage(pairIssue.value))
const videoIssue = ref<'invalidVideo' | 'unreadableVideo' | null>(null)
const readingSrt = ref(false)
let fileRead = 0

const player = ref<HTMLVideoElement | null>(null)
const durationMs = ref(0), sourceMs = ref(0), sourceAspect = ref(0)
const sourceTimeClock = ref<HTMLButtonElement | null>(null)
const sourceTimeInput = ref<HTMLInputElement | null>(null)
const sourceTimeDraft = ref<string | null>(null)
const sourceTimeIssue = ref<'invalid' | 'outside' | null>(null)
const captionMs = ref(0)
const monitorMode = ref<MonitorMode>('source')
const showSubtitles = ref(false)
let captionFrame: number | null = null
const sourcePlaying = ref(false)
const sequence = shallowRef<SequencePreviewState | null>(null)
const playbackIssue = ref(false)
const previewStatus = ref<'more' | 'finished' | null>(null)
const exportStatus = ref<'downloaded' | 'failedDownload' | 'downloadedSrt' | 'failedSrtDownload' | null>(null)
const includeAudio = ref(true)
const {
  supported: mp4Supported, progress: mp4Progress, stopping: mp4Stopping, feedback: mp4Feedback,
  start: startMp4, cancel: cancelMp4,
} = useMp4Export()
const mp4Minutes = maxLocalMp4Ms / 60_000
let playAttempt = 0
let sourcePlayPermitted = false
let editStart = 0, editEnd = 0
const positionMs = ref(0)
const cutPlayer = computed<SequencePreviewPlayer | null>(() => {
  const video = player.value
  if (!video) return null
  return {
    get currentTime() { return video.currentTime },
    set currentTime(seconds: number) { video.currentTime = seconds },
    get playbackRate() { return video.playbackRate },
    get paused() { return video.paused },
    get seeking() { return video.seeking },
    get ended() { return video.ended },
    play: () => video.play(),
    pause: () => {
      // A cancelled cut can finish starting after source playback takes over the shared element.
      if (video !== player.value || !sourcePlayPermitted) video.pause()
    },
  }
})
const ready = computed(() => durationMs.value > 0)
const sourceSeekReady = computed(() => ready.value && !pendingVideo.value)

const cues = computed(() => subtitles.value?.cues ?? [])
const kept = shallowRef<ReadonlySet<number>>(new Set())
const editMode = ref<EditMode>('manual')
const manualRanges = shallowRef<readonly ManualCutEntry[]>([])
const manualFormRevision = ref(0)
const manualPanel = ref<InstanceType<typeof LocalManualRanges> | null>(null)
const timeModeButton = ref<HTMLButtonElement | null>(null)
const refineTimeButton = ref<HTMLButtonElement | null>(null)
const cancelRefineButton = ref<HTMLButtonElement | null>(null)
const pendingTimeRefinement = shallowRef<readonly SequencePreviewPart[] | null>(null)
const timeRefinementComplete = ref(false)
const hasDraftEdits = computed(() => !!subtitles.value || manualRanges.value.length > 0 || kept.value.size > 0)
const draftReady = computed(() => !!media.value && ready.value && !readingSrt.value && !pendingVideo.value?.paired)
const sourceHashes = new WeakMap<File, string>()
const {
  pending: pendingDraft, reading: readingDraft, feedback: draftFeedback, progress: draftProgress,
  open: openDraft, dismiss: dismissDraft, save: saveBrowserDraft, restore: restoreBrowserDraft, cancel: cancelDraft,
} = useLocalBrowserDraft(sourceHashes)
const postExportDraftActive = ref(false)
const postExportDraftSaving = computed(() => postExportDraftActive.value && draftProgress.value?.action === 'save')
const postExportDraftMessage = computed(() => {
  if (!postExportDraftActive.value) return ''
  if (postExportDraftSaving.value) return t.value.postExportDraftSaving
  switch (draftFeedback.value) {
    case 'saved': return t.value.postExportDraftSaved
    case 'saveFailed': return t.value.postExportDraftFailed
    case 'hashFailed': return t.value.postExportDraftHashFailed
    case 'canceled': return t.value.postExportDraftCanceled
    default: return ''
  }
})
const postExportDraftError = computed(() => postExportDraftActive.value
  && (draftFeedback.value === 'saveFailed' || draftFeedback.value === 'hashFailed'))
const {
  pending: pendingOtio, reading: readingOtio, feedback: otioFeedback, progress: otioProgress,
  open: openOtio, dismiss: dismissOtio, apply: applyOtio, cancel: cancelOtio,
} = useLocalOtioImport(sourceHashes)
const otioDisabled = computed(() => readingDraft.value || draftProgress.value !== null)
const otioReady = computed(() => draftReady.value && !pendingVideo.value)
const pairedOperationBlocked = computed(() => readingSrt.value || readingDraft.value || readingOtio.value
  || mp4Progress.value !== null || draftProgress.value !== null || otioProgress.value !== null)
const showImportOptions = computed(() => expandedFiles.value || !ready.value && !!pendingVideo.value)
watch([videoIssue, srtIssue], ([video, srt]) => {
  if (video || srt) expandedFiles.value = true
})
watch(draftFeedback, feedback => {
  if (!postExportDraftActive.value && (feedback === 'hashFailed' || feedback === 'saveFailed')) expandedFiles.value = true
})
const chatUndo = shallowRef<{
  mode: EditMode; ranges: readonly ManualCutEntry[]; review?: BrowserEdit['draft']['review']
  sourceMs: number; cursorMs: number; limitMs: number | null
} | null>(null)
const appliedLimitMs = ref<number | null>(null)
const chatSource = ref(0)
const sourceSession = ref(0)
const proofPanel = ref<InstanceType<typeof LocalProofPanel> | null>(null)
let correcting = false
const subtitleParts = computed(() => localCutParts(cues.value, kept.value, durationMs.value))
const canRefineTime = computed(() => editMode.value === 'subtitles' && ready.value
  && !pendingVideo.value && !readingSrt.value && subtitleParts.value.length > 0)
const parts = computed(() => editMode.value === 'manual' ? manualCutParts(manualRanges.value, durationMs.value) : subtitleParts.value)
const overRangeLimit = computed(() => parts.value.length > maxLocalCutRanges)
const spans = computed(() => editSpans(parts.value))
const total = computed(() => spans.value.at(-1)?.editEndMs ?? 0)
const joins = computed(() => reviewJoins(cues.value, parts.value))
const cutLimit = computed(() => appliedLimitMs.value ?? cutLimitMs(draftReview.value?.brief))
const overTime = computed(() => cutLimit.value && total.value > cutLimit.value
  ? t.value.overTime(cutLimit.value / 1000, (total.value - cutLimit.value) / 1000) : '')
const joinUndo = shallowRef<{
  ranges: readonly ManualCutEntry[]; added: number; cursorMs: number; sourceMs: number
  previousChat: typeof chatUndo.value
} | null>(null)
const activeJoin = computed(() => sequence.value?.id === 'join' || sequence.value?.id === 'context' ? sequence.value.id : null)
const cutSrt = computed(() => !subtitles.value || !total.value ? '' : editMode.value === 'manual'
  ? localSrtForParts(cues.value, parts.value) : localCutSrt(cues.value, kept.value, durationMs.value))
const canRenderMp4 = computed(() => mp4Supported && total.value > 0 && total.value <= maxLocalMp4Ms)
const longBrowserCut = computed(() => canRenderMp4.value && total.value > bufferedLimitMs)
const offerLocalRender = computed(() => total.value > 0 && !!media.value?.file.name.toLowerCase().endsWith('.mp4')
  && parts.value.length <= 12 && (!canRenderMp4.value || longBrowserCut.value || mp4Feedback.value?.error))
const outsideCount = computed(() => ready.value ? cues.value.filter(cue => cue.start_ms >= durationMs.value).length : 0)
const clippedCount = computed(() => ready.value
  ? cues.value.filter(cue => cue.start_ms < durationMs.value && cue.end_ms > durationMs.value).length : 0)
const captionsAt = computed(() => indexLocalCaptions(cues.value))
const currentCues = computed<readonly LocalCue[]>((previous = []) => {
  const at = captionMs.value
  const inSource = monitorMode.value === 'source'
  const byTime = editMode.value === 'manual'
  const inCut = !byTime || parts.value.some(part => part.start_ms <= at && at < part.end_ms)
  const active = ready.value && at < durationMs.value && (inSource || inCut) ? captionsAt.value(at) : []
  const current = inSource || byTime ? active : active.filter(cue => kept.value.has(cue.id))
  return current.length === previous.length && current.every((cue, index) => cue === previous[index]) ? previous : current
})
const activeCue = computed(() => currentCues.value[0]?.id)
const query = ref(''), page = ref(0)
const cueList = ref<HTMLOListElement | null>(null)
const contextHit = shallowRef<{ cue: LocalCue; resultsPage: number } | null>(null)
const pageSize = 12
function searchText(text: string) { return text.trim().toLowerCase().replace(/\s+/gu, ' ') }
const searchable = computed(() => cues.value.map(cue => searchText(cue.text)))
const matched = computed(() => {
  const word = searchText(query.value)
  if (!word || contextHit.value) return cues.value
  const texts = searchable.value
  return cues.value.filter((_, index) => texts[index]!.includes(word))
})
const pageCount = computed(() => Math.max(1, Math.ceil(matched.value.length / pageSize)))
const shownCues = computed(() => matched.value.slice(page.value * pageSize, (page.value + 1) * pageSize))
watch([query, subtitles], () => { contextHit.value = null; page.value = 0 }, { flush: 'sync' })
watch([query, page, contextHit], () => { if (cueList.value) cueList.value.scrollTop = 0 }, { flush: 'post' })

const rangeAnchor = shallowRef<LocalCue | null>(null)
const chatBusy = computed(() => pairedOperationBlocked.value || !!pendingVideo.value || !!pendingTimeRefinement.value
  || !!rangeAnchor.value)
const rangeEndpoint = shallowRef<LocalCue | null>(null)
const rangeAdded = ref(0)
const canSelectRange = computed(() => editMode.value === 'subtitles' && ready.value && !pendingVideo.value
  && !readingSrt.value && !pendingTimeRefinement.value)
const proposedRange = computed(() => {
  if (!canSelectRange.value || !rangeAnchor.value || !rangeEndpoint.value) return null
  // The file's block IDs can be out of order. Always include the intervening source cues,
  // even when a search hides some of them or the endpoints are on different pages.
  const first = cues.value.indexOf(rangeAnchor.value), last = cues.value.indexOf(rangeEndpoint.value)
  if (first < 0 || last < 0) return null
  const selected = cues.value.slice(Math.min(first, last), Math.max(first, last) + 1)
  const ids = new Set(selected.map(cue => cue.id))
  const next = new Set([...kept.value, ...ids])
  const duration = editSpans(localCutParts(cues.value, next, durationMs.value)).at(-1)?.editEndMs ?? 0
  return {
    ids, next, added: next.size - kept.value.size, duration,
    start: selected[0]!.start_ms, end: Math.min(durationMs.value, Math.max(...selected.map(cue => cue.end_ms))),
  }
})

const preview = new SequencePreview((state, reason) => {
  const listening = activeJoin.value || state?.id === 'join' || state?.id === 'context'
  sequence.value = state
  if (!state && player.value) player.value.muted = false
  // Auditions use original media, but never move the export cursor or
  // display a finished-cut message for a short comparison.
  if (listening) {
    if (reason === 'failed') playbackIssue.value = true
    return
  }
  if (state) positionMs.value = Math.min(total.value, editStart + state.played_ms)
  else if (reason === 'finished') {
    positionMs.value = editEnd
    previewStatus.value = editEnd < total.value ? 'more' : 'finished'
  } else if (reason === 'failed') playbackIssue.value = true
})
watch(parts, (next, previous) => {
  if (next.length !== previous.length || next.some((part, index) =>
    part.start_ms !== previous[index]!.start_ms || part.end_ms !== previous[index]!.end_ms)) positionMs.value = 0
}, { flush: 'sync' })
watch(includeAudio, value => {
  if (sequence.value && player.value) player.value.muted = !value
  exportStatus.value = null
})
watch([media, parts, includeAudio], () => cancelMp4('mp4DraftChanged'), { flush: 'sync' })
watch([media, durationMs, subtitles, readingSrt, kept, manualRanges, editMode, includeAudio, showSubtitles],
  () => { postExportDraftActive.value = false; cancelDraft('changed') }, { flush: 'sync' })
watch([mp4Feedback, pendingVideo], () => { postExportDraftActive.value = false }, { flush: 'sync' })
watch([media, pendingVideo, durationMs, subtitles, readingSrt, kept, manualRanges, editMode, includeAudio, otioDisabled],
  () => cancelOtio('changed'), { flush: 'sync' })
watch([media, pendingVideo, durationMs], () => closeSourceTime(), { flush: 'sync' })
watch([media, durationMs, subtitles], () => {
  chatSource.value++
  if (!correcting) sourceSession.value++
}, { flush: 'sync' })
watch(subtitles, () => {
  chatLesson.value = null
  if (!correcting) practiceTopic.value = ''
}, { flush: 'sync' })
watch([sourceSession, manualRanges, editMode, kept], () => { chatUndo.value = null }, { flush: 'sync' })
watch([media, sourceSession], () => { appliedLimitMs.value = null }, { flush: 'sync' })
watch(chatBusy, busy => { if (busy) stopJoin() }, { flush: 'sync' })
watch([media, durationMs, manualRanges, editMode, kept, subtitles], () => {
  if (activeJoin.value) stopPlayback()
  joinUndo.value = null
}, { flush: 'sync' })
watch([media, pendingVideo, durationMs, ready, subtitles, readingSrt, kept, manualRanges, editMode], () => {
  pendingTimeRefinement.value = null
  timeRefinementComplete.value = false
  rangeAnchor.value = rangeEndpoint.value = null
  rangeAdded.value = 0
}, { flush: 'sync' })
watch(showSubtitles, value => {
  if (value) scheduleCaptionFrame()
  else cancelCaptionFrame()
})
watch(locale, lang => {
  document.documentElement.lang = lang
  document.title = 'LiveCut AI · ' + copy[lang].local
}, { immediate: true })

function selectLocale(lang: Locale) {
  if (locale.value === lang) return
  const url = new URL(location.href)
  url.searchParams.set('lang', lang)
  history.replaceState(null, '', url)
  locale.value = lang
}
function selectedFile(event: Event) {
  const input = event.currentTarget as HTMLInputElement
  const file = input.files?.item(0)
  input.value = ''
  return file
}
let reviewEndMs: number | null = null
function stopPlayback() {
  reviewEndMs = null
  cancelCaptionFrame()
  playAttempt++
  sourcePlayPermitted = false
  const editing = cutPlayer.value
  if (sequence.value && editing && !editing.paused) preview.timeUpdate(editing)
  preview.cancel()
  player.value?.pause()
  sourcePlaying.value = false
  previewStatus.value = null
}
function chooseEditMode(mode: EditMode) {
  if (editMode.value === mode) return
  stopPlayback()
  monitorMode.value = 'source'
  playbackIssue.value = false
  exportStatus.value = null
  editMode.value = mode
}
function replaceManualParts(selected: readonly SequencePreviewPart[]) {
  const firstId = manualRanges.value.reduce((next, range) => Math.max(next, range.id + 1), 1)
  const ranges = selected.map((part, index) => ({ ...part, id: firstId + index }))
  if (editMode.value === 'manual') changeManualRanges(ranges)
  else {
    manualRanges.value = ranges
    chooseEditMode('manual')
  }
}
function applyChatCut(source: number, previous: readonly SequencePreviewPart[], ranges: readonly SequencePreviewPart[], seconds: number) {
  if (!ready.value || chatBusy.value || source !== chatSource.value || previous !== manualRanges.value || !ranges.length) return
  const undo = { mode: editMode.value, ranges: manualRanges.value, review: draftReview.value,
    sourceMs: readPlayhead(), cursorMs: positionMs.value, limitMs: appliedLimitMs.value }
  replaceManualParts(ranges.map(({ start_ms, end_ms }) => ({ start_ms, end_ms })))
  positionMs.value = 0
  seekSource(ranges[0]!.start_ms)
  chatUndo.value = undo
  draftReview.value = undefined
  appliedLimitMs.value = Math.round(seconds * 1000)
}
function undoChatCut() {
  const previous = chatUndo.value
  if (!previous || chatBusy.value || !ready.value) return
  changeManualRanges([...previous.ranges])
  chooseEditMode(previous.mode)
  draftReview.value = previous.review
  appliedLimitMs.value = previous.limitMs
  positionMs.value = Math.min(total.value, previous.cursorMs)
  seekSource(previous.sourceMs)
}
function inspectChatCut(ms: number) {
  if (chatBusy.value) return
  seekSource(ms)
  player.value?.scrollIntoView({ block: 'nearest' })
}
function stopJoin() {
  if (activeJoin.value) stopPlayback()
}
function listenJoin(row: JoinReview, withLead: boolean) {
  const video = player.value, editing = cutPlayer.value
  if (!ready.value || !video || !editing || chatBusy.value || !joins.value.includes(row)
    || document.hidden || (withLead && !row.lead)) return
  const id = withLead ? 'context' : 'join'
  if (activeJoin.value === id) { stopPlayback(); return }
  stopPlayback()
  monitorMode.value = withLead ? 'source' : 'cut'
  playbackIssue.value = false
  video.muted = !includeAudio.value
  void preview.start(editing, { id, parkInsideEnd: true, parts: joinAudition(row, withLead) })
  video.scrollIntoView({ block: 'nearest' })
}
function addJoinLead(row: JoinReview) {
  if (editMode.value !== 'manual' || !ready.value || chatBusy.value || manualPanel.value?.editing
    || !joins.value.includes(row) || !row.lead) return
  const ranges = manualRanges.value, next = restoreLead(row, ranges)
  if (!next) return
  const previous = { ranges, added: row.lead.added, cursorMs: positionMs.value, sourceMs: readPlayhead(),
    previousChat: chatUndo.value }
  changeManualRanges(next)
  seekCut(row.at)
  joinUndo.value = previous
}
function undoJoinLead() {
  const before = joinUndo.value
  if (!before || editMode.value !== 'manual' || !ready.value || chatBusy.value || manualPanel.value?.editing) return
  changeManualRanges([...before.ranges])
  positionMs.value = before.cursorMs
  seekSource(before.sourceMs)
  chatUndo.value = before.previousChat
}
function applyTimeRefinement(selected: readonly SequencePreviewPart[]) {
  replaceManualParts(selected)
  timeRefinementComplete.value = true
  void nextTick(() => { if (timeRefinementComplete.value) timeModeButton.value?.focus() })
}
function requestTimeRefinement() {
  if (!canRefineTime.value || pendingTimeRefinement.value || overRangeLimit.value) return
  const selected = subtitleParts.value
  if (!manualRanges.value.length) {
    applyTimeRefinement(selected)
    return
  }
  pendingTimeRefinement.value = selected
  void nextTick(() => { if (pendingTimeRefinement.value === selected) cancelRefineButton.value?.focus() })
}
function confirmTimeRefinement() {
  const selected = pendingTimeRefinement.value
  if (selected && canRefineTime.value && selected === subtitleParts.value) applyTimeRefinement(selected)
}
function cancelTimeRefinement() {
  if (!pendingTimeRefinement.value) return
  pendingTimeRefinement.value = null
  void nextTick(() => { if (canRefineTime.value && !pendingTimeRefinement.value) refineTimeButton.value?.focus() })
}
function changeManualRanges(ranges: ManualCutEntry[]) {
  if (!ready.value || editMode.value !== 'manual') return
  stopPlayback()
  monitorMode.value = 'source'
  playbackIssue.value = false
  exportStatus.value = null
  manualRanges.value = [...ranges].sort((left, right) => left.start_ms - right.start_ms || left.id - right.id)
}
function removeVideo() {
  pendingEdit = null
  draftReview.value = undefined
  stopPlayback()
  if (player.value) {
    player.value.removeAttribute('src')
    player.value.load()
  }
  if (media.value) URL.revokeObjectURL(media.value.url)
  media.value = null
  durationMs.value = sourceMs.value = sourceAspect.value = captionMs.value = 0
  positionMs.value = 0
  monitorMode.value = 'source'
  manualRanges.value = []
  kept.value = new Set()
  playbackIssue.value = false
  exportStatus.value = null
}
function videoDuration(video: HTMLVideoElement) {
  const ms = Math.floor(video.duration * 1000)
  return Number.isSafeInteger(ms) && ms > 0 && video.videoHeight > 0 && video.videoWidth > 0 ? ms : 0
}
function checkVideoPlayback(url: string, signal: AbortSignal): Promise<number> {
  return new Promise(resolve => {
    const probe = document.createElement('video')
    probe.preload = 'auto'
    probe.muted = true
    probe.playsInline = true
    const timeout = window.setTimeout(failed, 15_000)
    function finish(duration: number) {
      window.clearTimeout(timeout)
      probe.removeEventListener('loadeddata', decoded)
      probe.removeEventListener('error', failed)
      signal.removeEventListener('abort', failed)
      probe.removeAttribute('src')
      probe.load()
      resolve(duration)
    }
    function failed() { finish(0) }
    function decoded() { finish(probe.readyState >= HTMLMediaElement.HAVE_CURRENT_DATA ? videoDuration(probe) : 0) }
    probe.addEventListener('loadeddata', decoded)
    probe.addEventListener('error', failed)
    signal.addEventListener('abort', failed, { once: true })
    if (signal.aborted) { failed(); return }
    probe.src = url
    probe.load()
  })
}
function cancelVideoRead(restoreFocus = false) {
  const pending = pendingVideo.value
  pairProgress.value = null
  pendingVideo.value = null
  pending?.controller.abort()
  if (restoreFocus) (pending?.paired ? pairInput : videoInput).value?.focus()
}
function stopDemoTransfer(failed = false) {
  if (!demoOwner && demoStatus.value !== 'demoFailed') return
  demoOwner?.abort()
  demoOwner = null
  const pending = demoPending
  demoPending = null
  if (pending && media.value === pending.media) removeVideo()
  demoStatus.value = failed ? 'demoFailed' : null
}
async function loadSelectedDemo() {
  if (!demoSelection) return
  const owner = new AbortController()
  demoOwner = owner
  demoStatus.value = 'demoLoading'
  let url = ''
  try {
    const source = await loadLocalDemoTransfer(owner.signal, practice)
    if (demoOwner !== owner) return
    url = URL.createObjectURL(source.file)
    const playable = await checkVideoPlayback(url, owner.signal)
    if (demoOwner !== owner) return
    if (!playable) { stopDemoTransfer(true); return }
    const lesson = { file: source.file, url }
    demoPending = { media: lesson, subtitles: source.subtitles }
    media.value = lesson
    url = ''
  } catch {
    if (demoOwner === owner) stopDemoTransfer(true)
  } finally {
    if (url) URL.revokeObjectURL(url)
  }
}
function reloadSelectedDemo() { if (demoStatus.value === 'demoFailed' && !media.value) location.reload() }
async function openVideo(file: File, pair?: LocalMediaPair) {
  if (!pair) stopDemoTransfer()
  cancelVideoRead()
  pairIssue.value = null
  videoIssue.value = null
  const mime = localVideoMime(file.name)
  if (!file.size || !mime) {
    videoIssue.value = 'invalidVideo'
    return
  }
  const pending = { filename: file.name, controller: new AbortController(), paired: pair !== undefined }
  const replacing = media.value !== null
  const previous = { media: media.value, subtitles: subtitles.value, kept: kept.value, ranges: manualRanges.value,
    editMode: editMode.value, includeAudio: includeAudio.value, showSubtitles: showSubtitles.value }
  pendingVideo.value = pending
  let url = ''
  try {
    const caption = pair?.subtitle ? await readLocalSubtitles(pair.subtitle) : null
    if (pendingVideo.value !== pending) return
    if (caption && 'issue' in caption) { pairIssue.value = caption.issue; return }
    url = URL.createObjectURL(file.type === mime ? file : file.slice(0, file.size, mime))
    const playable = await checkVideoPlayback(url, pending.controller.signal)
    if (pendingVideo.value !== pending) return
    if (!playable) {
      if (pair) pairIssue.value = 'unreadableVideo'
      else videoIssue.value = 'unreadableVideo'
      return
    }
    let edit: BrowserEdit | null = null
    if (pair?.draft) {
      pairProgress.value = 0
      const result = await readPairedDraft(file, pair.draft, playable, pending.controller.signal,
        percent => { if (pendingVideo.value === pending) pairProgress.value = percent })
      if (pendingVideo.value !== pending) return
      if (typeof result === 'string') { pairIssue.value = result; return }
      edit = result
    }
    if (pair && pairedOperationBlocked.value) { pairIssue.value = 'pairBusy'; return }
    if (pair && (previous.media !== media.value || previous.subtitles !== subtitles.value
      || previous.kept !== kept.value || previous.ranges !== manualRanges.value || previous.editMode !== editMode.value
      || previous.includeAudio !== includeAudio.value || previous.showSubtitles !== showSubtitles.value)) { pairIssue.value = 'pairChanged'; return }
    if (pair) stopDemoTransfer()
    if (demoStatus.value === 'demoReady') {
      demoStatus.value = null
      includeAudio.value = true
    }
    removeVideo()
    if (replacing || pair) {
      fileRead++
      readingSrt.value = false
      subtitles.value = null
      srtIssue.value = null
      showSubtitles.value = false
      query.value = ''
      page.value = 0
      editMode.value = 'manual'
    }
    media.value = { file, url }
    if (edit) {
      dismissDraft()
      sourceHashes.set(file, edit.draft.source.sha256)
      pendingEdit = { url, edit }
    }
    if (caption) installSubtitles(caption.value, true)
    url = ''
  } catch {
    if (pendingVideo.value === pending) {
      if (pair) pairIssue.value = pair.draft ? 'draftInvalid' : 'unreadableVideo'
      else videoIssue.value = 'unreadableVideo'
    }
  } finally {
    if (url) URL.revokeObjectURL(url)
    if (pendingVideo.value === pending) { pendingVideo.value = null; pairProgress.value = null }
  }
}
function chooseVideo(event: Event) {
  const file = selectedFile(event)
  if (file) void openVideo(file)
}
function importPair(files: readonly File[]) {
  if (pairedOperationBlocked.value) { pairIssue.value = 'pairBusy'; return }
  const pair = selectLocalMediaPair(files)
  if (!pair) {
    if (pendingVideo.value?.paired) cancelVideoRead()
    pairIssue.value = 'pairInvalid'
    return
  }
  void openVideo(pair.video, pair)
}
function choosePair(event: Event) {
  const input = event.currentTarget as HTMLInputElement
  const files = Array.from(input.files ?? [])
  input.value = ''
  if (files.length) importPair(files)
}
function dragPair(event: DragEvent) {
  if (!event.dataTransfer?.types.includes('Files')) return
  event.preventDefault()
  event.dataTransfer.dropEffect = pairedOperationBlocked.value ? 'none' : 'copy'
  pairDragOver.value = !pairedOperationBlocked.value
}
function leavePair(event: DragEvent) {
  if (!(event.currentTarget as HTMLElement).contains(event.relatedTarget as Node | null)) pairDragOver.value = false
}
function dropPair(event: DragEvent) {
  pairDragOver.value = false
  if (!event.dataTransfer?.types.includes('Files')) return
  event.preventDefault()
  importPair(Array.from(event.dataTransfer.files))
}
function useSpeech(source: number, file: File, result: LocalSubtitles) {
  if (source !== chatSource.value || file !== media.value?.file || !ready.value || subtitles.value || chatBusy.value) return
  srtIssue.value = null
  installSubtitles(result, true)
}
function listenToSpeech(source: number, start: number, end: number) {
  if (source !== chatSource.value || !ready.value || start >= durationMs.value || chatBusy.value) return
  seekSource(start)
  if (!playbackIssue.value) void playSource(Math.min(durationMs.value, end + 300))
}
function reviewSpelling(source: number, hint: ProofHint) {
  if (source === chatSource.value && !chatBusy.value) proofPanel.value?.review(hint)
}
function correctSubtitles(source: number, before: LocalSubtitles, after: LocalSubtitles) {
  if (source !== chatSource.value || !ready.value || chatBusy.value || subtitles.value !== before) return
  stopPlayback()
  srtIssue.value = null
  exportStatus.value = null
  // Text edits preserve all cue identities, times, existing ranges and edit undo.
  // The revision still changes so old replies and pending confirmations expire.
  correcting = true
  try { subtitles.value = after } finally { correcting = false }
}
function installSubtitles(value: LocalSubtitles, preferSubtitles: boolean) {
  stopPlayback()
  subtitles.value = value
  showSubtitles.value = true
  monitorMode.value = 'source'
  kept.value = new Set()
  if (preferSubtitles && !manualRanges.value.length) editMode.value = 'subtitles'
  query.value = ''
  page.value = 0
  playbackIssue.value = false
  exportStatus.value = null
}
async function chooseSrt(event: Event) {
  const file = selectedFile(event)
  if (!file) return
  if (pendingVideo.value?.paired) cancelVideoRead()
  stopDemoTransfer()
  pairIssue.value = null
  const read = ++fileRead
  const modeAtRead = editMode.value
  srtIssue.value = null
  readingSrt.value = false
  readingSrt.value = true
  try {
    const result = await readLocalSubtitles(file)
    if (read !== fileRead) return
    if ('issue' in result) srtIssue.value = result.issue
    else installSubtitles(result.value, editMode.value === modeAtRead)
  } finally {
    if (read === fileRead) readingSrt.value = false
  }
}
function currentMedia(event: Event) {
  const video = player.value
  return video && video === event.currentTarget && media.value && video.getAttribute('src') === media.value.url
    ? video : null
}
function videoMetadata(event: Event) {
  const video = currentMedia(event)
  if (!video) return
  const ms = videoDuration(video)
  const lesson = demoPending
  if (lesson && media.value === lesson.media && demoSelection) {
    if (ms !== localDemoDurationMs) { stopDemoTransfer(true); return }
    const selected = new Set(demoSelection.map(cue => cue.id))
    const cut = localCutParts(lesson.subtitles.cues, selected, ms)
    if (demoSelection.length && !cut.length) { stopDemoTransfer(true); return }
    demoPending = null
    demoOwner = null
    subtitles.value = lesson.subtitles
    if (!demoSelection.length) {
      if (practice) practiceTopic.value = practice === 'en' ? 'version' : '版本'
      else chatLesson.value = lesson.subtitles
      showSubtitles.value = true
    }
    kept.value = selected
    manualRanges.value = cut.map((part, index) => ({ ...part, id: index + 1 }))
    editMode.value = 'manual'
    includeAudio.value = false
    demoStatus.value = 'demoReady'
  }
  if (!ms) {
    videoFailed(event)
    return
  }
  durationMs.value = ms
  sourceAspect.value = video.videoWidth / video.videoHeight
  readPosition(video)
  if (pendingEdit && pendingEdit.url === media.value?.url) {
    const { edit } = pendingEdit
    pendingEdit = null
    applyBrowserEdit(edit)
  }
  expandedFiles.value = !!pendingDraft.value || !!pendingOtio.value
}
function videoFailed(event: Event) {
  if (!currentMedia(event)) return
  if (demoPending) { stopDemoTransfer(true); return }
  removeVideo()
  videoIssue.value = 'unreadableVideo'
}
function sourcePosition(video: HTMLVideoElement) {
  return Math.max(0, Math.min(durationMs.value, Math.round(video.currentTime * 1000)))
}
function readPlayhead() {
  return player.value ? sourcePosition(player.value) : sourceMs.value
}
function readPosition(video: HTMLVideoElement) {
  sourceMs.value = sourcePosition(video)
  readCaptionPosition(video)
  sourcePlaying.value = !video.paused && !video.ended
}
function readCaptionPosition(video: HTMLVideoElement) {
  captionMs.value = localCaptionTimeMs(video.currentTime)
}
function captionTick() {
  captionFrame = null
  const video = player.value
  if (!video || video.paused || video.ended) return
  if (reviewEndMs !== null && !video.seeking && sourcePosition(video) >= reviewEndMs) { stopPlayback(); return }
  readCaptionPosition(video)
  scheduleCaptionFrame()
}
function scheduleCaptionFrame() {
  const video = player.value
  if (captionFrame === null && (showSubtitles.value || reviewEndMs !== null) && video && !video.paused && !video.ended) {
    captionFrame = window.requestAnimationFrame(captionTick)
  }
}
function cancelCaptionFrame() {
  if (captionFrame !== null) window.cancelAnimationFrame(captionFrame)
  captionFrame = null
}
function onMedia(event: Event) {
  const video = currentMedia(event), editing = cutPlayer.value
  if (!video || !editing) return
  switch (event.type) {
    case 'seeking': preview.seeking(editing); break
    case 'seeked': preview.seeked(editing); break
    case 'pause':
      if (video.paused) sourcePlayPermitted = false
      preview.pause(editing)
      break
    case 'ended':
      if (video.ended) sourcePlayPermitted = false
      preview.ended(editing)
      break
    case 'playing':
      if (!sequence.value && !sourcePlayPermitted) { video.pause(); break }
      preview.timeUpdate(editing)
      break
    default: preview.timeUpdate(editing)
  }
  readPosition(video)
  if (reviewEndMs !== null && !video.seeking && sourceMs.value >= reviewEndMs) { stopPlayback(); return }
  scheduleCaptionFrame()
}
function seekSource(ms: number, mode: MonitorMode = 'source') {
  const video = player.value
  if (!video || !ready.value) return
  stopPlayback()
  monitorMode.value = mode
  playbackIssue.value = false
  try {
    video.currentTime = Math.max(0, Math.min(durationMs.value, ms)) / 1000
    readPosition(video)
  } catch { playbackIssue.value = true }
}
function openSourceTime() {
  if (!sourceSeekReady.value) return
  if (sourceTimeDraft.value === null) sourceTimeDraft.value = topicTime(readPlayhead())
  void nextTick(() => {
    sourceTimeInput.value?.focus()
    sourceTimeInput.value?.select()
  })
}
function closeSourceTime(restoreFocus = false) {
  sourceTimeDraft.value = null
  sourceTimeIssue.value = null
  if (restoreFocus) void nextTick(() => {
    if (sourceSeekReady.value && sourceTimeDraft.value === null) sourceTimeClock.value?.focus()
  })
}
function submitSourceTime() {
  if (!sourceSeekReady.value || sourceTimeDraft.value === null) return
  const ms = parseTopicTime(sourceTimeDraft.value)
  if (ms === null || ms > durationMs.value) {
    sourceTimeIssue.value = ms === null ? 'invalid' : 'outside'
    sourceTimeInput.value?.focus()
    return
  }
  seekSource(ms)
  closeSourceTime(true)
}
function nudgeSource(offsetMs: number) {
  if (sourceSeekReady.value) seekSource(readPlayhead() + offsetMs)
}
function clearHiddenSourceTime() {
  if (document.hidden) {
    closeSourceTime()
    stopJoin()
  }
}
function seekCut(ms: number) {
  const position = editToSource(parts.value, ms)
  if (!position || !ready.value || !player.value) return
  seekSource(position.sourceMs, 'cut')
  if (!playbackIssue.value) positionMs.value = ms
}
function seekCue(cue: LocalCue) {
  seekSource(cue.start_ms)
  player.value?.scrollIntoView({ block: 'nearest' })
}
function focusCue(cue: LocalCue) {
  void nextTick(() => {
    if (!shownCues.value.includes(cue)) return
    const row = document.getElementById(`local-cue-${cue.id}`)
    row?.focus({ preventScroll: true })
    row?.scrollIntoView({ block: 'center' })
  })
}
function revealCue(cue: LocalCue) {
  if (query.value.trim()) contextHit.value = { cue, resultsPage: contextHit.value?.resultsPage ?? page.value }
  page.value = Math.floor(cues.value.indexOf(cue) / pageSize)
  focusCue(cue)
}
function showCueContext(cue: LocalCue) {
  if (!query.value.trim() || contextHit.value || !shownCues.value.includes(cue)) return
  revealCue(cue)
}
function locatePlayhead() {
  if (!sourceSeekReady.value || readingSrt.value || !player.value) return
  const at = localCaptionTimeMs(player.value.currentTime)
  // This only changes the visible page. Keep playback, an active selection
  // and the original search results in place while inspecting nearby lines.
  const visible = at < durationMs.value ? captionsAt.value(at) : []
  const active = monitorMode.value === 'cut' ? visible.find(cue => kept.value.has(cue.id)) : visible[0]
  const target = active ?? visible[0] ?? cues.value.find(cue => at < cue.start_ms && cue.start_ms < durationMs.value)
    ?? cues.value[cues.value.length - outsideCount.value - 1]
  if (target) revealCue(target)
}
function backToResults() {
  const hit = contextHit.value
  if (!hit) return
  contextHit.value = null
  page.value = hit.resultsPage
  if (shownCues.value.includes(hit.cue)) focusCue(hit.cue)
  else document.getElementById('local-subtitle-query')?.focus()
}
function selectRangeBoundary(cue: LocalCue) {
  if (!canSelectRange.value || cue.start_ms >= durationMs.value || !shownCues.value.includes(cue)) return
  rangeAdded.value = 0
  if (!rangeAnchor.value) {
    rangeAnchor.value = cue
    return
  }
  rangeEndpoint.value = cue
  void nextTick(() => {
    if (rangeEndpoint.value !== cue) return
    document.getElementById(proposedRange.value?.added ? 'local-cue-range-apply' : 'local-cue-range-cancel')?.focus()
  })
}
function cancelCueRange() {
  const boundary = rangeEndpoint.value ?? rangeAnchor.value
  rangeAnchor.value = rangeEndpoint.value = null
  if (boundary && shownCues.value.includes(boundary)) focusCue(boundary)
  else document.getElementById('local-subtitle-query')?.focus()
}
function keepCueRange() {
  const selection = proposedRange.value
  if (!selection?.added) return
  cancelCueRange()
  updateKept(selection.next)
  rangeAdded.value = selection.added
}
async function playSource(untilMs: number | null = null) {
  const video = player.value
  if (!video || !ready.value) return
  if (sourcePlayPermitted) { stopPlayback(); return }
  stopPlayback()
  monitorMode.value = 'source'
  video.muted = false
  playbackIssue.value = false
  const attempt = playAttempt
  reviewEndMs = untilMs
  sourcePlayPermitted = true
  try {
    if (video.ended || sourceMs.value >= durationMs.value) video.currentTime = 0
    await video.play()
    if (attempt !== playAttempt && (video !== player.value || !sourcePlayPermitted && !sequence.value)) video.pause()
  } catch {
    if (attempt === playAttempt) { sourcePlayPermitted = false; playbackIssue.value = true }
  }
}
function playCut() {
  const video = player.value, editing = cutPlayer.value
  if (!video || !editing || !ready.value || !total.value) return
  if (sequence.value) { stopPlayback(); return }
  const start = positionMs.value < total.value ? positionMs.value : 0
  const position = editToSource(parts.value, start)
  if (!position) return
  const group = parts.value.slice(position.partIndex, position.partIndex + 12)
  playAttempt++
  reviewEndMs = null
  sourcePlayPermitted = false
  editStart = start
  editEnd = spans.value[position.partIndex + group.length - 1]!.editEndMs
  monitorMode.value = 'cut'
  positionMs.value = start
  previewStatus.value = null
  playbackIssue.value = false
  video.muted = !includeAudio.value
  void preview.start(editing, { id: 'local-cut', parkInsideEnd: true, parts: [
    { start_ms: position.sourceMs, end_ms: group[0]!.end_ms }, ...group.slice(1),
  ] })
}
function toggleCue(cue: LocalCue, event: Event) {
  if (!ready.value || cue.start_ms >= durationMs.value) return
  const enabled = (event.currentTarget as HTMLInputElement).checked
  const next = new Set(kept.value)
  if (enabled) next.add(cue.id)
  else next.delete(cue.id)
  updateKept(next)
}
function updateKept(next: Set<number>) {
  stopPlayback()
  kept.value = next
  exportStatus.value = null
}
function saveDraft(postExport = false) {
  const file = media.value?.file
  if (!file || !draftReady.value || !hasDraftEdits.value || readingDraft.value || draftProgress.value !== null
    || postExport && (pendingVideo.value || mp4Feedback.value?.key !== 'mp4Downloaded' || mp4Progress.value !== null)) return
  postExportDraftActive.value = postExport
  const captions = subtitles.value
  return saveBrowserDraft(file, durationMs.value, {
    mode: editMode.value, ranges: manualRanges.value.map(({ start_ms, end_ms }) => ({ start_ms, end_ms })),
    kept: [...kept.value], subtitles: captions ? { filename: captions.filename, text: captions.text } : null,
    includeAudio: includeAudio.value, showSubtitles: showSubtitles.value, sourceMs: readPlayhead(),
  }, draftReview.value)
}
function restoreDraft() {
  postExportDraftActive.value = false
  const file = media.value?.file
  if (!file || !draftReady.value) return
  return restoreBrowserDraft(file, durationMs.value, applyBrowserEdit)
}
function applyBrowserEdit({ draft: { edit, review }, cues }: BrowserEdit) {
  ++fileRead
  draftReview.value = review
  appliedLimitMs.value = null
  srtIssue.value = null
  subtitles.value = edit.subtitles ? { ...edit.subtitles, cues } : null
  kept.value = new Set(edit.kept)
  manualRanges.value = edit.ranges.map((range, index) => ({ ...range, id: index + 1 }))
    .sort((left, right) => left.start_ms - right.start_ms || left.id - right.id)
  includeAudio.value = edit.includeAudio
  showSubtitles.value = !!edit.subtitles && edit.showSubtitles
  editMode.value = edit.mode
  query.value = ''
  page.value = 0
  exportStatus.value = null
  manualFormRevision.value++
  seekSource(edit.sourceMs)
  positionMs.value = 0
}
function applyImportedOtio() {
  const file = media.value?.file
  if (!file || !otioReady.value || otioDisabled.value) return
  return applyOtio(file, durationMs.value, timeline => {
    replaceManualParts(timeline.parts)
    draftReview.value = undefined
    appliedLimitMs.value = null
    includeAudio.value = timeline.includeAudio
  })
}
function chooseSavedDraft(file: File) {
  postExportDraftActive.value = false
  stopDemoTransfer()
  return openDraft(file)
}
function chooseSavedOtio(file: File) {
  stopDemoTransfer()
  cs50Handoff.value = false
  return openOtio(file)
}
function downloadOtio() {
  const file = media.value?.file
  if (!file || !total.value || overRangeLimit.value) return
  try {
    const filename = file.name
    const title = filename.slice(0, filename.lastIndexOf('.')).trim() || t.value.defaultTimeline
    const json = localOtio(parts.value, title, {
      filename, durationMs: durationMs.value, includeAudio: includeAudio.value, sha256: sourceHashes.get(file),
    })
    downloadBlob(new Blob([json], { type: 'application/json;charset=utf-8' }), 'livecut-timeline.otio')
    exportStatus.value = 'downloaded'
  } catch { exportStatus.value = 'failedDownload' }
}
function downloadSrt() {
  if (!cutSrt.value) return
  try {
    downloadBlob(new Blob([cutSrt.value], { type: 'application/x-subrip;charset=utf-8' }), 'livecut-subtitles.srt')
    exportStatus.value = 'downloadedSrt'
  } catch { exportStatus.value = 'failedSrtDownload' }
}
function downloadMp4() {
  if (!media.value || !canRenderMp4.value || pendingVideo.value?.paired) return
  void startMp4({ source: media.value.file, parts: parts.value, includeAudio: includeAudio.value, filename: 'livecut-cut.mp4' })
}
onMounted(() => {
  globalThis.document?.addEventListener?.('visibilitychange', clearHiddenSourceTime)
  globalThis.window?.addEventListener?.('pagehide', stopJoin)
  if (mp4Supported) void prepareLocalMp4().catch(() => {})
  if (cs50Timeline) void openOtio(cs50Timeline)
  else void loadSelectedDemo()
})
onBeforeUnmount(() => {
  globalThis.document?.removeEventListener?.('visibilitychange', clearHiddenSourceTime)
  globalThis.window?.removeEventListener?.('pagehide', stopJoin)
  stopDemoTransfer()
  cancelVideoRead()
  fileRead++
  removeVideo()
})
</script>

<template>
  <div class="preview-shell local-shell" :class="{ 'is-editing': ready, 'is-starting': !ready && !demoSelection && !cs50Handoff }">
    <nav class="preview-header">
      <div class="preview-brand"><span class="preview-mark" aria-hidden="true">L</span><strong>LiveCut AI</strong><span class="preview-brand-note">{{ t.local }}</span></div>
      <div class="preview-header-actions">
        <div class="preview-languages" role="group" :aria-label="t.language">
          <button type="button" lang="zh-CN" :aria-pressed="locale === 'zh-CN'" @click="selectLocale('zh-CN')">中文</button>
          <button type="button" lang="en" :aria-pressed="locale === 'en'" @click="selectLocale('en')">English</button>
        </div>
        <a :href="sampleUrl" class="preview-link">{{ t.back }}</a>
      </div>
    </nav>

    <main class="preview-main">
      <header v-if="!ready || practiceTopic" class="preview-intro local-intro">
        <div><h1>{{ practiceTopic ? t.practiceTitle : t.title }}</h1>
          <p class="preview-description">{{ practiceTopic ? t.practiceNote : t.intro }}</p>
        </div>
        <a v-if="practiceTopic" class="preview-button" :href="`./local.html?lang=${locale}`">{{ t.title }}</a>
        <p v-else class="local-privacy"><strong>{{ t.localOnly }}</strong>{{ t.privacy }}</p>
      </header>

      <aside v-if="demoStatus && !practiceTopic" id="local-demo-transfer" class="local-ai-workbench" aria-label="LiveCut Demo">
        <p :role="demoStatus === 'demoFailed' ? 'alert' : 'status'">{{ chatLesson ? t.chatReady : t[demoStatus] }}</p>
        <button v-if="demoStatus === 'demoLoading'" class="preview-button" type="button" @click="stopDemoTransfer()">{{ t.demoCancel }}</button>
        <button v-else-if="demoStatus === 'demoFailed'" class="preview-button" type="button" @click="reloadSelectedDemo">{{ t.demoReload }}</button>
      </aside>

      <aside v-if="cs50Handoff && pendingOtio" class="local-ai-workbench" aria-labelledby="cs50-cut-heading">
        <div><h2 id="cs50-cut-heading">{{ t.cs50Title }}</h2><p>{{ t.cs50Next }}</p></div>
        <div class="local-ai-links">
          <button type="button" class="preview-button" @click="videoInput?.click()">{{ t.cs50Choose }}</button>
          <a class="preview-link" href="https://cdn.cs50.net/web/2020/spring/lectures/0/lecture0-360p.mp4">{{ t.cs50Download }}</a>
        </div>
      </aside>

      <div v-if="ready" class="local-session">
        <h1 v-if="!practiceTopic" :title="media?.file.name">{{ media?.file.name }}</h1>
        <span class="local-duration">{{ topicTime(durationMs) }}</span>
        <button class="preview-button" type="button" :aria-expanded="expandedFiles" :disabled="pairedOperationBlocked || !!pendingVideo"
          @click="expandedFiles = !expandedFiles">{{ expandedFiles ? t.closeTools : t.mediaTools }}</button>
        <button v-if="!showImportOptions && hasDraftEdits" class="preview-button" type="button"
          :disabled="!draftReady || readingDraft || !!pendingVideo || !!draftProgress" @click="saveDraft()">{{ t.saveFile }}</button>
      </div>
      <div v-if="ready && !showImportOptions && !postExportDraftActive" class="local-save-message" role="status" v-show="draftFeedback === 'saved' || draftProgress?.action === 'save'">
        <template v-if="draftFeedback === 'saved'">{{ t.postExportDraftSaved }}</template>
        <template v-if="draftProgress?.action === 'save'">
          {{ t.postExportDraftSaving }} {{ draftProgress.percent }}%
          <button class="preview-button" type="button" @click="cancelDraft()">{{ t.cancelRefine }}</button>
        </template>
      </div>
      <div class="local-start-grid">
        <section v-if="!practiceTopic" v-show="!ready || showImportOptions" class="preview-panel local-files" :class="{ 'local-files-drag-over': pairDragOver }" :aria-label="t.files"
          @dragover="dragPair" @dragleave="leavePair" @drop="dropPair">
          <div class="local-file local-file-pair">
            <svg v-if="!ready" class="local-drop-icon" viewBox="0 0 58 48" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true">
              <path d="M10 7h31a4 4 0 0 1 4 4v20a4 4 0 0 1-4 4H10a4 4 0 0 1-4-4V11a4 4 0 0 1 4-4Z" />
              <path d="M22 15v12l10-6Z" fill="currentColor" stroke-linejoin="round" />
              <path d="M13 41h34a5 5 0 0 0 5-5V14" stroke-linecap="round" opacity=".5" />
            </svg>
            <h2 v-if="!ready">{{ t.dropTitle }}</h2>
            <p id="local-paired-help" class="local-file-status">{{ ready ? t.pairHelp : t.sourceOnly }} <span v-if="media">{{ t.pairReplace }}</span></p>
            <div class="local-picker">
              <span class="preview-button preview-primary" aria-hidden="true">{{ t.pairChoose }}</span>
              <input id="local-media-pair" ref="pairInput" class="local-file-input" type="file" multiple
                accept=".mp4,.mov,.webm,.srt,.vtt,.json,video/mp4,video/quicktime,video/webm,application/x-subrip,text/vtt,application/json"
                :aria-label="t.pairChoose" :aria-invalid="!!pairMessage || undefined"
                :aria-describedby="pairMessage ? 'local-paired-help local-paired-error' : 'local-paired-help'" @change="choosePair">
            </div>
            <p v-if="!ready" class="local-formats">SRT · WebVTT · LiveCut JSON</p>
            <p v-if="pairMessage" id="local-paired-error" class="local-error" role="alert">{{ t.pairFailed }} {{ pairMessage }}</p>
          </div>
          <div v-show="showImportOptions" class="local-file">
            <label class="local-file-label" for="local-video">{{ t.video }}</label>
            <div class="local-picker">
              <span class="preview-button" aria-hidden="true">{{ media ? t.replace : t.choose }}</span>
              <input id="local-video" ref="videoInput" class="local-file-input" type="file" accept=".mp4,.mov,.webm,video/mp4,video/quicktime,video/webm"
                aria-describedby="local-video-status" @change="chooseVideo" @cancel="pendingVideo?.paired || cancelVideoRead()">
            </div>
            <p id="local-video-status" class="local-file-status" role="status">
              <template v-if="media"><strong>{{ media.file.name }}</strong><span v-if="!ready">{{ t.loadingVideo }}</span></template>
              <template v-else-if="!pendingVideo">{{ t.noVideo }}</template>
              <span v-if="pairProgress !== null" class="local-video-check">{{ t.checkingDraft }} · {{ pairProgress }}%</span>
              <span v-else-if="pendingVideo" class="local-video-check">{{ t.checkingVideo(pendingVideo.filename) }}</span>
            </p>
            <button v-if="pendingVideo" type="button" class="preview-button local-cancel-video" @click="cancelVideoRead(true)">{{ t.cancelVideo }}</button>
            <p v-if="videoIssue" class="local-error" role="alert">{{ t[videoIssue] }} <template v-if="media">{{ t.keptVideo }}</template></p>
          </div>
          <div v-show="showImportOptions" class="local-file">
            <label class="local-file-label" for="local-subtitles">{{ t.srt }}</label>
            <div class="local-picker">
              <span class="preview-button" aria-hidden="true">{{ subtitles ? t.replace : t.choose }}</span>
              <input id="local-subtitles" class="local-file-input" type="file" accept=".srt,.vtt,application/x-subrip,text/vtt"
                aria-describedby="local-subtitles-status" @change="chooseSrt">
            </div>
            <p id="local-subtitles-status" class="local-file-status" role="status">
              <span v-if="readingSrt">{{ t.loadingSrt }}</span>
              <strong v-else-if="subtitles">{{ subtitles.filename }}</strong>
              <template v-else>{{ t.noSrt }}</template>
            </p>
            <p v-if="srtMessage" class="local-error" role="alert">{{ srtMessage }}</p>
          </div>
        </section>
        <aside v-if="!media && !demoSelection && !cs50Handoff" class="local-lesson-card">
          <a :href="`./local.html?lang=${locale}&sample=lesson&chat=1`" class="local-lesson-thumb" tabindex="-1" aria-hidden="true">
            <img :src="'./sample/lesson.jpg'" alt="" width="960" height="540">
            <span>00:25</span>
          </a>
          <h2>{{ t.tryLesson }}</h2>
          <div class="local-ai-links">
            <a class="preview-link" :href="`./local.html?lang=${locale}&sample=lesson&chat=1`">{{ t.chatTry }}</a>
            <a class="preview-link" :href="`./local.html?lang=${locale}&sample=lesson&proof=1`">{{ t.practice }}</a>
          </div>
        </aside>
      </div>
      <button v-if="!ready" class="local-more preview-link" type="button" :aria-expanded="showImportOptions" :disabled="pairedOperationBlocked || !!pendingVideo"
        @click="expandedFiles = !expandedFiles">{{ t.openMore }}</button>
      <div v-show="showImportOptions">
        <LocalDraftPanel :locale="locale" :can-save="draftReady && hasDraftEdits" :ready="draftReady"
          :replacing="hasDraftEdits" :reading="readingDraft" :pending="pendingDraft" :progress="draftProgress" :feedback="draftFeedback"
          @save="saveDraft" @open="chooseSavedDraft" @restore="restoreDraft" @dismiss="dismissDraft" @cancel="cancelDraft()" />
        <LocalOtioPanel :locale="locale" :ready="otioReady" :replacing="manualRanges.length > 0"
          :disabled="otioDisabled" :reading="readingOtio" :pending="pendingOtio" :progress="otioProgress" :feedback="otioFeedback"
          @open="chooseSavedOtio" @apply="applyImportedOtio" @dismiss="dismissOtio" @cancel="cancelOtio()" />
      </div>
      <aside v-if="!ready && !cs50Handoff" id="local-ai-workbench" class="local-ai-workbench" aria-labelledby="local-ai-heading">
        <div><h2 id="local-ai-heading">{{ t.aiWorkbench }}</h2><p>{{ t.aiRequirements }}</p></div>
        <div class="local-ai-links">
          <a class="preview-link" href="./livecut-workbench-fast.zip" download="livecut-workbench-fast.zip">{{ t.aiDownload }}</a>
          <a id="local-own-video-ai" class="preview-link" :href="t.aiSetupUrl" target="_blank" rel="noopener noreferrer">{{ t.aiSetup }}</a>
        </div>
      </aside>

      <details v-if="draftReview" class="local-review" :class="{ 'review-needed': draftReview.status === 'NEEDS_REVIEW' }">
        <summary>
          <strong>{{ draftReview.status === 'NEEDS_REVIEW' ? t.draftFlag : t.draftFound }}</strong>
          <span>{{ draftReview.brief }}</span>
        </summary>
        <p><b>{{ t.originalBrief }}</b> {{ draftReview.brief }}</p>
        <p><b>{{ t.reviewReason }}</b> {{ draftReview.reason }}</p>
      </details>
      <div v-if="ready" class="local-assist" :class="{ paired: !!subtitles && !practiceTopic }">
        <LocalSpeechPanel v-if="media && ready && !subtitles" :key="chatSource" :source="chatSource"
          :locale="locale" :file="media.file" :duration-ms="durationMs" :busy="chatBusy" :position="sourceMs"
          :playing="sourcePlaying && !sequence" @apply="useSpeech" @listen="listenToSpeech" @pause="stopPlayback" />
        <LocalChatCut v-if="media && ready && subtitles" :key="sourceSession" :source="chatSource"
          :locale="locale" :duration-ms="durationMs" :cues="cues" :sample="chatLesson === subtitles"
          :ranges="manualRanges" :busy="chatBusy" :can-undo="!!chatUndo"
          can-correct :practice-topic="practiceTopic" @proof="reviewSpelling" @apply="applyChatCut" @undo="undoChatCut" @seek="inspectChatCut" />
        <LocalProofPanel v-if="media && ready && subtitles" ref="proofPanel" :key="'proof-' + sourceSession"
          :source="chatSource" :captions="subtitles" :locale="locale" :duration-ms="durationMs"
          :busy="chatBusy" :playing="sourcePlaying && !sequence" :practice="!!practiceTopic"
          @change="correctSubtitles" @listen="listenToSpeech" @pause="stopPlayback" />
      </div>
      <div v-show="ready" class="local-workbench">
        <section class="preview-panel preview-watch" aria-labelledby="local-monitor-heading">
          <header class="preview-panel-heading"><h2 id="local-monitor-heading">{{ t.monitor }}</h2>
            <span class="preview-current-mode">{{ activeJoin ? (activeJoin === 'context' ? t.contextPreview : t.join) : t[monitorMode] }}</span>
          </header>
          <div class="preview-monitor local-monitor">
            <video v-if="media" :key="media.url" ref="player" :src="media.url" :aria-label="t.monitor" preload="metadata" playsinline
              @loadedmetadata="videoMetadata" @error="videoFailed" @timeupdate="onMedia" @playing="onMedia"
              @seeking="onMedia" @seeked="onMedia" @pause="onMedia" @ended="onMedia" />
            <p v-else>{{ t.chooseVideo }}</p>
            <div v-if="showSubtitles && currentCues.length" class="local-captions" aria-hidden="true">
              <span v-for="cue in currentCues" :key="cue.id" class="local-caption-line">{{ cue.text }}</span>
            </div>
          </div>
          <div class="local-source-control">
            <input type="range" min="0" :max="durationMs" step="1" :value="sourceMs" :disabled="!ready"
              :aria-label="t.sourcePosition" :aria-valuetext="topicTime(sourceMs)"
              @input="seekSource(($event.target as HTMLInputElement).valueAsNumber)">
            <div class="local-source-times">
              <span class="preview-clock"><button id="local-source-clock" ref="sourceTimeClock" class="local-source-jump" type="button"
                :disabled="!sourceSeekReady" :aria-label="`${t.goToSourceTime} ${topicTime(sourceMs)}`" :aria-expanded="sourceTimeDraft !== null"
                aria-controls="local-source-seek" :title="t.goToSourceTime" @click="openSourceTime">{{ topicTime(sourceMs) }}</button> / {{ topicTime(durationMs) }}</span>
              <div class="local-source-nudges" role="group" :aria-label="t.nudgeSource">
                <button class="preview-button" type="button" :disabled="!sourceSeekReady || sourceMs <= 0" :aria-label="t.sourceBack" @click="nudgeSource(-1000)">{{ t.backSecond }}</button>
                <button class="preview-button" type="button" :disabled="!sourceSeekReady || sourceMs >= durationMs" :aria-label="t.sourceForward" @click="nudgeSource(1000)">{{ t.forwardSecond }}</button>
              </div>
            </div>
          </div>
          <form v-if="sourceTimeDraft !== null" id="local-source-seek" class="local-source-seek" @submit.prevent="submitSourceTime" @keydown.esc.prevent.stop="closeSourceTime(true)">
            <label for="local-source-time">{{ t.sourceTime }}</label>
            <input id="local-source-time" ref="sourceTimeInput" v-model="sourceTimeDraft" type="text" enterkeyhint="go" autocomplete="off" spellcheck="false"
              :aria-invalid="sourceTimeIssue ? true : undefined" :aria-describedby="sourceTimeIssue ? 'local-source-time-error' : undefined" @input="sourceTimeIssue = null">
            <button type="submit" class="preview-button preview-primary">{{ t.go }}</button>
            <button type="button" class="preview-button" :aria-label="t.cancelSourceSeek" @click="closeSourceTime(true)">{{ t.cancelRefine }}</button>
            <p v-if="sourceTimeIssue" id="local-source-time-error" class="local-source-seek-error local-error" role="alert">
              {{ sourceTimeIssue === 'invalid' ? t.sourceTimeInvalid : t.sourceTimeOutside(topicTime(durationMs)) }}
            </p>
          </form>
          <div class="preview-transport local-transport">
            <button type="button" class="preview-button preview-primary" :disabled="!ready || !total" @click="playCut">{{ activeJoin ? t.stopJoin : sequence ? t.pauseCut : t.playCut }}</button>
            <button type="button" class="preview-button" :disabled="!ready" @click="playSource()">{{ sourcePlaying && !sequence ? t.pauseSource : t.playSource }}</button>
            <label class="local-option"><input v-model="showSubtitles" type="checkbox" :disabled="!subtitles">{{ t.showSubtitles }}</label>
          </div>
          <p v-if="playbackIssue" class="local-playback-error local-error" role="alert">{{ t.failedPlayback }}</p>
          <LocalJoinReview v-if="joins.length || joinUndo" :locale="locale" :rows="joins" :total="total"
            :limit="cutLimit" :active="activeJoin" :busy="chatBusy" :added="joinUndo?.added ?? 0"
            :manual="editMode === 'manual'" :editing="!!manualPanel?.editing"
            @listen="listenJoin" @restore="addJoinLead" @undo="undoJoinLead" @stop="stopJoin" />
        </section>

        <section class="preview-panel preview-transcript local-transcript" :aria-label="t.editMethod">
          <div class="local-edit-method" role="group" :aria-label="t.editMethod">
            <button ref="timeModeButton" type="button" class="preview-button" :class="{ 'preview-primary': editMode === 'manual' }" :aria-pressed="editMode === 'manual'"
              aria-controls="local-manual-editor" @click="chooseEditMode('manual')">{{ t.byTime }}</button>
            <button type="button" class="preview-button" :class="{ 'preview-primary': editMode === 'subtitles' }" :aria-pressed="editMode === 'subtitles'"
              aria-controls="local-subtitle-editor" @click="chooseEditMode('subtitles')">{{ t.bySubtitles }}</button>
          </div>
          <p class="local-refine-status" :class="{ 'preview-screen-reader': !timeRefinementComplete }" role="status">{{ timeRefinementComplete ? t.rangesCopied : '' }}</p>
          <LocalManualRanges v-show="editMode === 'manual'" :key="(media?.url ?? '') + ':' + manualFormRevision" id="local-manual-editor" :locale="locale" :source-ms="sourceMs"
            ref="manualPanel" :cues="cues"
            :read-playhead="readPlayhead" :duration-ms="durationMs" :ranges="manualRanges" :disabled="!ready" @update:ranges="changeManualRanges" @seek="seekSource" />
          <div v-show="editMode === 'subtitles'" id="local-subtitle-editor" @keydown.esc="rangeAnchor && cancelCueRange()">
            <header class="preview-panel-heading"><h2 id="local-transcript-heading">{{ t.transcript }}</h2><span class="preview-panel-count">{{ t.count(kept.size, cues.length) }}</span></header>
            <template v-if="subtitles">
              <div class="local-transcript-tools">
                <div class="local-subtitle-search">
                  <input id="local-subtitle-query" v-model="query" type="search" :aria-label="t.search" :placeholder="t.search">
                  <button v-if="ready && cues.length > pageSize" id="local-cue-locate" type="button" class="local-cue-link"
                    :title="t.locateHelp" :disabled="!sourceSeekReady || readingSrt || outsideCount === cues.length"
                    @click="locatePlayhead">{{ t.locate }}</button>
                </div>
                <button v-if="contextHit" id="local-cue-back-to-results" type="button" class="local-cue-link"
                  @click="backToResults">{{ t.backToHits }}</button>
                <p v-if="!ready" class="local-transcript-notice">{{ t.needVideo }}</p>
                <p v-if="outsideCount" class="local-transcript-notice">{{ t.outside(outsideCount) }}</p>
                <p v-if="clippedCount" class="local-transcript-notice">{{ t.clipped(clippedCount) }}</p>
              </div>
              <div v-if="rangeAnchor" class="local-refine local-cue-selection" role="group" aria-labelledby="local-cue-range-summary">
                <div id="local-cue-range-summary" role="status">
                  <template v-if="proposedRange">
                    <strong>{{ topicTime(proposedRange.start) }} – {{ topicTime(proposedRange.end) }}</strong>
                    <p>{{ t.rangeSummary(proposedRange.ids.size, proposedRange.added, topicTime(proposedRange.duration)) }}</p>
                  </template>
                  <p v-else>{{ t.rangeHint(topicTime(rangeAnchor.start_ms)) }}</p>
                </div>
                <div class="local-refine-actions">
                  <button v-if="proposedRange" id="local-cue-range-apply" type="button" class="preview-button preview-primary"
                    :disabled="!proposedRange.added" aria-describedby="local-cue-range-summary" @click="keepCueRange">{{ t.applyRange }}</button>
                  <button id="local-cue-range-cancel" type="button" class="preview-button" @click="cancelCueRange">{{ t.cancelRange }}</button>
                </div>
              </div>
              <div v-else-if="canRefineTime" class="local-refine">
                <div v-if="pendingTimeRefinement" class="local-refine-confirm" role="group" aria-labelledby="local-refine-title"
                  aria-describedby="local-refine-description" @keydown.esc.stop="cancelTimeRefinement">
                  <strong id="local-refine-title">{{ t.replaceRangesTitle }}</strong>
                  <p id="local-refine-description">{{ t.replaceRangesHelp }}</p>
                  <div class="local-refine-actions">
                    <button ref="cancelRefineButton" type="button" class="preview-button" @click="cancelTimeRefinement">{{ t.cancelRefine }}</button>
                    <button type="button" class="preview-button preview-primary" @click="confirmTimeRefinement">{{ t.replaceRanges }}</button>
                  </div>
                </div>
                <template v-else>
                  <button ref="refineTimeButton" type="button" class="preview-button" :disabled="overRangeLimit" aria-describedby="local-refine-help" @click="requestTimeRefinement">{{ t.refineTime }}</button>
                  <p id="local-refine-help">{{ overRangeLimit ? t.rangeLimit : t.refineHelp }}</p>
                </template>
              </div>
              <p class="preview-screen-reader" role="status">{{ rangeAdded ? t.rangeKept(rangeAdded) : '' }}</p>
              <ol v-if="shownCues.length" ref="cueList" class="preview-lines local-lines">
                <li v-for="cue in shownCues" :id="`local-cue-${cue.id}`" :key="cue.id" class="preview-line" tabindex="-1"
                  :class="{ 'line-current': ready && activeCue === cue.id, 'line-kept': kept.has(cue.id),
                    'line-hit': contextHit?.cue === cue, 'line-pending': rangeAnchor === cue || proposedRange?.ids.has(cue.id) }">
                  <button type="button" class="preview-line-text" :disabled="!ready || cue.start_ms >= durationMs"
                    :aria-current="ready && activeCue === cue.id ? 'true' : undefined" @click="seekCue(cue)">
                    <time>{{ topicTime(cue.start_ms) }} – {{ topicTime(cue.end_ms) }}</time><span class="local-cue-text">{{ cue.text }}</span>
                    <small v-if="ready && cue.start_ms >= durationMs">{{ t.outsideCue }}</small>
                    <small v-else-if="ready && cue.end_ms > durationMs">{{ t.clippedCue }}</small>
                  </button>
                  <div class="local-cue-actions">
                    <button v-if="query.trim() && !contextHit" type="button" class="local-cue-link" :data-cue-context="cue.id"
                      :aria-label="t.contextCue(cue.id)" @click="showCueContext(cue)">{{ t.context }}</button>
                    <button type="button" class="local-cue-link" :data-cue-range="cue.id"
                      :disabled="!canSelectRange || cue.start_ms >= durationMs"
                      :aria-label="rangeAnchor ? t.endCue(cue.id) : t.startCue(cue.id)"
                      @click="selectRangeBoundary(cue)">{{ rangeAnchor ? t.endRange : t.startRange }}</button>
                  </div>
                  <label class="preview-keep"><input type="checkbox" :checked="kept.has(cue.id)" :aria-label="t.keepCue(cue.id)"
                    :disabled="!ready || cue.start_ms >= durationMs" @change="toggleCue(cue, $event)"><span aria-hidden="true">{{ t.keep }}</span></label>
                </li>
              </ol>
              <p v-else class="local-empty" role="status">{{ t.noMatches }}</p>
              <div v-if="pageCount > 1" class="local-pager">
                <button type="button" class="preview-button" :disabled="page === 0" @click="page--">{{ t.previous }}</button>
                <p role="status">{{ t.page(page + 1, pageCount) }}</p>
                <button type="button" class="preview-button" :disabled="page + 1 === pageCount" @click="page++">{{ t.next }}</button>
              </div>
            </template>
            <p v-else class="local-empty">{{ t.chooseSrt }}</p>
          </div>
        </section>

        <section class="preview-panel preview-timeline" aria-labelledby="local-timeline-heading">
          <header class="preview-panel-heading"><h2 id="local-timeline-heading">{{ t.timeline }}</h2><span v-if="total" class="preview-panel-count">{{ topicTime(total) }}</span></header>
          <div class="preview-timeline-body">
            <CutScrubber v-if="total && media" :key="media.url" :parts="parts" :position-ms="positionMs" :locale="locale"
              :video-url="media.url" :source-aspect="sourceAspect" @seek="seekCut" />
            <p v-else class="preview-empty">{{ editMode === 'manual' ? t.selectRanges : t.selectCues }}</p>
            <p v-if="parts.length > 12" class="local-preview-note">{{ t.previewLimit }}</p>
            <p class="local-preview-note" role="status" :class="{ 'preview-screen-reader': !previewStatus }">{{ previewStatus ? t[previewStatus] : '' }}</p>
          </div>
          <div class="local-mp4">
            <div class="local-mp4-copy">
              <p v-if="overTime" id="local-cut-over" role="status">{{ overTime }}</p>
              <p id="local-mp4-hint">{{ t.mp4Hint(mp4Minutes) }}</p>
              <p v-if="!mp4Supported" class="local-transcript-notice">{{ t.mp4Unavailable }}</p>
              <p v-else-if="total > maxLocalMp4Ms" class="local-transcript-notice">{{ t.mp4TooLong }}</p>
              <p v-else-if="longBrowserCut" class="local-transcript-notice">{{ t.mp4Long }}</p>
              <div v-if="offerLocalRender" class="local-render-guide">
                <p>{{ longBrowserCut && !mp4Feedback?.error ? t.mp4Alternative : t.renderTip }}</p>
                <a class="preview-link" target="_blank" rel="noopener noreferrer"
                  :href="'https://github.com/Lshiii/LiveCut-AI/blob/main/docs/rough-cut-cli.md#' + (locale === 'en' ? 'render-draft' : 'render-local')">{{ t.renderLocal }} ↗</a>
                <p v-if="draftFeedback === 'saved' && !postExportDraftActive" role="status">{{ t.postExportDraftSaved }}</p>
              </div>
              <div v-if="mp4Progress !== null" class="local-mp4-progress">
                <p role="status">{{ mp4Stopping ? t.mp4Stopping : t.mp4Rendering }}</p>
                <progress :aria-label="t.mp4Progress" max="100" :value="mp4Progress"></progress>
                <span aria-hidden="true">{{ mp4Progress }}%</span>
              </div>
              <p v-else-if="mp4Feedback" class="preview-handoff-status" :data-error="!!mp4Feedback.error" role="status">
                {{ t[mp4Feedback.key] }}
              </p>
              <div v-if="mp4Progress === null && mp4Feedback?.key === 'mp4Downloaded' && !mp4Feedback.error"
                class="preview-post-export" role="group" :aria-label="t.postExportLinks">
                <a class="preview-link" href="https://github.com/Lshiii/LiveCut-AI" target="_blank" rel="noopener noreferrer">{{ t.postExportGithub }}</a>
                <a class="preview-link" href="https://github.com/Lshiii/LiveCut-AI/issues/new/choose" target="_blank" rel="noopener noreferrer">{{ t.postExportFeedback }}</a>
                <button id="local-post-export-draft" type="button" class="preview-link"
                  :disabled="!draftReady || !hasDraftEdits || readingDraft || draftProgress !== null || !!pendingVideo"
                  :aria-busy="postExportDraftSaving || undefined"
                  :aria-describedby="postExportDraftMessage ? 'local-post-export-draft-status' : undefined"
                  @click="saveDraft(true)">{{ t.postExportDraft }}</button>
                <!-- LocalDraftPanel remains the sole live announcement for this shared operation. -->
                <p v-if="postExportDraftMessage" id="local-post-export-draft-status" class="preview-handoff-status"
                  :data-error="postExportDraftError">{{ postExportDraftMessage }}</p>
              </div>
            </div>
            <div class="local-export">
              <label class="local-option"><input v-model="includeAudio" type="checkbox">{{ t.audio }}</label>
              <button v-if="mp4Progress !== null" type="button" class="preview-button" :disabled="mp4Stopping" @click="cancelMp4()">{{ t.cancelMp4 }}</button>
              <button v-if="offerLocalRender && !canRenderMp4" type="button" class="preview-button preview-primary"
                :disabled="!draftReady || readingDraft || !!pendingVideo || !!draftProgress" @click="saveDraft()">{{ t.saveForRender }}</button>
              <button v-else type="button" class="preview-button preview-primary" :disabled="!canRenderMp4 || !!pendingVideo?.paired"
                :aria-disabled="mp4Progress !== null || undefined"
                :aria-describedby="overTime ? 'local-cut-over local-mp4-hint' : 'local-mp4-hint'" @click="downloadMp4">{{ t.renderMp4 }}</button>
            </div>
          </div>
          <div class="preview-handoff">
            <div class="preview-handoff-copy">
              <p id="local-handoff-instructions">{{ overRangeLimit ? t.rangeLimit : t.handoff }}</p>
              <p id="local-srt-handoff">{{ !subtitles ? t.noCutSrt : total && !cutSrt ? t.emptyCutSrt : t.srtHandoff }}</p>
              <p v-if="exportStatus" class="preview-handoff-status" :data-error="exportStatus === 'failedDownload' || exportStatus === 'failedSrtDownload'"
                role="status">{{ t[exportStatus] }}</p>
            </div>
            <div class="local-export">
              <button type="button" class="preview-button" :disabled="!cutSrt"
                aria-describedby="local-srt-handoff" @click="downloadSrt">{{ t.downloadSrt }}</button>
              <button type="button" class="preview-button preview-primary" :disabled="!total || overRangeLimit"
                aria-describedby="local-handoff-instructions" @click="downloadOtio">{{ t.download }}</button>
            </div>
          </div>
        </section>
      </div>
      <LocalOfflinePanel :locale="locale" />
      <footer class="preview-footer local-licenses">
        <a class="preview-link" href="./THIRD-PARTY-NOTICES.md" target="_blank" rel="noopener noreferrer">{{ t.notices }}</a>
        <a v-if="ready" class="preview-link" :href="t.aiSetupUrl" target="_blank" rel="noopener noreferrer">{{ t.aiWorkbench }}</a>
        <a class="preview-link" href="https://github.com/Vanilagy/mediabunny/tree/52ca0157194bad6ae3f2a4238cf7cffaa7b8449a" target="_blank" rel="noopener noreferrer">{{ t.mediabunny }}</a>
      </footer>
    </main>
  </div>
</template>

<style scoped>
.local-files-drag-over { outline: 2px solid var(--preview-green); outline-offset: 2px; }
.local-file-pair { grid-column: 1 / -1; border-bottom: 1px solid var(--preview-line); background: #f0f6f2; }
.local-file-pair + .local-file { border: 0; }
.local-file-pair .local-picker { grid-row: auto; }
.local-file-pair .local-picker:hover .preview-button { color: #fff; }
@media (max-width: 550px) {
  .local-file-pair { grid-template-columns: minmax(0, 1fr); }
  .local-file-pair .local-picker { grid-column: 1; justify-self: start; }
}
</style>
