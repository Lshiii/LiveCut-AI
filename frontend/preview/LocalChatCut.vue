<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { transcriptTime } from '../src/transcriptSearch'
import { downloadBlob } from '../src/useMp4Export'
import type { SequencePreviewPart } from '../src/sequencePreview'
import type { LocalCue } from './localCut'
import type { ProofHint } from './localCorrections'
import { spellingHints } from './spellingHints'
import { makeChatCut, readChatCut, type ChatCutRequest, type ChatCutResult } from './localChatCut'
import { makeChatOutline, type ChatOutline } from './chatOutline'
import ChatOutlinePicker from './ChatOutlinePicker.vue'
import { adjustQuickRange, edgeActions, parseCourseBrief, parseCutBrief, readBriefDuration, selectQuickRanges,
  captionHints, localTopics, matchCutTopics, type EdgeAction, type QuickCut, type QuickRange } from './quickCut'
import './local-chat-cut.css'

const props = defineProps<{
  source: number
  locale: 'zh-CN' | 'en'
  durationMs: number
  cues: readonly LocalCue[]
  sample: boolean | 'course'
  ranges: readonly SequencePreviewPart[]
  busy: boolean
  canUndo: boolean
  canCorrect?: boolean
  practiceTopic?: string
  startWithTopics?: boolean
  initialBrief?: string
  startWithOutline?: boolean
  freshCourse?: boolean
}>()
const emit = defineEmits<{
  seek: [startMs: number, endMs: number, skipped?: boolean]
  apply: [source: number, previous: readonly SequencePreviewPart[], ranges: readonly SequencePreviewPart[], seconds: number]
  undo: []
  proof: [source: number, hint: ProofHint]
  dismissPreview: []
  pendingSelection: [pending: boolean]
}>()
const copy = {
  'zh-CN': {
    title: '按主题粗剪', intro: '用字幕里的词找片段，每行一个主题，最多 5 个。浏览器本地匹配，不调用模型。',
    withChat: '用 AI 对话剪', withWords: '本机匹配', longPrompt: '先选章节', more: '重新选章节',
    discard: '清除选段回复，重新选章节',
    guide: '写下剪辑要求。复制提示词到常用的 AI 对话，再把回复贴回来。网页不会自动发送素材。',
    longGuide: '先从目录选章节，只把相关原句交给 AI。也可以直接生成完整提示词。',
    taskExample: '一分钟讲清适用条件，再给一个实际例子，跳过开场。',
    inspect: '已准备好原句和前后文。复制新提示词给 AI，再把选段回复贴回来。',
    open: '开始粗剪', close: '收起', applied: '已应用到时间线。可以预览成片或按时间微调。', undo: '撤销本次应用',
    suggest: '生成粗剪', invalid: '请填写 1–5 个主题，并检查字幕时间。', quick: '字幕匹配结果',
    method: '保留的主题平分时长，按原片顺序合并重叠片段。请回看核对上下文。',
    exclude: '跳过含这些词的句子', optional: '选填', examples: '抽奖\n右下角',
    excludeHint: '每行一个词或短语，最多 5 个，每个最多 100 字。仅按字幕原词匹配。AI 提示词也会跳过这些句子。',
    invalidFilter: '请至少保留一个主题。排除词最多 5 个，每个需含文字或数字，长度不超过 100 字。',
    excluded: (n: number) => '已跳过 ' + n + ' 条字幕', noMatch: '未命中',
    count: (n: number) => n + ' 句', reviewSkipped: '查看跳过的原句',
    emptyFilter: '筛选后未能生成提示词。请检查排除词、字幕范围和 1 MiB 的大小上限。',
    missedExclusions: '未命中的排除词', hint: '请换成字幕中的原话。例如用 154.9 排除具体报价。',
    english: '示例使用对应的英文要求匹配英文字幕。', try: '试试两个主题',
    preset: '切换课程示例', custom: '自定义要求', editTopics: '改主题与时长', collapseTopics: '收起设置',
    css: 'CSS 颜色优先级 · AI 示例', localMatch: '本机字幕匹配', play: '回看', reversible: '应用后可撤销',
    captionCount: (n: number, limit: number | string) => n.toLocaleString('zh-CN') + ' 条 · 上限 ' + limit + ' 秒',
    courseHint: '输入英文关键词或常见中文课程主题，最多 5 个。浏览器用课程词表匹配英文字幕。',
    unknown: '课程词表未识别，请改用英文或换个说法', limitError: '请在要求中只写一个 1–180 秒的成片上限。',
    fromBrief: (n: number, used: number) => n === used ? '已按剪辑要求设为 ' + used + ' 秒。' : '要求中指定 ' + n + ' 秒，本次上限 ' + used + ' 秒。',
    searchTerms: '检索词', briefLabel: '本次要求',
    missed: '没有找到足够匹配的字幕', short: '时限内没有合适的片段，试试增加秒数或拆分主题',
    sound: '字幕里有读音相近的词。点开回听，确认后才能改字。', numbers: '回听带数字的字幕',
    spelling: '字幕里有拼写相近的词，请点开核对。', practice: '点开下面的词，核对原文和替换结果。',
    numberHint: '请核对数字和单位。如果商品和价格分开讲，可以分两行找。',
    changed: '字幕已修改。请用新字幕生成提示词，旧回复已清除。',
    occurrences: (count: number) => count + ' 处', checking: '正在查找同音词…',
    related: '字幕里有这些近似词，点选可换词重试', partial: '只应用已匹配的片段',
    retryTerms: '试试字幕里出现的词。只更换检索词，保留原要求。',
    restoreTerms: '按原要求重试', localTerms: '当前检索词',
    separate: '分开查找', together: '按原行查找', split: '拆成多个主题', grouping: '每行一个主题',
    tryChat: '本机匹配需要字幕原词。跨语言或换种说法时，可以用 AI 对话选段。',
    next: '换一段', context: '查看字幕与调整剪点', match: '命中原句', ai: '需要更复杂的剪法？把提示词交给常用的 AI，再贴回回复。',
    focus: '只给 AI 当前选段和前后各 30 秒的字幕', focused: '已按候选选段补入前后各 30 秒的字幕。', reopen: '返回已有 AI 回复',
    addBefore: '前补一句', trimFirst: '去掉首句', trimLast: '去掉尾句', addAfter: '后补一句', resetEdges: '还原剪点',
    edgeHint: '调整须保留命中原句，不能与其他片段重叠或超出总时长。', adjusted: '已调整剪点。如需换段，请先还原剪点。',
    sample: '说明什么条件下可以复用过期缓存，以及结构版本变化时应该怎么做。保留完整解释。',
    course: '用一分钟解释，为什么蓝色规则写在后面，Hello 仍是红色？保留 div 和 Foo 的设置、最初显示蓝色、红色覆盖蓝色、交换规则顺序及原因。删掉重复讲解。',
    courseNote: '示例复用 Codex 根据英文要求和 57 条字幕选出的 4 段。点击不会调用模型。',
    courseConfirm: '将替换当前回放选段。撤销时也会恢复尚未应用的剪点。',
    brief: '想保留什么？', placeholder: '领券条件\n到手价',
    limit: '上限（1–180 秒）', prepare: '生成 AI 提示词', scope: '限定 AI 提示词的字幕范围', scopeHint: '每行一个词，最多 5 个，每个最多 100 字。只带上命中句和前后约 30 秒的字幕。留空使用全部可播放字幕。',
    keywords: '关键词', tooMany: '请检查关键词数量和长度。', noText: '找不到可用字幕或提示词超过 1 MiB。请调整关键词或检查字幕时间。',
    size: (used: number, all: number, chars: string) => `包含 ${used} / ${all} 条字幕，约 ${chars} 字符`,
    absent: '未匹配的词', prompt: '发给 AI 的内容', copy: '复制提示词', download: '下载 TXT',
    privacy: '网页不会自动发送内容。提示词含剪辑要求和字幕，粘贴或上传到外部服务前请检查隐私。',
    large: '内容较长。可限定关键词，或把 TXT 交给支持长文件的 AI。',
    copied: '已复制。请粘贴到 AI 对话中。', manual: '请手动复制上方内容，或下载 TXT。', fileError: '下载失败，请直接复制。',
    answer: '粘贴 AI 返回的 JSON', answerHint: '只粘贴包含 id 和 ranges 的回复。', review: '核对选段',
    example: '填入示例回复', exampleNote: '这是内置的示例选段，未调用模型。', reviewed: '候选片段',
    summary: (n: number, time: string) => `${n} 段 · 合计 ${time}`,
    jump: (n: number) => `回看第 ${n} 段`, lines: (a: number,b: number) => `字幕 ${a}–${b}`,
    verify: '请核对原片。剪辑会保留每段首尾之间的停顿。', apply: '应用到时间线',
    confirm: '将替换已有的时间选段，按字幕勾选的内容保留。', replace: '替换时间选段', cancel: '取消',
    format: '请只粘贴完整的 JSON，保留 id 和 ranges 两项。', mismatch: '这份回复与当前提示词不匹配。请用最新提示词重新询问。',
    range: '检查字幕序号。只可选择所提供的连续字幕，按原片顺序最多 12 段，区间不能重叠。',
    duration: '选段超出时长上限。请让 AI 缩短选段，或调整上限后重新生成提示词。',
    empty: '回复没有选中任何片段。试试更具体的要求，或扩大字幕范围。', tooLarge: '回复超过 4 KiB，请仅保留简短的 JSON。',
    busy: '请先完成当前操作，再应用或撤销剪辑。',
  },
  en: {
    title: 'Cut by topic', intro: 'Use words from the subtitles. Enter up to five topics, one per line. Matching runs in your browser without a model.',
    withChat: 'Use your AI chat', withWords: 'Match locally', longPrompt: 'Choose sections', more: 'Change sections',
    discard: 'Clear clip reply and change sections',
    guide: 'Describe your cut. Copy the prompt into your AI chat, then paste its reply here. Nothing is sent automatically.',
    longGuide: 'Use the outline to share relevant captions with AI or prepare a full prompt directly.',
    taskExample: 'Explain the conditions with one real example in a minute. Skip the introduction.',
    inspect: 'The original lines and context are ready. Copy this new prompt into your chat and bring the clip selection back.',
    open: 'Start a rough cut', close: 'Collapse', applied: 'Applied to the timeline. Preview the cut or refine it by time.', undo: 'Undo this edit',
    suggest: 'Suggest a cut', invalid: 'Enter 1–5 topics and check subtitle timing.', quick: 'Subtitle matches',
    method: 'Kept topics share the time equally. Overlapping clips merge in source order. Play them to check context.',
    exclude: 'Skip sentences containing', optional: 'Optional', examples: 'Giveaway\nSponsor',
    excludeHint: 'One word or phrase per line, up to 5 of 100 characters each. Matches the subtitle wording. The AI prompt also skips these sentences.',
    invalidFilter: 'Keep at least one topic. Use up to 5 exclusions of 100 characters each, including a letter or number.',
    excluded: (n: number) => n + (n === 1 ? ' cue skipped' : ' cues skipped'), noMatch: 'No match',
    count: (n: number) => n + (n === 1 ? ' sentence' : ' sentences'), reviewSkipped: 'Review skipped lines',
    emptyFilter: 'Could not build the prompt. Check exclusions, subtitle scope and the 1 MiB size limit.',
    missedExclusions: 'Unmatched exclusions', hint: 'Use wording from the source. For prices, try the actual amount.',
    english: 'This sample matches the English brief against English subtitles. Use English for new topics.', try: 'Try two topics',
    preset: 'Choose a lecture example', custom: 'Custom topics', editTopics: 'Edit topics & limit', collapseTopics: 'Hide settings',
    css: 'CSS colors · AI example', localMatch: 'Match by subtitle', play: 'Play', reversible: 'You can undo this edit',
    captionCount: (n: number, limit: number | string) => n.toLocaleString('en') + ' cues · ' + limit + ' s limit',
    courseHint: 'Use up to five English keywords or common Chinese lecture topics. This browser uses a course glossary.',
    unknown: 'Not in the lecture glossary. Try English or rephrase', limitError: 'Use one cut limit of 1–180 whole seconds in the brief.',
    fromBrief: (n: number, used: number) => n === used ? 'Set to ' + used + ' s from your brief.' : 'Your brief specifies ' + n + ' s. This cut is limited to ' + used + ' s.',
    searchTerms: 'Search terms', briefLabel: 'Your brief',
    missed: 'No close subtitle match', short: 'No suitable clip fits. Allow more time or split the topic.',
    sound: 'Similar Mandarin pronunciations found. Listen before correcting the text.', numbers: 'Check lines with numbers',
    spelling: 'Similar spelling found. Check the source before replacing.', practice: 'Choose the word below to compare the original and revised lines.',
    numberHint: 'Check the number and unit. Try separate lines for a product and a price mentioned apart.',
    changed: 'The captions changed. The old reply was cleared. Build a new prompt to continue.',
    occurrences: (count: number) => count === 1 ? '1 match' : count + ' matches', checking: 'Checking Mandarin pronunciations…',
    related: 'Similar words in the subtitles. Choose one to retry', partial: 'Apply matched clips only',
    retryTerms: 'Try a phrase from the captions. Your original brief stays intact.',
    restoreTerms: 'Retry original search', localTerms: 'Searching for',
    separate: 'Separate topics', together: 'Use one topic per line', split: 'Split into topics', grouping: 'One topic per line',
    tryChat: 'Local matching uses the words in the captions. Try your AI chat for translations or paraphrases.',
    next: 'Another clip', context: 'Review lines and trim', match: 'Matched line', ai: 'Need more control? Send the prompt to your preferred AI, then paste its reply here.',
    addBefore: 'Add before', trimFirst: 'Trim first', trimLast: 'Trim last', addAfter: 'Add after', resetEdges: 'Reset trims',
    edgeHint: 'Keep the matched lines, avoid overlapping clips and stay within the total limit.', adjusted: 'Trims applied. Reset trims to switch clips.',
    sample: 'Explain when it is safe to reuse a stale cache value and what to do if the schema version changes. Keep the complete explanation.',
    focus: 'Only include the current clips and 30 seconds on each side', focused: 'The prompt includes the selected clips and 30 seconds on each side.', reopen: 'Return to your AI reply',
    course: 'Make a one-minute answer to "Why is Hello still red when the blue rule comes last?" Keep the div and Foo setup, the original blue result and red override, then the reversed rules and the explanation. Cut repeated narration.',
    courseNote: 'The sample reuses four clips Codex selected from 57 cues for the English brief. No model runs here.',
    courseConfirm: 'Replace the current cut? Undo also restores any unapplied edits.',
    brief: 'What should the cut keep?', placeholder: 'Coupon conditions\nFinal price',
    limit: 'Limit (1–180 s)', prepare: 'Build AI prompt', scope: 'Limit subtitles in the AI prompt', scopeHint: 'One phrase per line, up to 5 phrases of 100 characters each. Include matches and about 30 seconds on either side. Leave blank for all playable cues.',
    keywords: 'Keywords', tooMany: 'Check the number and length of the phrases.', noText: 'No usable subtitles or the prompt exceeds 1 MiB. Adjust the keywords or check subtitle timing.',
    size: (used: number, all: number, chars: string) => `${used} of ${all} cues · about ${chars} characters`,
    absent: 'No matches for', prompt: 'Message for your AI', copy: 'Copy prompt', download: 'Download TXT',
    privacy: 'This page sends nothing automatically. Review the brief and subtitles for private content before pasting or uploading them to another service.',
    large: 'For long transcripts, narrow the keywords or use the TXT with an AI that supports large files.',
    copied: 'Copied. Paste it into your AI chat.', manual: 'Copy the text above manually or download the TXT.', fileError: 'Download failed. Copy the prompt instead.',
    answer: 'Paste the JSON reply', answerHint: 'Paste just the reply with id and ranges.', review: 'Review clips',
    example: 'Use sample reply', exampleNote: 'This built-in example makes no model request.', reviewed: 'Suggested clips',
    summary: (n: number, time: string) => `${n} ${n === 1 ? 'clip' : 'clips'} · ${time} total`,
    jump: (n: number) => `Check clip ${n}`, lines: (a: number,b: number) => `Cues ${a}–${b}`,
    verify: 'Check the source. Each clip includes pauses between its first and last cues.', apply: 'Apply to timeline',
    confirm: 'This replaces the existing time ranges. Your subtitle selections will stay intact.', replace: 'Replace time ranges', cancel: 'Cancel',
    format: 'Paste the full JSON object with only id and ranges.', mismatch: 'This reply belongs to a different prompt. Ask again with the current one.',
    range: 'Choose only the provided cues within each section. Keep up to 12 non-overlapping clips in source order.',
    duration: 'The clips exceed the time limit. Ask for a shorter cut or change the limit and build a new prompt.',
    empty: 'No clips in this reply. Try a more specific brief or include more subtitles.', tooLarge: 'Reply exceeds 4 KiB. Paste only the compact JSON.',
    busy: 'Finish the current operation before applying or undoing an edit.',
  },
}
const t = computed(() => copy[props.locale])
const isCourse = props.sample === 'course'
// Sample queries are editable inputs, never recorded intervals. They run on
// the same verified captions and use the same matcher as a custom brief.
const trial = isCourse && props.startWithTopics === true
const openingRanges = props.ranges
const presets = [
  { id: 'lists', 'zh-CN': '嵌套列表与 Sass 继承', en: 'Nested lists & Sass', topics: 'nested lists\nSass inheritance', limit: 120 },
  { id: 'selectors', 'zh-CN': '选择器与成功提示 · 含排除词', en: 'Selectors & success · with exclusions',
    topics: 'ul li descendant selector\ngeneric message extends success green',
    exclusions: 'Bootstrap\norange\nred instead', limit: 120 },
  { id: 'accessibility', 'zh-CN': '图片的替代文字', en: 'Image alt text', topics: 'alternative text', limit: 60 },
  { id: 'layout', 'zh-CN': 'Flex 换行与网格列宽', en: 'Flex & grid', topics: 'flex wrap\ngrid template columns', limit: 90 },
  { id: 'markup', 'zh-CN': '标题、列表与链接', en: 'HTML basics', topics: 'largest heading\nunordered list\nanchor tag', limit: 120 },
]
const preset = ref('custom')
const settings = ref(false)
const sampleBrief = (locale: 'zh-CN' | 'en') => isCourse ? copy[locale].course : copy[locale].sample
const sampleSeconds = isCourse ? 60 : 20
const sampleKeywords = isCourse ? 'ID is Foo\nflip these around' : ''
const expanded = ref(!!props.sample || !!props.practiceTopic)
const chatMode = ref(false)
const canChat = computed(() => (!props.sample || !!props.startWithOutline || (trial && !!props.initialBrief)) && !props.practiceTopic)
const longRecording = computed(() => canChat.value && props.cues.length >= 120)
const outline = shallowRef<ChatOutline | null>(null)
const initial = trial || props.startWithOutline ? props.initialBrief?.trim() : ''
const brief = ref(initial || props.practiceTopic || (props.sample ? sampleBrief(props.locale) : ''))
const seconds = ref<number | string>(initial ? readBriefDuration(initial).seconds ?? 120
  : props.practiceTopic ? 12 : props.sample ? sampleSeconds : 120)
const explicitLimit = ref(false)
const keywords = ref(initial ? '' : sampleKeywords)
const focusPrompt = ref(isCourse)
const focused = ref(false)
const automaticKeywords = ref(isCourse)
const exclusions = ref('')
const request = shallowRef<ChatCutRequest | null>(null)
const issue = ref<'noText' | 'tooMany' | 'invalid' | 'invalidFilter' | 'emptyFilter' | null>(null)
const quick = shallowRef<QuickCut | null>(null)
const retryTerms = computed(() => !props.sample && quick.value ? captionHints(quick.value) : [])
const skipped = computed(() => {
  const cut = quick.value
  return cut?.boundaries.filter(b => b.blocked).map(b => ({
    start: b.start, end: b.end, text: cut.cues.slice(b.first, b.last + 1).map(c => c.text).join(' '),
  })) ?? []
})
const choices = ref<number[]>([])
const trims = shallowRef<QuickRange[] | null>(null)
const suggested = computed(() => quick.value ? trims.value ?? selectQuickRanges(quick.value, choices.value) : [])
const duration = computed(() => suggested.value.reduce((total, r) => total + (r.end_ms - r.start_ms), 0))
const defaultBrief = computed(() => props.sample && brief.value === sampleBrief(props.locale))
const durationHint = computed(() => defaultBrief.value
  ? { text: sampleBrief('en'), seconds: null, invalid: false } : readBriefDuration(brief.value))
const effectiveSeconds = computed(() => Math.min(Number(seconds.value), durationHint.value.seconds ?? 180))
const parsed = computed(() => {
  if (isCourse && preset.value === 'custom' && !defaultBrief.value) return parseCourseBrief(durationHint.value.text, exclusions.value)
  const raw = parseCutBrief(durationHint.value.text, exclusions.value)
  return raw && { ...raw, unresolved: [] as string[] }
})
const keepLines = ref(false)
const listed = computed(() => props.sample || !parsed.value ? [] : localTopics(parsed.value.topics))
const canSplit = computed(() => !props.sample && !!parsed.value && listed.value.length > parsed.value.topics.length)
const searchTopics = computed(() => canSplit.value && !keepLines.value ? listed.value : parsed.value?.topics ?? [])
const retried = computed(() => !props.sample && quick.value?.topics.some((topic, i) => topic.text !== searchTopics.value[i]))
const unresolved = computed(() => parsed.value?.unresolved ?? [])
const missing = computed(() => !!unresolved.value.length || quick.value?.topics.some(topic => !topic.choices.length))
const compact = computed(() => trial && !!quick.value && !settings.value && (!missing.value || preset.value !== 'custom'))
const firstPreset = computed(() => trial && !!quick.value && !missing.value && props.freshCourse === true
  && !props.canUndo && props.ranges === openingRanges && presets.some(item => item.id === preset.value))
const reply = ref('')
const result = shallowRef<ChatCutResult | null>(null)
const confirming = shallowRef<readonly SequencePreviewPart[] | null>(null)
const feedback = ref<'copied' | 'manual' | 'fileError' | null>(null)
const promptBox = ref<HTMLTextAreaElement | null>(null)
const briefBox = ref<HTMLTextAreaElement | null>(null)
const openButton = ref<HTMLButtonElement | null>(null)
const sampleReady = computed(() => !props.startWithOutline && defaultBrief.value
  && seconds.value === sampleSeconds && keywords.value.trim() === sampleKeywords && !exclusions.value.trim())
const canFocus = computed(() => !!suggested.value.length && !missing.value
  && !keywords.value.trim() && !sampleReady.value && !reply.value)
const valid = computed(() => !!brief.value.trim() && typeof seconds.value === 'number' && Number.isInteger(seconds.value)
  && seconds.value >= 1 && seconds.value <= 180)
let attempt = 0
const changed = ref(false)
const sounds = shallowRef<{ word: string; count: number }[][]>([])
const englishWord = (text: string) => /^[a-z]{5,32}$/i.test(text)
const checking = ref(false)
watch(quick, async (cut, _, onCleanup) => {
  sounds.value = []
  checking.value = false
  if (!props.canCorrect || !cut) return
  const spellings = cut.topics.map(topic => !topic.choices.length && englishWord(topic.text)
    ? spellingHints(cut.cues, topic.text) : [])
  sounds.value = spellings
  // Some occurrences may already be correct. Still surface other spellings
  // without changing the proposed ranges or treating sound as evidence.
  const terms = cut.topics.map(topic => /^\p{Script=Han}{2,12}$/u.test(topic.text) ? topic.text : '')
  if (!terms.some(Boolean)) return
  let active = true
  onCleanup(() => { active = false })
  checking.value = true
  try {
    const { soundAlikeTopicsAsync } = await import('./soundAlikes')
    if (!active) return
    const hints = await soundAlikeTopicsAsync(cut.cues, terms, () => active)
    if (active && cut === quick.value) sounds.value = hints.map((items, i) => items.length ? items : spellings[i]!)
  } catch { /* Optional spelling hints. Literal search and manual edits still work. */ }
  finally { if (active) checking.value = false }
}, { flush: 'sync' })

watch(() => props.locale, (locale, previous) => {
  if (props.sample && brief.value === sampleBrief(previous)) brief.value = sampleBrief(locale)
})
// The CSS exercise has an exact prompt. Never reuse its source filter for a new task.
watch(brief, text => {
  if ((isCourse || canChat.value) && !explicitLimit.value && !defaultBrief.value) {
    seconds.value = readBriefDuration(text).seconds ?? 120
  }
  if (!automaticKeywords.value || text === sampleBrief('en') || text === sampleBrief('zh-CN')) return
  keywords.value = ''
  automaticKeywords.value = false
}, { flush: 'sync' })
watch([brief, seconds, exclusions, () => trial ? undefined : props.locale], () => {
  quick.value = null
}, { flush: 'sync' })
watch(brief, () => { keepLines.value = false }, { flush: 'sync' })
watch([brief, seconds, keywords, exclusions], () => { preset.value = 'custom' }, { flush: 'sync' })
// A different file remounts this panel. An in-place text correction keeps
// the brief and budget but invalidates all replies, trims and confirmations.
watch(() => props.source, () => {
  changed.value = !!(request.value || outline.value) && !quick.value
  const refresh = !!quick.value
  quick.value = null
  clearReply()
  if (refresh) suggest()
})
watch(quick, () => { trims.value = null }, { flush: 'sync' })
watch([suggested, result], () => {
  confirming.value = null
  emit('dismissPreview')
}, { flush: 'sync' })
if (isCourse) {
  watch(() => {
    const ranges = quick.value ? suggested.value : result.value?.ok ? result.value.ranges : []
    return expanded.value && !!ranges.length && (ranges.length !== props.ranges.length || ranges.some((range, index) =>
      range.start_ms !== props.ranges[index]!.start_ms || range.end_ms !== props.ranges[index]!.end_ms))
  }, pending => emit('pendingSelection', pending))
}
function clearReply() {
  attempt++
  focused.value = false
  outline.value = null
  request.value = result.value = issue.value = feedback.value = confirming.value = null
  reply.value = ''
}
watch([brief, seconds, keywords, exclusions, () => props.locale], clearReply, { flush: 'sync' })
watch(reply, () => { result.value = confirming.value = null }, { flush: 'sync' })
watch([() => props.ranges, () => props.busy, expanded], () => { confirming.value = null }, { flush: 'sync' })
onBeforeUnmount(() => { attempt++ })
if (initial && props.startWithOutline && longRecording.value) openOutline()
else if (initial && !props.startWithOutline) suggest()
else if (trial) tryTopics()
else if (props.practiceTopic) suggest()

function toggle() {
  expanded.value = !expanded.value
  if (expanded.value && !compact.value) void nextTick(() => briefBox.value?.focus())
}
function useChatMode(chat: boolean) {
  if (props.busy || !canChat.value || outline.value) return
  chatMode.value = chat
  expanded.value = true
  if (chat) quick.value = null
  void nextTick(() => briefBox.value?.focus())
}
function openOutline() {
  if (props.busy || !longRecording.value || !valid.value || durationHint.value.invalid || keywords.value.trim() || reply.value) return
  const plan = parsed.value
  if (!plan) { issue.value = 'invalidFilter'; return }
  const next = makeChatOutline(props.cues, props.durationMs, plan.brief, props.locale, effectiveSeconds.value, plan.exclusions)
  if (!next) { issue.value = plan.exclusions.length ? 'emptyFilter' : 'noText'; return }
  clearReply()
  quick.value = null
  changed.value = false
  chatMode.value = true
  outline.value = next
}
function inspectPassages(previous: ChatOutline, selection: ChatCutRequest) {
  if (props.busy || previous !== outline.value || request.value || reply.value) return
  request.value = selection
  focusPromptBox()
}
function backToOutline() {
  if (props.busy || !outline.value || !request.value) return
  attempt++
  reply.value = ''
  request.value = result.value = confirming.value = issue.value = feedback.value = null
}
function suggest(replacement?: { index: number; text: string }) {
  if (props.busy || !valid.value || outline.value) return
  changed.value = false
  confirming.value = null
  choices.value = []
  const plan = parsed.value
  if (durationHint.value.invalid || !plan || !plan.topics.length) {
    quick.value = null
    issue.value = durationHint.value.invalid || unresolved.value.length ? null : 'invalidFilter'
    return
  }
  const topics = replacement && quick.value
    ? quick.value.topics.map((item, i) => i === replacement.index ? replacement.text : item.text)
    : searchTopics.value
  quick.value = topics.length + plan.unresolved.length > 5 ? null
    : matchCutTopics(props.cues, props.durationMs, { ...plan, topics }, effectiveSeconds.value)
  issue.value = quick.value ? null : 'invalid'
}
function toggleGrouping() {
  if (props.busy || reply.value || trims.value || !canSplit.value) return
  keepLines.value = !keepLines.value
  clearReply()
  suggest()
}
function rephrase(index: number, word: string) {
  if (props.busy || trims.value || reply.value || !quick.value) return
  if (!props.sample) {
    if (retryTerms.value[index]?.includes(word) || quick.value.topics[index]?.related.includes(word)) {
      clearReply()
      suggest({ index, text: word })
    }
    return
  }
  if (!quick.value.topics[index]?.related.includes(word)) return
  const cut = quick.value
  const limit = effectiveSeconds.value
  const topics = cut.topics.map((topic, i) => i === index ? word : topic.text)
  brief.value = [...topics, ...unresolved.value].join('\n')
  seconds.value = limit
  exclusions.value = cut.exclusions.map(rule => rule.text).join('\n')
  suggest()
}
function alternate(index: number) {
  const topic = quick.value?.topics[index]
  if (props.busy || trims.value || !topic?.choices.length) return
  choices.value[index] = ((choices.value[index] ?? 0) + 1) % topic.choices.length
}
function adjustedRange(index: number, action: EdgeAction) {
  return quick.value && !props.busy && adjustQuickRange(quick.value, suggested.value, index, action)
}
function trim(index: number, action: EdgeAction) {
  const next = adjustedRange(index, action)
  if (next) trims.value = next
}
function tryTopics(id = 'lists') {
  const item = presets.find(option => option.id === id)
  if (!isCourse || !item || props.busy || reply.value) return
  brief.value = item.topics
  explicitLimit.value = false
  seconds.value = item.limit
  keywords.value = ''
  automaticKeywords.value = false
  focusPrompt.value = true
  exclusions.value = item.exclusions ?? ''
  preset.value = item.id
  settings.value = false
  suggest()
}
function editTopics() {
  settings.value = !settings.value
  if (settings.value) void nextTick(() => briefBox.value?.focus())
}
function selectPreset(event: Event) {
  if (!trial || props.busy || reply.value) return
  const id = (event.target as HTMLSelectElement).value
  if (id === 'custom') {
    if (defaultBrief.value) brief.value = ''
    quick.value = null
    keywords.value = ''
    preset.value = id
    settings.value = true
    void nextTick(() => { briefBox.value?.focus(); briefBox.value?.select?.() })
  } else if (id === 'css') {
    brief.value = sampleBrief(props.locale)
    explicitLimit.value = false
    seconds.value = sampleSeconds
    keywords.value = sampleKeywords
    automaticKeywords.value = true
    exclusions.value = ''
    settings.value = true
    quick.value = null
  } else tryTopics(id)
}
function prepare() {
  if (props.busy || !valid.value || durationHint.value.invalid || outline.value) return
  changed.value = false
  const focus = canFocus.value && focusPrompt.value ? suggested.value : undefined
  // A fresh suggestion can have different choices or trims. Keep an existing
  // pasted answer intact until the user changes its inputs.
  if (quick.value && !reply.value && (focused.value || focus)) clearReply()
  quick.value = confirming.value = issue.value = null
  const phrases = keywords.value.split('\n').map(s => s.trim()).filter(Boolean)
  if (phrases.length > 5 || phrases.some(s => s.length > 100)) { issue.value = 'tooMany'; return }
  if (request.value) { void nextTick(() => promptBox.value?.focus()); return }
  // Keep the exact reference prompt when the original CSS exercise is open.
  const plan = parsed.value
  if (!plan) { issue.value = 'invalidFilter'; return }
  const task = defaultBrief.value ? brief.value : plan.brief
  request.value = makeChatCut(props.cues, props.durationMs, task, props.locale, effectiveSeconds.value, keywords.value, plan.exclusions, focus)
  focused.value = !!focus && !!request.value
  issue.value = request.value ? null : plan.exclusions.length ? 'emptyFilter' : 'noText'
  if (request.value) focusPromptBox()
}
function focusPromptBox() {
  void nextTick(() => {
    promptBox.value?.focus()
    promptBox.value?.setSelectionRange?.(0, 0)
    if (promptBox.value) promptBox.value.scrollTop = 0
  })
}
async function copyPrompt() {
  const current = request.value
  if (!current || props.busy) return
  const token = ++attempt
  const focus = document.activeElement
  feedback.value = null
  try {
    await navigator.clipboard.writeText(current.prompt)
    if (token === attempt) feedback.value = 'copied'
  } catch {
    if (token !== attempt) return
    feedback.value = 'manual'
    if (focus === document.activeElement && expanded.value) {
      promptBox.value?.focus()
      promptBox.value?.select()
    }
  }
}
function download() {
  if (!request.value || props.busy) return
  attempt++
  feedback.value = null
  try { downloadBlob(new Blob([request.value.prompt], { type: 'text/plain;charset=utf-8' }), 'livecut-prompt.txt') }
  catch { feedback.value = 'fileError' }
}
function example() {
  if (sampleReady.value && request.value && !reply.value.trim()) {
    const ranges = isCourse ? [[1441, 1443], [1447, 1450], [1453, 1454], [1458, 1465]] : [[4, 5]]
    reply.value = JSON.stringify({ id: request.value.id, ranges })
  }
}
function review() {
  confirming.value = null
  result.value = request.value ? readChatCut(request.value, reply.value) : null
}
function apply(replace: boolean, local = false) {
  if (local !== !!quick.value) return
  const ranges = local ? suggested.value : request.value && result.value?.ok ? result.value.ranges : []
  if (props.busy || !expanded.value || !ranges.length) return
  if (replace && confirming.value !== props.ranges) return
  if (!replace && props.ranges.length && !(local && firstPreset.value)) { confirming.value = props.ranges; return }
  emit('apply', props.source, props.ranges, ranges, effectiveSeconds.value)
  expanded.value = false
  void nextTick(() => openButton.value?.focus())
}
function undo() {
  if (props.busy || !props.canUndo) return
  emit('undo')
  expanded.value = true
}
</script>

<template>
  <section class="preview-panel chat-cut" :class="{ 'course-trial': trial, 'course-compact': compact && expanded }" aria-labelledby="chat-cut-title">
    <header class="chat-cut-row">
      <div>
        <h2 id="chat-cut-title">{{ chatMode && expanded ? t.withChat : compact && expanded ? t.localMatch : t.title }}</h2>
        <p v-if="!compact || !expanded" role="status">{{ canUndo && !expanded ? t.applied : chatMode ? t.guide : trial ? t.courseHint : t.intro }}</p>
      </div>
      <div class="chat-cut-actions">
        <button v-if="canUndo" id="chat-cut-undo" type="button" class="preview-button" :disabled="busy" @click="undo">{{ t.undo }}</button>
        <button v-if="canChat && !outline" id="chat-mode" type="button" class="preview-button" :disabled="busy"
          aria-controls="chat-cut-body" @click="useChatMode(!chatMode)">{{ chatMode ? t.withWords : t.withChat }}</button>
        <button id="chat-cut-open" ref="openButton" type="button" class="preview-button" :class="{ 'preview-primary': !expanded && !canUndo }"
          :aria-expanded="expanded" aria-controls="chat-cut-body" @click="toggle">{{ expanded ? t.close : chatMode ? t.withChat : t.open }}</button>
      </div>
    </header>
    <div v-show="expanded" id="chat-cut-body">
      <div v-if="trial && !chatMode" class="course-presets">
        <select id="course-topic-preset" :value="sampleReady ? 'css' : preset" :aria-label="t.preset"
          :disabled="busy || !!reply" @change="selectPreset">
          <option v-for="item in presets" :key="item.id" :value="item.id">{{ item[locale] }}</option>
          <option value="css">{{ t.css }}</option>
          <option value="custom">{{ t.custom }}</option>
        </select>
        <button v-if="quick" id="course-topic-edit" type="button" class="preview-button" :aria-expanded="!compact"
          aria-controls="course-topic-options" @click="editTopics">{{ compact ? t.editTopics : t.collapseTopics }}</button>
      </div>
      <div v-show="!compact" :id="trial ? 'course-topic-options' : undefined" class="chat-cut-row chat-cut-brief">
        <label for="chat-cut-brief">{{ t.brief }}
          <textarea id="chat-cut-brief" ref="briefBox" v-model="brief" :rows="isCourse ? 3 : 2" maxlength="2000" autocomplete="off" spellcheck="false" :placeholder="isCourse ? presets[0]!.topics : chatMode ? t.taskExample : t.placeholder"></textarea>
        </label>
        <label for="chat-cut-exclude">{{ t.exclude }} <span>{{ t.optional }}</span>
          <textarea id="chat-cut-exclude" v-model="exclusions" :rows="isCourse ? 3 : 2" maxlength="600" autocomplete="off" spellcheck="false"
            :placeholder="isCourse ? 'Bootstrap' : t.examples" aria-describedby="chat-cut-filter-help"></textarea>
        </label>
        <label for="chat-cut-seconds">{{ t.limit }}
          <input id="chat-cut-seconds" v-model.number="seconds" type="number" min="1" max="180" step="1" placeholder="1–180"
            required @input="explicitLimit = true">
        </label>
        <div class="chat-cut-actions">
          <button v-if="!chatMode" id="quick-cut-suggest" type="button" class="preview-button preview-primary" :disabled="busy || !valid || durationHint.invalid" @click="suggest()">{{ t.suggest }}</button>
          <button v-if="isCourse && defaultBrief && !reply" id="quick-cut-try" type="button" class="preview-button" :disabled="busy" @click="tryTopics()">{{ t.try }}</button>
        </div>
        <p id="chat-cut-filter-help">{{ t.excludeHint }}</p>
        <p v-if="valid && durationHint.seconds" id="chat-cut-time-limit">{{ t.fromBrief(durationHint.seconds, effectiveSeconds) }}</p>
        <div v-if="canSplit && !chatMode && (quick || issue === 'invalid')" id="quick-cut-groups" class="chat-cut-actions">
          <p>{{ keepLines ? t.grouping : t.separate }} · {{ searchTopics.join(' / ') }}</p>
          <button id="quick-cut-grouping" type="button" class="preview-button" :disabled="busy || !!reply || !!trims"
            @click="toggleGrouping">{{ keepLines ? t.split : t.together }}</button>
        </div>
      </div>
      <p v-if="durationHint.invalid" class="local-error" role="alert">{{ t.limitError }}</p>
      <p v-if="unresolved.length && !chatMode" id="course-unresolved" class="chat-cut-notice" role="status">{{ t.unknown }} · {{ unresolved.join(' / ') }}</p>
      <p v-if="sample && locale === 'zh-CN' && defaultBrief">{{ t.english }}</p>
      <p v-if="issue" class="local-error" role="alert">{{ t[issue] }}</p>
      <p v-if="changed" class="chat-cut-notice" role="status">{{ t.changed }}</p>
      <section v-if="quick" class="chat-cut-review quick-cut-review" aria-labelledby="quick-cut-heading">
        <div class="chat-cut-row course-match-heading">
          <h3 id="quick-cut-heading">{{ compact ? t.captionCount(quick.cues.length, effectiveSeconds) : t.quick }}</h3>
          <strong role="status">{{ t.summary(suggested.length, transcriptTime(duration, true)) }}</strong>
        </div>
        <p v-if="compact && preset === 'custom'" id="course-brief-summary"><strong>{{ t.briefLabel }}</strong> · {{ brief }}</p>
        <p v-if="!compact && suggested.length">{{ t.method }}</p>
        <p v-if="isCourse && preset === 'custom' && !defaultBrief" id="course-search-terms">{{ t.searchTerms }} · {{ quick.topics.map(topic => topic.text).join(' / ') }}</p>
        <div v-if="retried" id="local-search-terms" class="chat-cut-actions">
          <p>{{ t.localTerms }} · {{ quick.topics.map(topic => topic.text).join(' / ') }}</p>
          <button id="quick-cut-restore-terms" type="button" class="preview-button" :disabled="busy || !!reply || !!trims" @click="suggest()">{{ t.restoreTerms }}</button>
        </div>
        <div v-if="quick.exclusions.length" id="quick-cut-exclusions">
          <div class="chat-cut-actions">
            <strong>{{ t.excluded(quick.excludedCount) }}</strong>
            <span v-for="rule in quick.exclusions" :key="rule.text" :class="{ 'chat-cut-notice': !rule.count }">
              {{ rule.text }} · {{ rule.count ? t.count(rule.count) : t.noMatch }}
            </span>
          </div>
          <p v-if="quick.exclusions.some(rule => !rule.count)" class="chat-cut-notice">{{ t.hint }}</p>
          <details v-if="skipped.length" class="quick-cut-context">
            <summary>{{ t.reviewSkipped }}</summary>
            <div class="quick-cut-lines">
              <p v-for="line in skipped" :key="line.start">
                <button type="button" :data-skipped-start="line.start" :disabled="busy"
                  :aria-label="t.play + ' ' + transcriptTime(line.start, true)" @click="emit('seek', line.start, line.end, true)">
                  <small>{{ transcriptTime(line.start, true) }}</small>
                </button>
                {{ line.text }}
              </p>
            </div>
          </details>
        </div>
        <p v-if="checking" role="status">{{ t.checking }}</p>
        <template v-for="(topic, index) in quick.topics" :key="index">
          <div v-if="!topic.choices.length || sounds[index]?.length"
            :class="topic.choices.length ? 'quick-cut-spelling' : 'quick-cut-missing'">
            <p v-if="!topic.choices.length" role="alert" class="chat-cut-notice">{{ topic.text }} · {{ topic.tooShort ? t.short : t.missed }}</p>
            <strong v-else>{{ topic.text }}</strong>
            <div v-if="sounds[index]?.length" class="chat-cut-actions">
              <p>{{ practiceTopic ? t.practice : englishWord(topic.text) ? t.spelling : t.sound }}</p>
              <button v-for="item in sounds[index]" :key="item.word" type="button" class="preview-button"
                :data-proof-sound="item.word" :disabled="busy"
                @click="emit('proof', source, { from: item.word, to: topic.text, wholeWord: englishWord(topic.text) })">{{ item.word }} · {{ t.occurrences(item.count) }}</button>
            </div>
            <div v-if="canCorrect && /[0-9０-９]/.test(topic.text)" class="chat-cut-actions">
              <p>{{ t.numberHint }}</p>
              <button type="button" class="preview-button" :data-proof-numbers="topic.text" :disabled="busy"
                @click="emit('proof', source, { numbers: topic.text })">{{ t.numbers }}</button>
            </div>
            <div v-if="retryTerms[index]?.length" class="chat-cut-actions quick-cut-retry">
              <p>{{ t.retryTerms }}</p>
              <button v-for="word in retryTerms[index]" :key="word" type="button" class="preview-button"
                :data-quick-cut-rephrase="word" :disabled="busy || !!reply || !!trims" @click="rephrase(index, word)">{{ word }}</button>
            </div>
            <div v-else-if="topic.related.length && !checking && !sounds[index]?.length" class="chat-cut-actions">
              <p>{{ t.related }}</p>
              <button v-for="word in topic.related" :key="word" type="button" class="preview-button"
                :data-quick-cut-rephrase="word" :disabled="busy || !!reply || !!trims" @click="rephrase(index, word)">{{ word }}</button>
            </div>
            <p v-else-if="!sample && !checking && !sounds[index]?.length && !topic.tooShort && !topic.choices.length && !/[0-9０-９]/.test(topic.text)">{{ t.tryChat }}</p>
          </div>
        </template>
        <ol v-if="suggested.length" class="chat-cut-short">
          <li v-for="(range, i) in suggested" :key="range.topics[0]!.clip.evidence.id" :data-start-ms="range.start_ms" :data-end-ms="range.end_ms">
            <button type="button" class="preview-button" :data-quick-cut-seek="i" :aria-label="t.jump(i + 1)" :disabled="busy"
              @click="emit('seek', range.start_ms, range.end_ms)">{{ compact ? '▶ ' + t.play : t.jump(i + 1) }}</button>
            <div class="quick-cut-excerpt">
              <strong>{{ transcriptTime(range.start_ms, true) }} – {{ transcriptTime(range.end_ms, true) }}</strong>
              <span v-if="!compact">{{ t.lines(range.first, range.last) }}</span>
              <div v-for="{ index, clip } in range.topics" :key="index" class="quick-cut-hit">
                <div class="chat-cut-row">
                  <b v-if="quick.topics.length > 1 || quick.topics[index]!.text.length <= 60">{{ quick.topics[index]!.text }}</b>
                  <button v-if="quick.topics[index]!.choices.length > 1" type="button" class="preview-button"
                    :data-quick-cut-next="index" :disabled="busy || !!trims" @click="alternate(index)">
                    {{ t.next }} · {{ (choices[index] ?? 0) + 1 }}/{{ quick.topics[index]!.choices.length }}
                  </button>
                </div>
                <p><small v-if="!compact">{{ t.match }} · {{ transcriptTime(clip.evidence.start_ms, true) }}</small> {{ clip.evidence.text }}</p>
              </div>
              <details class="quick-cut-context">
                <summary>{{ t.context }}</summary>
                <div class="chat-cut-actions">
                  <button v-for="action in edgeActions" :key="action" type="button" class="preview-button"
                    :data-quick-cut-edge="action" :disabled="!adjustedRange(i, action)" @click="trim(i, action)">{{ t[action] }}</button>
                  <small>{{ t.edgeHint }}</small>
                </div>
                <div class="quick-cut-lines">
                  <p v-for="cue in quick.cues.slice(range.first - 1, range.last)" :key="cue.id">
                    <small>{{ transcriptTime(cue.start_ms, true) }}</small> {{ cue.text }}
                  </p>
                </div>
              </details>
            </div>
          </li>
        </ol>
        <div v-if="trims" class="chat-cut-actions">
          <p>{{ t.adjusted }}</p>
          <button id="quick-cut-reset" class="preview-button" type="button" :disabled="busy" @click="trims = null">{{ t.resetEdges }}</button>
        </div>
        <div v-if="confirming" class="chat-cut-row chat-cut-notice" @keydown.esc="confirming = null">
          <strong role="alert">{{ isCourse ? t.courseConfirm : t.confirm }}</strong>
          <div class="chat-cut-actions">
            <button type="button" class="preview-button" @click="confirming = null">{{ t.cancel }}</button>
            <button id="quick-cut-replace" class="preview-button preview-primary" type="button" :disabled="busy" @click="apply(true, true)">{{ t.replace }}</button>
          </div>
        </div>
        <div v-else-if="suggested.length" class="chat-cut-row">
          <p>{{ compact && firstPreset ? t.reversible : t.verify }}</p>
          <button id="quick-cut-apply" type="button" class="preview-button preview-primary" :disabled="busy" @click="apply(false, true)">{{ missing ? t.partial : t.apply }}</button>
        </div>
      </section>
      <ChatOutlinePicker v-if="outline" v-show="!request" :outline="outline" :locale="locale" :busy="busy"
        @inspect="inspectPassages" @cancel="clearReply" />
      <div v-if="outline && request" class="chat-cut-row chat-cut-ai">
        <p role="status">{{ t.inspect }}</p>
        <button id="chat-outline-back" type="button" class="preview-button" :disabled="busy" @click="backToOutline">{{ reply ? t.discard : t.more }}</button>
      </div>
      <div v-if="!outline" class="chat-cut-row chat-cut-ai">
        <label v-if="canFocus" class="chat-cut-focus">
          <input id="chat-cut-focus" v-model="focusPrompt" type="checkbox"> {{ t.focus }}
        </label>
        <p v-else-if="longRecording && !keywords.trim()">{{ t.longGuide }}</p>
        <p v-else-if="!chatMode">{{ t.ai }}</p>
        <div class="chat-cut-actions">
          <button v-if="longRecording && !keywords.trim() && !reply" id="chat-outline" type="button"
            class="preview-button" :class="{ 'preview-primary': chatMode }"
            :disabled="busy || !valid || durationHint.invalid" @click="openOutline">{{ t.longPrompt }}</button>
          <button id="chat-cut-prepare" type="button" class="preview-button" :class="{ 'preview-primary': chatMode && (!longRecording || !!keywords.trim()) }" :disabled="busy || !valid || durationHint.invalid" @click="prepare">{{ reply ? t.reopen : t.prepare }}</button>
        </div>
      </div>
      <details v-if="!outline" class="chat-cut-scope" :open="isCourse && !!request && !quick">
        <summary>{{ t.scope }}<span v-if="keywords.trim()"> · {{ keywords.trim().split('\n').filter(s => s.trim()).length }}</span></summary>
        <p id="chat-cut-scope-help">{{ focused && !quick ? t.focused : canFocus && focusPrompt ? t.focus : t.scopeHint }}</p>
        <textarea id="chat-cut-keywords" v-model="keywords" :aria-label="t.keywords" aria-describedby="chat-cut-scope-help"
          rows="2" maxlength="600" autocomplete="off" spellcheck="false" @input="automaticKeywords = false"></textarea>
      </details>
      <template v-if="request && !quick">
        <div class="chat-cut-transfer">
          <div>
            <label for="chat-cut-prompt">{{ t.prompt }}</label>
            <p>{{ t.size(request.includedCount, request.count, request.prompt.length.toLocaleString(locale)) }}</p>
            <p v-if="request.excludedCount" id="chat-cut-filtered">{{ t.excluded(request.excludedCount) }}</p>
            <p v-if="request.missedExclusions.length" class="chat-cut-notice">{{ t.missedExclusions }} · {{ request.missedExclusions.join(' / ') }}. {{ t.hint }}</p>
            <p v-if="request.missingKeywords.length" class="chat-cut-notice">{{ t.absent }} · {{ request.missingKeywords.join(' / ') }}</p>
            <textarea id="chat-cut-prompt" ref="promptBox" rows="4" readonly :value="request.prompt"
              spellcheck="false" aria-describedby="chat-cut-privacy"></textarea>
            <p id="chat-cut-privacy">{{ t.privacy }}</p>
            <p v-if="request.prompt.length > 16000">{{ t.large }}</p>
            <div class="chat-cut-actions">
              <button id="chat-cut-copy" class="preview-button" type="button" :disabled="busy" @click="copyPrompt">{{ t.copy }}</button>
              <button id="chat-cut-download" class="preview-button" type="button" :disabled="busy" @click="download">{{ t.download }}</button>
            </div>
            <p v-if="feedback" role="status">{{ t[feedback] }}</p>
          </div>
          <div>
            <label for="chat-cut-answer">{{ t.answer }}</label>
            <p>{{ t.answerHint }}</p>
            <textarea id="chat-cut-answer" v-model="reply" rows="4" spellcheck="false" autocomplete="off"
              :aria-invalid="result && !result.ok || undefined" :aria-describedby="result && !result.ok ? 'chat-cut-error' : undefined"></textarea>
            <p v-if="sampleReady">{{ isCourse ? t.courseNote : t.exampleNote }}</p>
            <div class="chat-cut-actions">
              <button v-if="sampleReady && !reply.trim()" id="chat-cut-example" class="preview-button" type="button" @click="example">{{ t.example }}</button>
              <button id="chat-cut-review" class="preview-button preview-primary" type="button" :disabled="busy || !reply.trim()" @click="review">{{ t.review }}</button>
            </div>
            <p v-if="result && !result.ok" id="chat-cut-error" role="alert" class="local-error">{{ t[result.error] }}</p>
          </div>
        </div>
        <section v-if="result?.ok" class="chat-cut-review" aria-labelledby="chat-cut-heading">
          <div class="chat-cut-row">
            <h3 id="chat-cut-heading">{{ t.reviewed }}</h3>
            <strong role="status">{{ t.summary(result.ranges.length, transcriptTime(result.durationMs, true)) }}</strong>
          </div>
          <ol :class="{ 'chat-cut-short': result.ranges.length <= 4 }">
            <li v-for="(range, i) in result.ranges" :key="range.first">
              <button type="button" class="preview-button" :data-chat-cut-seek="i" :disabled="busy" @click="emit('seek', range.start_ms, range.end_ms)">{{ t.jump(i + 1) }}</button>
              <div>
                <strong>{{ transcriptTime(range.start_ms, true) }} – {{ transcriptTime(range.end_ms, true) }}</strong>
                <span>{{ t.lines(range.first, range.last) }}</span>
                <p>{{ request.cues[range.first - 1]!.text }}<template v-if="range.first !== range.last"> … {{ request.cues[range.last - 1]!.text }}</template></p>
              </div>
            </li>
          </ol>
          <div v-if="confirming" class="chat-cut-row chat-cut-notice" @keydown.esc="confirming = null">
            <strong role="alert">{{ isCourse ? t.courseConfirm : t.confirm }}</strong>
            <div class="chat-cut-actions">
              <button type="button" class="preview-button" @click="confirming = null">{{ t.cancel }}</button>
              <button id="chat-cut-replace" class="preview-button preview-primary" type="button" :disabled="busy" @click="apply(true)">{{ t.replace }}</button>
            </div>
          </div>
          <div v-else class="chat-cut-row">
            <p>{{ t.verify }}</p>
            <button id="chat-cut-apply" type="button" class="preview-button preview-primary" :disabled="busy" @click="apply(false)">{{ t.apply }}</button>
          </div>
        </section>
      </template>
    </div>
    <p v-if="busy && (expanded || canUndo)" role="status">{{ t.busy }}</p>
  </section>
</template>
