<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { topicTime } from '../src/topics'
import { downloadBlob } from '../src/useMp4Export'
import type { LocalCue } from './localCut'
import type { LocalSubtitles } from './localMediaPair'
import { spellingOffsets } from './spellingHints'
import { correctSource, difference, numberLines, previewText, proofError,
  type ProofHint, type ProofRow, type TextChange } from './localCorrections'
import './local-proof.css'

const props = defineProps<{
  source: number; captions: LocalSubtitles; locale: 'zh-CN' | 'en'; durationMs: number
  playing: boolean; busy: boolean
  practice?: boolean
}>()
const emit = defineEmits<{
  change: [source: number, before: LocalSubtitles, after: LocalSubtitles]
  listen: [source: number, start: number, end: number]
  pause: []
}>()

const copy = {
  'zh-CN': {
    title: '校对原片字幕', open: '查找与校对', close: '收起', undo: '撤销上次修改', download: '下载原片 SRT',
    intro: '回听原声，核对数字和专有名词。改字保留剪点，原文件不变。',
    find: '查找原文', replace: '替换为', preview: '预览替换', numbers: '只看含数字的字幕', reset: '清空筛选',
    note: '全文按原字匹配，区分大小写。改字后会重新匹配主题，未应用的微调和旧 AI 回复会清除。',
    check: '读音相近的词可能意思不同。已勾选全部匹配项，回听后请取消不该改的句子。',
    whole: '仅替换完整英文单词。预览时默认全选，请先核对。', silent: '练习使用无声视频，点击时间可定位原片。',
    numberHint: '优先列出数字相同或相近的原句，请回听后自行核对数字和单位。',
    match: (n: number) => '找到 ' + n + ' 条字幕', count: (n: number, hits: number) => '已选 ' + n + ' 条 · 将替换 ' + hits + ' 处',
    apply: '应用所选替换', cancel: '取消', edit: '改字', save: '确认修改', previous: '上一页', next: '下一页',
    pick: '替换第', line: '编辑第', unit: '条字幕', before: '原文', after: '修改后', blank: '空白字幕，请修改替换文字',
    listen: '回听', pause: '暂停回听', unavailable: '超出原片', edited: '字幕已更新，剪点已保留。可下载原片 SRT 或保存草稿。',
    none: '没有需要替换的文字。请检查大小写和替换内容。', restored: '已撤销上次字幕修改。', file: '下载失败，请检查浏览器设置。',
    size: '替换后超过 1 MiB，请缩小替换范围或缩短文字。',
    invalid: '请保留有效文字，不能有空行、时间码行或无效字符。', finish: '请先确认或取消正在编辑的字幕。',
    busy: '请先完成当前操作，再校对字幕。', all: '全选', clear: '取消全选',
  },
  en: {
    title: 'Review source captions', open: 'Find and correct', close: 'Collapse', undo: 'Undo correction', download: 'Download source SRT',
    intro: 'Listen for names and numbers. Corrections keep your cuts and leave the source file intact.',
    find: 'Find text', replace: 'Replace with', preview: 'Preview changes', numbers: 'Numbers only', reset: 'Clear filters',
    note: 'Search is literal and case-sensitive. Editing recalculates topic matches and clears pending trims and old AI replies.',
    check: 'Similar sounds may have different meanings. All matches are selected. Listen and uncheck any lines to keep.',
    whole: 'Whole English words only. Previews start with all matches selected. Review before applying.', silent: 'This practice video is silent. Choose a timestamp to see the source.',
    numberHint: 'Exact and similar numbers come first. Listen to confirm the digits and units.',
    match: (n: number) => n + (n === 1 ? ' caption found' : ' captions found'),
    count: (n: number, hits: number) => n + ' selected · ' + hits + (hits === 1 ? ' replacement' : ' replacements'),
    apply: 'Apply selected changes', cancel: 'Cancel', edit: 'Edit', save: 'Save correction', previous: 'Previous', next: 'Next',
    pick: 'Replace in caption ', line: 'Edit caption ', unit: '', before: 'Original', after: 'Revised', blank: 'Empty caption. Check the replacement.',
    listen: 'Listen at', pause: 'Pause playback', unavailable: 'Outside video', edited: 'Captions updated. Your cuts are intact. Download the source SRT or save a draft.',
    none: 'No changes to preview. Check the capitalization and replacement.', restored: 'Last correction undone.', file: 'Download failed. Check your browser settings.',
    size: 'This would exceed 1 MiB. Shorten the replacement or narrow your selection.',
    invalid: 'Keep some text. Remove empty lines, timecode rows or invalid characters.', finish: 'Save or cancel the line you are editing first.',
    busy: 'Finish the current operation before correcting captions.', all: 'Select all', clear: 'Deselect all',
  },
}
const t = computed(() => copy[props.locale])
const expanded = ref(false)
const panel = ref<HTMLElement | null>(null)
const find = ref(''), replace = ref('')
const digits = ref(false), numberHint = ref(''), phonetic = ref(false), wholeWord = ref(false)
const edit = shallowRef<LocalCue | null>(null)
const line = ref('')
const preview = shallowRef<TextChange[] | null>(null)
const selected = ref(new Set<number>())
const history = shallowRef<LocalSubtitles[]>([])
const historyLimit = 5
const page = ref(0)
const message = ref<'edited' | 'restored' | 'none' | null>(null)
const error = ref<'invalid' | 'size' | 'file' | 'finish' | null>(null)
const rows = computed<ProofRow[]>(() => {
  if (preview.value) return preview.value.map(change => ({ cue: change.cue, change }))
  const source = digits.value ? numberLines(props.captions.cues, numberHint.value) : props.captions.cues
  return source.filter(cue => cue.text.includes(find.value)
    && (!wholeWord.value || spellingOffsets(cue.text, find.value).length)).map(cue => ({ cue }))
})
const size = 6
const pages = computed(() => Math.max(1, Math.ceil(rows.value.length / size)))
const visible = computed(() => rows.value.slice(page.value * size, (page.value + 1) * size)
  .map(row => ({ ...row, diff: row.change ? difference(row.change) : null })))
const chosen = computed(() => preview.value?.filter(change => selected.value.has(change.cue.id)) ?? [])
const hits = computed(() => chosen.value.reduce((n, change) => n + change.count, 0))
const blocked = computed(() => props.busy || !!edit.value)
let disposed = false
let fromTopics = false
onBeforeUnmount(() => { disposed = true })

function cancelPreview() {
  preview.value = null
  selected.value = new Set()
  message.value = error.value = null
  phonetic.value = false
  page.value = 0
}
watch(find, () => {
  wholeWord.value = false
  cancelPreview()
}, { flush: 'sync' })
watch(digits, () => {
  cancelPreview()
  if (!digits.value) numberHint.value = ''
}, { flush: 'sync' })
watch(replace, cancelPreview, { flush: 'sync' })
function reset() {
  if (edit.value) return
  cancelPreview()
  find.value = replace.value = numberHint.value = ''
  digits.value = false
}
function review(hint: ProofHint) {
  if (disposed || props.busy) return
  expanded.value = true
  if (edit.value) error.value = 'finish'
  else {
    reset()
    fromTopics = true
    if ('numbers' in hint) {
      digits.value = true
      numberHint.value = hint.numbers
    } else {
      find.value = hint.from
      replace.value = hint.to
      wholeWord.value = !!hint.wholeWord
      phonetic.value = !wholeWord.value
      showPreview()
    }
  }
  void nextTick(() => { panel.value?.focus({ preventScroll: true }); panel.value?.scrollIntoView({ block: 'start' }) })
}
defineExpose({ review })

function selectAll(all: boolean) {
  selected.value = new Set(all ? preview.value?.map(item => item.cue.id) : [])
}
function showPreview() {
  if (blocked.value || !find.value.trim()) return
  error.value = message.value = null
  page.value = 0
  try {
    const changes = previewText(rows.value.map(row => row.cue), find.value, replace.value, wholeWord.value)
    if (!changes.length) { message.value = 'none'; return }
    preview.value = changes
    selectAll(true)
  } catch (reason) { error.value = proofError(reason) }
}
function begin(cue: LocalCue) {
  if (blocked.value || preview.value || !props.captions.cues.includes(cue)) return
  message.value = error.value = null
  edit.value = cue
  line.value = cue.text
  void nextTick(() => document.getElementById('proof-line')?.focus())
}
function publish(next: LocalSubtitles, undo = false) {
  if (disposed || props.busy) return
  const before = props.captions
  emit('change', props.source, before, next)
  history.value = undo ? history.value.slice(0, -1) : [...history.value.slice(1 - historyLimit), before]
  edit.value = null
  reset()
  expanded.value = false
  message.value = undo ? 'restored' : 'edited'
  if (fromTopics) void nextTick(() => {
    if (!disposed) document.getElementById('quick-cut-heading')?.scrollIntoView({ block: 'nearest' })
  })
  fromTopics = false
}
function commit() {
  if (disposed || props.busy || !expanded.value) return
  const cue = edit.value
  const changes = cue ? [{ cue, after: line.value, count: 1 }] : chosen.value
  if (!changes.length) return
  try { publish(correctSource(props.captions, changes)) }
  catch (reason) { error.value = proofError(reason) }
}
function undo() {
  const previous = history.value.at(-1)
  if (!blocked.value && previous && !preview.value) publish(previous, true)
}
function download() {
  if (props.busy || disposed) return
  try { downloadBlob(new Blob([props.captions.text], { type: 'application/x-subrip;charset=utf-8' }), 'livecut-source.srt') }
  catch { error.value = 'file' }
}
</script>

<template>
  <section ref="panel" class="preview-panel proof-panel" tabindex="-1" aria-labelledby="proof-title">
    <div class="proof-row">
      <div>
        <h2 id="proof-title">{{ t.title }}</h2>
        <p role="status" :class="{ 'proof-intro': !message && !practice }">{{ message ? t[message] : practice ? t.silent : t.intro }}</p>
      </div>
      <div class="proof-actions">
        <button v-if="history.length" id="proof-undo" class="preview-button" :disabled="blocked || !!preview" @click="undo">{{ t.undo }}</button>
        <button id="proof-download" class="preview-button" :disabled="busy" @click="download">{{ t.download }}</button>
        <button id="proof-open" class="preview-button" :disabled="!!edit" :aria-expanded="expanded" aria-controls="proof-body"
          @click="expanded = !expanded; fromTopics = false">{{ expanded ? t.close : t.open }}</button>
      </div>
    </div>
    <p v-if="error" class="local-error" role="alert">{{ t[error] }}</p>
    <div v-if="expanded" id="proof-body">
      <div class="proof-fields">
        <label>{{ t.find }}<input id="proof-find" v-model="find" maxlength="200" :disabled="!!edit" autocomplete="off" spellcheck="false"></label>
        <label>{{ t.replace }}<input id="proof-replace" v-model="replace" maxlength="200" :disabled="!!edit" autocomplete="off" spellcheck="false"></label>
        <button id="proof-preview" class="preview-button" :disabled="blocked || !find.trim() || !!preview" @click="showPreview">{{ t.preview }}</button>
        <label class="proof-check"><input id="proof-numbers" v-model="digits" type="checkbox" :disabled="!!edit">{{ t.numbers }}</label>
        <button class="preview-link" :disabled="!!edit" @click="reset(); fromTopics = false">{{ t.reset }}</button>
      </div>
      <p>{{ t.note }}</p>
      <p v-if="wholeWord || (phonetic && !practice)" class="proof-hint">{{ wholeWord ? t.whole : t.check }}</p>
      <p v-if="numberHint" class="proof-hint">{{ numberHint }} · {{ t.numberHint }}</p>
      <div class="proof-row proof-list-heading">
        <strong role="status">{{ preview ? t.count(chosen.length, hits) : t.match(rows.length) }}</strong>
        <div class="proof-actions">
          <button v-if="preview" id="proof-select" class="preview-link" @click="selectAll(selected.size !== preview.length)">{{ selected.size === preview.length ? t.clear : t.all }}</button>
          <button v-if="playing" id="proof-pause" class="preview-button" @click="emit('pause')">{{ t.pause }}</button>
          <template v-if="pages > 1">
            <button id="proof-prev" class="preview-button" :disabled="page === 0 || !!edit" @click="page--">{{ t.previous }}</button>
            <span>{{ page + 1 }} / {{ pages }}</span>
            <button id="proof-next" class="preview-button" :disabled="page + 1 >= pages || !!edit" @click="page++">{{ t.next }}</button>
          </template>
        </div>
      </div>
      <div v-for="{ cue, change, diff } in visible" :key="cue.id" class="proof-cue" :data-proof-id="cue.id">
        <div class="proof-actions">
          <input v-if="change" v-model="selected" type="checkbox" :value="cue.id" :aria-label="t.pick + cue.id + t.unit">
          <button class="preview-button" :data-proof-listen="cue.id" :aria-label="t.listen + ' ' + topicTime(cue.start_ms)"
            :disabled="busy || cue.start_ms >= durationMs" @click="emit('listen', source, cue.start_ms, cue.end_ms)">{{ topicTime(cue.start_ms) }}</button>
          <small v-if="cue.start_ms >= durationMs">{{ t.unavailable }}</small>
        </div>
        <div v-if="change && diff" class="proof-diff" :class="{ 'proof-skip': !selected.has(cue.id) }">
          <p><small>{{ t.before }}</small>{{ diff.start }}<del>{{ diff.old }}</del>{{ diff.end }}</p>
          <p><small>{{ t.after }}</small>{{ diff.start }}<ins>{{ diff.revised || (!change.after ? t.blank : '') }}</ins>{{ diff.end }}</p>
        </div>
        <div v-else-if="edit === cue" class="proof-editor">
          <textarea id="proof-line" v-model="line" :aria-label="t.line + cue.id + t.unit" rows="2" maxlength="1048576"
            @keydown.esc="edit = error = null" @input="error = null"></textarea>
          <div class="proof-actions">
            <button id="proof-save" class="preview-button preview-primary" :disabled="busy || line.trim() === cue.text" @click="commit">{{ t.save }}</button>
            <button id="proof-cancel" class="preview-button" @click="edit = error = null">{{ t.cancel }}</button>
          </div>
        </div>
        <template v-else>
          <p class="proof-original">{{ cue.text }}</p>
          <button class="preview-button" :data-proof-edit="cue.id" :disabled="blocked" @click="begin(cue)">{{ t.edit }}</button>
        </template>
      </div>
      <div v-if="preview" class="proof-actions proof-confirm">
        <button id="proof-apply" class="preview-button preview-primary" :disabled="busy || !chosen.length" @click="commit">{{ t.apply }}</button>
        <button id="proof-clear" class="preview-button" @click="cancelPreview">{{ t.cancel }}</button>
      </div>
      <p v-if="busy">{{ t.busy }}</p>
    </div>
  </section>
</template>
