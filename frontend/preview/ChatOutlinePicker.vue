<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { transcriptTime } from '../src/transcriptSearch'
import { maxPassages, readOutlineChoice, type ChatOutline } from './chatOutline'
import type { ChatCutRequest } from './localChatCut'

const props = defineProps<{ outline: ChatOutline; locale: 'zh-CN' | 'en'; busy: boolean }>()
const emit = defineEmits<{ inspect: [outline: ChatOutline, request: ChatCutRequest]; cancel: [] }>()
const t = computed(() => props.locale === 'zh-CN' ? {
  title: '选到相关章节，再给 AI 看原句', manual: '自己勾选 1–3 节，或复制目录，让常用 AI 先帮你挑。',
  handoff: '让 AI 选章节', prompt: '目录和剪辑要求', copy: '复制目录', answer: '把 AI 的目录回复粘贴到这里',
  privacy: '摘录可能漏掉前提。复制前请检查隐私。网页不会发送字幕。',
  copied: '已复制。粘贴到 AI 对话中，再把回复贴回来。', manualCopy: '请手动复制上方的目录。',
  review: '标出 AI 推荐的章节', open: '准备原句', cancel: '改用完整字幕或关键词',
  invalidSections: '只接受本目录里的 1–3 个不同章节编号。', format: '请粘贴只含 id 和 sections 的完整 JSON。',
  empty: 'AI 没有选到相关章节。可以自己勾选，或换用关键词。', mismatch: '回复与当前目录不匹配，请使用新目录。',
  tooLarge: '当前范围的原句太长，请减少章节或改用关键词。', missed: '未匹配的排除词', excluded: '已跳过',
  subtitle: (n: number) => n + ' 条字幕', summary: (n: number) => n + ' 节', characters: '字符', selected: '已选', context: '会补入前后各 30 秒，下一步可检查原句。',
  filter: '在原句中找章节', filterHint: '在原句中搜索，不改变发给 AI 的目录', noHit: '没找到原词，换个说法或清空搜索。',
  showAll: '全部', see: '查看已选',
} : {
  title: 'Choose sections before sharing full lines', manual: 'Pick 1–3 sections yourself or ask your AI to select them from this outline.',
  handoff: 'Ask AI to pick sections', prompt: 'Outline and brief', copy: 'Copy outline', answer: 'Paste the AI reply to the outline',
  privacy: 'Excerpts can miss context. Check for private text before copying. This page sends no captions.',
  copied: 'Copied. Paste into your chat and bring the reply back here.', manualCopy: 'Copy the outline above manually.',
  review: 'Mark suggested sections', open: 'Prepare lines', cancel: 'Use full transcript or keywords',
  invalidSections: 'Use 1–3 distinct section numbers listed here.', format: 'Paste a complete JSON object with just id and sections.',
  empty: 'No sections selected. Choose them manually or use keywords.', mismatch: 'That reply is for a different outline. Use the current one.',
  tooLarge: 'These lines are too long. Select fewer sections or use keywords.', missed: 'Unmatched exclusions', excluded: 'Skipped',
  subtitle: (n: number) => n === 1 ? '1 cue' : n + ' cues', summary: (n: number) => n === 1 ? '1 section' : n + ' sections', characters: 'characters', selected: 'Selected', context: 'Includes up to 30 seconds on each side. Check the lines next.',
  filter: 'Find sections by caption', filterHint: 'Search lines without changing the AI outline', noHit: 'No literal matches. Try a different phrase or clear the search.',
  showAll: 'All', see: 'Selected',
})
const chosen = ref<number[]>([])
const filter = ref('')
const onlySelected = ref(false)
const visible = computed(() => onlySelected.value
  ? props.outline.passages.filter(p => chosen.value.includes(p.number)) : props.outline.filter(filter.value))
watch(chosen, values => { if (!values.length) onlySelected.value = false })
function show(selected: boolean) {
  onlySelected.value = selected
  filter.value = ''
}
const response = ref('')
const promptBox = ref<HTMLTextAreaElement | null>(null)
const notice = ref<'copied' | 'manualCopy' | null>(null)
const issue = ref<'mismatch' | 'format' | 'invalidSections' | 'empty' | 'tooLarge' | null>(null)
const marked = ref<HTMLElement | null>(null)
let ticket = 0
function reset() {
  ticket++
  show(false)
  response.value = ''
  chosen.value = []
  notice.value = issue.value = null
}
watch(() => props.outline, reset, { flush: 'sync' })
watch(response, () => { issue.value = null })
onBeforeUnmount(() => { ticket++ })
async function copy() {
  if (props.busy) return
  const token = ++ticket, box = promptBox.value, active = document.activeElement
  notice.value = null
  try {
    await navigator.clipboard.writeText(props.outline.prompt)
    if (token === ticket) notice.value = 'copied'
  } catch {
    if (token !== ticket) return
    notice.value = 'manualCopy'
    if (active === document.activeElement && box?.getClientRects().length) { box.focus(); box.select() }
  }
}
function review() {
  if (props.busy) return
  const result = readOutlineChoice(props.outline, response.value)
  if (result.error) { issue.value = result.error; return }
  issue.value = null
  chosen.value = result.selected
  show(true)
  void nextTick(() => {
    const first = marked.value?.querySelector?.<HTMLElement>(':checked')
    first?.scrollIntoView({ block: 'nearest' })
    first?.focus({ preventScroll: true })
  })
}
function inspect() {
  if (props.busy) return
  const request = props.outline.inspect(chosen.value)
  if (!request) { issue.value = 'tooLarge'; return }
  emit('inspect', props.outline, request)
}
</script>

<template>
  <section class="outline" aria-labelledby="outline-heading">
    <div class="chat-cut-row">
      <div>
        <h3 id="outline-heading">{{ t.title }}</h3>
        <p>{{ t.manual }}</p>
      </div>
      <p class="outline-metrics">{{ t.summary(outline.passages.length) }} · {{ outline.prompt.length.toLocaleString(locale) }} {{ t.characters }}</p>
    </div>
    <p v-if="outline.excludedCount">{{ t.excluded }} {{ t.subtitle(outline.excludedCount) }}</p>
    <p v-if="outline.missedExclusions.length" class="chat-cut-notice">{{ t.missed }} · {{ outline.missedExclusions.join(' / ') }}</p>
    <div class="outline-layout">
      <div>
        <div class="outline-search">
          <input id="outline-filter" v-model="filter" type="search" maxlength="100" :aria-label="t.filter" :placeholder="t.filter"
            :title="t.filterHint" @input="onlySelected = false">
          <button id="outline-all" class="preview-button" type="button" @click="show(false)">{{ t.showAll }}</button>
          <button id="outline-only" class="preview-button" type="button" :aria-pressed="onlySelected"
            :disabled="!chosen.length" @click="show(!onlySelected)">{{ t.see }} ({{ chosen.length }})</button>
        </div>
        <p v-if="filter" role="status">{{ t.summary(visible.length) }} · {{ visible.length ? t.filterHint : t.noHit }}</p>
        <div class="outline-grid" ref="marked" :key="filter">
          <label v-for="p in visible" :key="p.number" :class="{ picked: chosen.includes(p.number) }">
            <input v-model="chosen" :value="p.number" type="checkbox" :data-outline-pick="p.number"
              :disabled="busy || (!chosen.includes(p.number) && chosen.length >= maxPassages)" @change="issue = null">
            <span>
              <strong>{{ String(p.number).padStart(2, '0') }}　{{ transcriptTime(p.start_ms) }} – {{ transcriptTime(p.end_ms) }}</strong>
              {{ p.excerpt }}
            </span>
          </label>
        </div>
      </div>
      <div class="outline-chat">
        <h3>{{ t.handoff }}</h3>
        <textarea id="outline-prompt" ref="promptBox" :aria-label="t.prompt" rows="3" readonly :value="outline.prompt" spellcheck="false" />
        <p>{{ t.privacy }}</p>
        <button id="outline-copy" class="preview-button" type="button" :disabled="busy" @click="copy">{{ t.copy }}</button>
        <p v-if="notice" role="status">{{ t[notice] }}</p>
        <label for="outline-reply">{{ t.answer }}</label>
        <textarea id="outline-reply" v-model="response" rows="2" spellcheck="false" autocomplete="off" placeholder='{"id":"…","sections":[1]}' />
        <button id="outline-review" class="preview-button" type="button" :disabled="busy || !response.trim()" @click="review">{{ t.review }}</button>
      </div>
    </div>
    <p v-if="issue" class="local-error" role="alert">{{ t[issue] }}</p>
    <div class="chat-cut-row outline-actions">
      <div>
        <strong id="outline-selected" role="status">{{ t.selected }} {{ chosen.length ? [...chosen].sort((a, b) => a - b).join(' · ') : '0' }}</strong>
        <p>{{ t.context }}</p>
      </div>
      <div class="chat-cut-actions">
        <button id="outline-cancel" class="preview-button" type="button" :disabled="busy" @click="emit('cancel')">{{ t.cancel }}</button>
        <button id="outline-inspect" class="preview-button preview-primary" type="button" :disabled="busy || !chosen.length" @click="inspect">{{ t.open }}</button>
      </div>
    </div>
  </section>
</template>

<style scoped>
.outline { margin-block: 12px; padding: 15px; border-radius: 8px; background: var(--preview-green-soft); }
.outline .outline-metrics { font: 13px/1.6 var(--preview-mono); }
.outline-layout { display: grid; grid-template-columns: minmax(0, 1.6fr) minmax(280px, 1fr); gap: 16px; margin-top: 10px; }
.outline-search { display: flex; align-items: center; gap: 6px; margin-bottom: 6px; }
.outline-search input { margin: 0; min-width: 0; font-size: 13px; }
.outline-search button { flex-shrink: 0; }
.outline-search button[aria-pressed=true] { background: var(--preview-green); color: white; }
.outline-grid { min-width: 0; max-height: 312px; overflow: auto; border-radius: 7px; background: var(--preview-paper); border: 1px solid #c4dbd0; }
.outline-grid label { display: flex; align-items: start; padding: 10px; border-bottom: 1px solid var(--preview-line); gap: 10px; font-weight: 400; cursor: pointer; }
.outline-grid span { min-width: 0; overflow-wrap: anywhere; }
.outline-grid label.picked { background: color-mix(in srgb, var(--preview-green) 11%, white); }
.outline-grid label:hover { box-shadow: inset 3px 0 var(--preview-green); }
.outline-grid input { flex: none; height: 16px; min-height: 0; width: 16px; accent-color: var(--preview-green); }
.outline-grid strong { display: block; color: var(--preview-green); font: 600 13px/1.7 var(--preview-mono); }
.outline-chat label { display: block; margin-top: 12px; }
.outline-chat textarea { font: 12px/1.5 var(--preview-mono); margin-bottom: 6px; }
.outline-chat button { margin-top: 6px; }
.outline-actions { margin-top: 12px; border-top: 1px solid #c4dbd0; padding-top: 12px; }
.outline-actions strong { font-size: 14px; }
@media(max-width: 770px) {
  .outline { padding: 10px; }
  .outline-layout { grid-template-columns: minmax(0, 1fr); }
  .outline-search { flex-wrap: wrap; }
  .outline-search input { flex: 1 1 150px; }
  .outline-grid { max-height: 235px; }
  .outline-actions .chat-cut-actions { flex-direction: column-reverse; align-items: stretch; width: 100%; }
}
</style>
