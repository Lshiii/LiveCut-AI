<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { transcriptTime } from '../src/transcriptSearch'
import { downloadBlob } from '../src/useMp4Export'
import type { SequencePreviewPart } from '../src/sequencePreview'
import type { LocalCue } from './localCut'
import { makeChatCut, readChatCut, type ChatCutRequest, type ChatCutResult } from './localChatCut'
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
}>()
const emit = defineEmits<{
  seek: [startMs: number, endMs: number]
  apply: [source: number, previous: readonly SequencePreviewPart[], ranges: readonly SequencePreviewPart[]]
  undo: []
}>()
const copy = {
  'zh-CN': {
    title: '用自己的 AI 对话剪辑', intro: '复制要求和字幕，粘贴到你常用的 AI。把回复贴回这里，核对原句再剪。',
    open: '开始对话剪辑', close: '收起', applied: '已应用到时间线。可以预览成片或按时间微调。', undo: '撤销本次应用',
    sample: '说明什么条件下可以复用过期缓存，以及结构版本变化时应该怎么做。保留完整解释。',
    course: '用一分钟解释，为什么蓝色规则写在后面，Hello 仍是红色？保留 div 和 Foo 的设置、最初显示蓝色、红色覆盖蓝色、交换规则顺序及原因。删掉重复讲解。',
    courseNote: '示例复用 Codex 根据英文要求和 57 条字幕选出的 4 段。点击不会调用模型。',
    courseConfirm: '将替换当前回放选段。撤销时也会恢复尚未应用的剪点。',
    brief: '想保留什么？', placeholder: '例如，讲清领券条件和最终到手价，跳过抽奖。',
    limit: '上限（1–180 秒）', prepare: '生成提示词', scope: '只选关键词附近的字幕', scopeHint: '每行一个词，最多 5 个，每个最多 100 字。只带上命中句和前后约 30 秒的字幕。留空使用全部可播放字幕。',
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
    title: 'Edit with your own AI chat', intro: 'Send the brief and subtitles to your preferred AI. Paste its reply here and check the source before cutting.',
    open: 'Start a chat edit', close: 'Collapse', applied: 'Applied to the timeline. Preview the cut or refine it by time.', undo: 'Undo this edit',
    sample: 'Explain when it is safe to reuse a stale cache value and what to do if the schema version changes. Keep the complete explanation.',
    course: 'Make a one-minute answer to "Why is Hello still red when the blue rule comes last?" Keep the div and Foo setup, the original blue result and red override, then the reversed rules and the explanation. Cut repeated narration.',
    courseNote: 'The sample reuses four clips Codex selected from 57 cues for the English brief. No model runs here.',
    courseConfirm: 'Replace the current cut? Undo also restores any unapplied edits.',
    brief: 'What should the cut keep?', placeholder: 'For example, explain how to redeem the coupon and show the final price. Skip the giveaway.',
    limit: 'Limit (1–180 s)', prepare: 'Build prompt', scope: 'Limit subtitles to keyword matches', scopeHint: 'One phrase per line, up to 5 phrases of 100 characters each. Include matches and about 30 seconds on either side. Leave blank for all playable cues.',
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
const sampleBrief = (locale: 'zh-CN' | 'en') => isCourse ? copy[locale].course : copy[locale].sample
const sampleSeconds = isCourse ? 60 : 20
const sampleKeywords = isCourse ? 'ID is Foo\nflip these around' : ''
const expanded = ref(!!props.sample)
const brief = ref(props.sample ? sampleBrief(props.locale) : '')
const seconds = ref<number | string>(props.sample ? sampleSeconds : 120)
const keywords = ref(sampleKeywords)
const request = shallowRef<ChatCutRequest | null>(null)
const issue = ref<'noText' | 'tooMany' | null>(null)
const reply = ref('')
const result = shallowRef<ChatCutResult | null>(null)
const confirming = shallowRef<readonly SequencePreviewPart[] | null>(null)
const feedback = ref<'copied' | 'manual' | 'fileError' | null>(null)
const promptBox = ref<HTMLTextAreaElement | null>(null)
const briefBox = ref<HTMLTextAreaElement | null>(null)
const openButton = ref<HTMLButtonElement | null>(null)
const sampleReady = computed(() => !!props.sample && brief.value === sampleBrief(props.locale)
  && seconds.value === sampleSeconds && keywords.value.trim() === sampleKeywords)
const valid = computed(() => !!brief.value.trim() && typeof seconds.value === 'number' && Number.isInteger(seconds.value)
  && seconds.value >= 1 && seconds.value <= 180)
let attempt = 0

watch(() => props.locale, (locale, previous) => {
  if (props.sample && brief.value === sampleBrief(previous)) brief.value = sampleBrief(locale)
})
watch([brief, seconds, keywords, () => props.locale], () => {
  attempt++
  request.value = result.value = issue.value = feedback.value = confirming.value = null
  reply.value = ''
}, { flush: 'sync' })
watch(reply, () => { result.value = confirming.value = null }, { flush: 'sync' })
watch([() => props.ranges, () => props.busy, expanded], () => { confirming.value = null }, { flush: 'sync' })
onBeforeUnmount(() => { attempt++ })

function toggle() {
  expanded.value = !expanded.value
  if (expanded.value) void nextTick(() => briefBox.value?.focus())
}
function prepare() {
  if (props.busy || !valid.value) return
  const phrases = keywords.value.split('\n').map(s => s.trim()).filter(Boolean)
  if (phrases.length > 5 || phrases.some(s => s.length > 100)) { issue.value = 'tooMany'; return }
  if (request.value) { promptBox.value?.focus(); return }
  request.value = makeChatCut(props.cues, props.durationMs, brief.value, props.locale, Number(seconds.value), keywords.value)
  issue.value = request.value ? null : 'noText'
  if (request.value) void nextTick(() => {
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
function apply(replace: boolean) {
  if (props.busy || !result.value?.ok || !request.value) return
  if (replace && confirming.value !== props.ranges) return
  if (!replace && props.ranges.length) { confirming.value = props.ranges; return }
  emit('apply', props.source, props.ranges, result.value.ranges)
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
  <section class="preview-panel chat-cut" aria-labelledby="chat-cut-title">
    <header class="chat-cut-row">
      <div>
        <h2 id="chat-cut-title">{{ t.title }}</h2>
        <p role="status">{{ canUndo ? t.applied : t.intro }}</p>
      </div>
      <div class="chat-cut-actions">
        <button v-if="canUndo" id="chat-cut-undo" type="button" class="preview-button" :disabled="busy" @click="undo">{{ t.undo }}</button>
        <button id="chat-cut-open" ref="openButton" type="button" class="preview-button" :class="{ 'preview-primary': !expanded && !canUndo }"
          :aria-expanded="expanded" aria-controls="chat-cut-body" @click="toggle">{{ expanded ? t.close : t.open }}</button>
      </div>
    </header>
    <div v-show="expanded" id="chat-cut-body">
      <div class="chat-cut-row chat-cut-brief">
        <label for="chat-cut-brief">{{ t.brief }}
          <textarea id="chat-cut-brief" ref="briefBox" v-model="brief" :rows="isCourse ? 3 : 2" maxlength="2000" autocomplete="off" spellcheck="false" :placeholder="t.placeholder"></textarea>
        </label>
        <label for="chat-cut-seconds">{{ t.limit }}
          <input id="chat-cut-seconds" v-model.number="seconds" type="number" min="1" max="180" step="1" placeholder="1–180" required>
        </label>
        <button id="chat-cut-prepare" type="button" class="preview-button preview-primary" :disabled="busy || !valid" @click="prepare">{{ t.prepare }}</button>
      </div>
      <details class="chat-cut-scope" :open="isCourse">
        <summary>{{ t.scope }}<span v-if="keywords.trim()"> · {{ keywords.trim().split('\n').filter(s => s.trim()).length }}</span></summary>
        <p id="chat-cut-scope-help">{{ t.scopeHint }}</p>
        <textarea id="chat-cut-keywords" v-model="keywords" :aria-label="t.keywords" aria-describedby="chat-cut-scope-help"
          rows="2" maxlength="600" autocomplete="off" spellcheck="false"></textarea>
      </details>
      <p v-if="issue" class="local-error" role="alert">{{ t[issue] }}</p>
      <template v-if="request">
        <div class="chat-cut-transfer">
          <div>
            <label for="chat-cut-prompt">{{ t.prompt }}</label>
            <p>{{ t.size(request.includedCount, request.count, request.prompt.length.toLocaleString(locale)) }}</p>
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
