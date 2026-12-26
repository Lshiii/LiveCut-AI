<script setup lang="ts">
import { computed, nextTick, ref, shallowRef, useId, watch } from 'vue'
import { parseTopicTime, topicTime } from '../src/topics'
import { type LocalCue, maxLocalCutRanges } from './localCut'
import { rangeOpenings } from '../src/clipReviewHints'
import { manualCutRange, type ManualCutEntry } from './manualCut'
import './local-manual-ranges.css'

const props = defineProps<{
  locale: 'zh-CN' | 'en'
  durationMs: number
  sourceMs: number
  readPlayhead?: () => number
  ranges: readonly ManualCutEntry[]
  cues?: readonly LocalCue[]
  disabled?: boolean
}>()
const emit = defineEmits<{
  'update:ranges': [ranges: ManualCutEntry[]]
  seek: [sourceMs: number]
}>()

const labels = {
  'zh-CN': {
    title: '手动选段', in: '入点', out: '出点',
    markIn: '用播放位置设入点', markOut: '用播放位置设出点',
    hint: '可用原片播放位置设点，也可输入时间，例如 00:14.250。',
    needVideo: '选择视频并读取时长后，即可设置剪点。',
    add: '添加区间', save: '保存区间', cancel: '取消编辑',
    limit: '已达到 3,000 个手动区间。仍可编辑或删除已有区间。',
    retained: '已保留的原片区间', empty: '添加区间后会显示在这里。',
    rangeTime: (start: string, end: string) => `原片 ${start} 至 ${end}`,
    jump: (number: number) => `定位到第 ${number} 段入点`,
    edit: (number: number) => `编辑第 ${number} 段`,
    remove: (number: number) => `删除第 ${number} 段`,
    editText: '编辑', removeText: '删除',
    intro: '这段像开场介绍，听听是否重复', undo: '撤销删除',
    added: '已添加区间。', saved: '已保存区间。', deleted: '已删除区间。',
    marked: (field: string, time: string) => `${field}已设为 ${time}。`,
    issues: {
      missing: '请输入入点和出点。',
      invalid: '请输入有效时间，例如 00:14.250。',
      reversed: '出点必须晚于入点。',
      outOfDuration: (end: string) => `请将入点和出点设在原片时长 ${end} 内。`,
    },
  },
  en: {
    title: 'Manual ranges', in: 'In point', out: 'Out point',
    markIn: 'Use playhead as in point', markOut: 'Use playhead as out point',
    hint: 'Use the source playhead or enter a time such as 00:14.250.',
    needVideo: 'Choose a video and wait for its duration to load.',
    add: 'Add range', save: 'Save range', cancel: 'Cancel edit',
    limit: 'All 3,000 manual ranges are in use. You can still edit or remove a range.',
    retained: 'Retained source ranges', empty: 'Add a range to show it here.',
    rangeTime: (start: string, end: string) => `Source ${start} to ${end}`,
    jump: (number: number) => `Seek to start of range ${number}`,
    edit: (number: number) => `Edit range ${number}`,
    remove: (number: number) => `Delete range ${number}`,
    editText: 'Edit', removeText: 'Delete',
    intro: 'Check for a repeated introduction', undo: 'Undo delete',
    added: 'Range added.', saved: 'Range saved.', deleted: 'Range deleted.',
    marked: (field: string, time: string) => `${field} set to ${time}.`,
    issues: {
      missing: 'Enter an in point and an out point.',
      invalid: 'Enter a valid time such as 00:14.250.',
      reversed: 'The out point must come after the in point.',
      outOfDuration: (end: string) => `Choose in and out points within the source duration of ${end}.`,
    },
  },
}

type Field = 'in' | 'out'
type Issue = NonNullable<ReturnType<typeof manualCutRange>['issue']>
type Notice = 'added' | 'saved' | 'deleted' | { field: Field; ms: number }
const t = computed(() => labels[props.locale])
const openings = computed(() => rangeOpenings(props.cues ?? [], props.ranges))
const deletion = shallowRef<{ before: ManualCutEntry[]; after: string } | null>(null)
const canUndo = computed(() => deletion.value?.after === JSON.stringify(props.ranges))
const ready = computed(() => !props.disabled && Number.isSafeInteger(props.durationMs) && props.durationMs > 0)
const uid = useId()
const start = ref(''), end = ref('')
const editing = ref<number | null>(null)
defineExpose({ editing: computed(() => editing.value !== null || !!start.value || !!end.value) })
const atLimit = computed(() => editing.value === null && props.ranges.length >= maxLocalCutRanges)
const invalid = shallowRef<{ field: Field; issue: Issue } | null>(null)
const notice = shallowRef<Notice | null>(null)
const startInput = ref<HTMLInputElement | null>(null), endInput = ref<HTMLInputElement | null>(null)
const list = ref<HTMLOListElement | null>(null)
const errorText = computed(() => {
  const issue = invalid.value?.issue
  if (!issue) return ''
  return issue === 'outOfDuration' ? t.value.issues.outOfDuration(topicTime(props.durationMs)) : t.value.issues[issue]
})
const noticeText = computed(() => {
  const note = notice.value
  if (!note) return ''
  return typeof note === 'string' ? t.value[note] : t.value.marked(t.value[note.field], topicTime(note.ms))
})

function parsed(value: string) {
  return value.trim() ? parseTopicTime(value) ?? Number.NaN : null
}
function clearFeedback() {
  invalid.value = null
  notice.value = null
}
function clearForm() {
  editing.value = null
  start.value = end.value = ''
  clearFeedback()
}
function mark(field: Field) {
  if (!ready.value) return
  const ms = props.readPlayhead?.() ?? props.sourceMs
  if (!Number.isSafeInteger(ms) || ms < 0 || ms > props.durationMs) return
  if (field === 'in') start.value = topicTime(ms)
  else end.value = topicTime(ms)
  invalid.value = null
  notice.value = { field, ms }
}
function focusField(field: Field) {
  const input = field === 'in' ? startInput : endInput
  void nextTick(() => { input.value?.focus(); input.value?.select() })
}
function saveRange() {
  if (!ready.value || atLimit.value) return
  const from = parsed(start.value), to = parsed(end.value)
  const result = manualCutRange(from, to, props.durationMs)
  if (result.issue !== null) {
    const field: Field = from === null || !Number.isSafeInteger(from) || from >= props.durationMs ? 'in' : 'out'
    invalid.value = { field, issue: result.issue }
    notice.value = null
    focusField(field)
    return
  }
  const current = editing.value === null ? undefined : props.ranges.find(range => range.id === editing.value)
  if (editing.value !== null && !current) { clearForm(); return }
  if (!current) {
    const id = props.ranges.reduce((next, range) => Math.max(next, range.id + 1), 1)
    emit('update:ranges', [...props.ranges, { ...result.part, id }])
  } else if (current.start_ms !== result.part.start_ms || current.end_ms !== result.part.end_ms) {
    emit('update:ranges', props.ranges.map(range => range.id === current.id ? { ...result.part, id: current.id } : range))
  }
  clearForm()
  notice.value = current ? 'saved' : 'added'
}
function editRange(range: ManualCutEntry) {
  if (!ready.value) return
  if (editing.value !== range.id) {
    editing.value = range.id
    start.value = topicTime(range.start_ms)
    end.value = topicTime(range.end_ms)
    clearFeedback()
  }
  focusField('in')
}
function cancelEdit() {
  const id = editing.value
  clearForm()
  if (id === null) return
  void nextTick(() => list.value?.querySelector<HTMLElement>(`[data-range-edit="${id}"]`)?.focus())
}
function removeRange(id: number) {
  if (!ready.value) return
  const index = props.ranges.findIndex(range => range.id === id)
  if (index < 0) return
  const next = props.ranges[index + 1] ?? props.ranges[index - 1]
  const remaining = props.ranges.filter(range => range.id !== id)
  deletion.value = { before: props.ranges.map(r => ({ ...r })), after: JSON.stringify(remaining) }
  emit('update:ranges', remaining)
  if (editing.value === id) clearForm()
  notice.value = 'deleted'
  void nextTick(() => {
    if (next) list.value?.querySelector<HTMLElement>(`[data-range-delete="${next.id}"]`)?.focus()
    else startInput.value?.focus()
  })
}
function undoRemoval() {
  if (!ready.value || !canUndo.value || !deletion.value) return
  emit('update:ranges', deletion.value.before)
  deletion.value = null
  notice.value = null
}
watch(() => props.ranges, ranges => {
  if (!canUndo.value) deletion.value = null
  if (editing.value !== null && !ranges.some(range => range.id === editing.value)) clearForm()
})
</script>

<template>
  <div class="local-manual">
    <h2 :id="`${uid}-title`">{{ t.title }}</h2>
    <p :id="`${uid}-hint`" class="local-manual-hint">{{ ready ? t.hint : t.needVideo }}</p>
    <form :aria-labelledby="`${uid}-title`" @submit.prevent="saveRange">
      <fieldset class="local-manual-form" :disabled="!ready">
        <div class="local-manual-points">
          <div class="local-manual-point">
            <label :for="`${uid}-in`">{{ t.in }}</label>
            <input :id="`${uid}-in`" ref="startInput" v-model="start" type="text" placeholder="00:00.000"
              :aria-describedby="invalid?.field === 'in' ? `${uid}-hint ${uid}-issue` : `${uid}-hint`"
              :aria-invalid="invalid?.field === 'in' || undefined" @input="clearFeedback">
            <button type="button" class="preview-button" @click="mark('in')">{{ t.markIn }}</button>
          </div>
          <div class="local-manual-point">
            <label :for="`${uid}-out`">{{ t.out }}</label>
            <input :id="`${uid}-out`" ref="endInput" v-model="end" type="text" placeholder="00:00.000"
              :aria-describedby="invalid?.field === 'out' ? `${uid}-hint ${uid}-issue` : `${uid}-hint`"
              :aria-invalid="invalid?.field === 'out' || undefined" @input="clearFeedback">
            <button type="button" class="preview-button" @click="mark('out')">{{ t.markOut }}</button>
          </div>
        </div>
        <div class="local-manual-actions">
          <button class="preview-button preview-primary" type="submit" :disabled="atLimit">{{ editing === null ? t.add : t.save }}</button>
          <button v-if="editing !== null" class="preview-button" type="button" @click="cancelEdit">{{ t.cancel }}</button>
        </div>
      </fieldset>
      <p v-if="atLimit" class="local-manual-hint" role="status">{{ t.limit }}</p>
      <p v-if="errorText" :id="`${uid}-issue`" class="local-manual-error" role="alert">{{ errorText }}</p>
      <p class="local-manual-notice" :class="{ 'preview-screen-reader': !noticeText }" role="status">{{ noticeText }}</p>
    </form>

    <h3 class="local-manual-list-title">{{ t.retained }}
      <button v-if="canUndo" type="button" class="preview-button" :disabled="!ready" @click="undoRemoval">{{ t.undo }}</button>
    </h3>
    <ol v-if="ranges.length" ref="list" class="local-manual-list">
      <li v-for="(range, index) in ranges" :key="range.id" class="local-manual-range" :class="{ 'is-editing': editing === range.id }">
        <div class="local-manual-range-clock">
          <button type="button" class="local-manual-time" :aria-label="t.jump(index + 1)" :aria-describedby="`${uid}-range-${range.id}`"
            :disabled="!ready" @click="emit('seek', range.start_ms)">
            <time>{{ topicTime(range.start_ms) }}</time><span aria-hidden="true">–</span><time>{{ topicTime(range.end_ms) }}</time>
          </button>
          <span class="preview-screen-reader" :id="`${uid}-range-${range.id}`">{{ t.rangeTime(topicTime(range.start_ms), topicTime(range.end_ms)) }}</span>
          <small class="local-manual-duration">{{ topicTime(range.end_ms - range.start_ms) }}</small>
        </div>
        <div class="local-manual-actions">
          <button type="button" class="preview-button" :aria-label="t.edit(index + 1)"
            :data-range-edit="range.id" :disabled="!ready" @click="editRange(range)">{{ t.editText }}</button>
          <button type="button" class="preview-button" :aria-label="t.remove(index + 1)"
            :data-range-delete="range.id" :disabled="!ready" @click="removeRange(range.id)">{{ t.removeText }}</button>
        </div>
        <button v-if="openings[index]" type="button" class="local-manual-opening"
          :disabled="!ready" :title="openings[index]?.text" @click="emit('seek', range.start_ms)">
          <strong v-if="openings[index]?.intro">{{ t.intro }}</strong>
          <span>{{ openings[index]?.text }}</span>
        </button>
      </li>
    </ol>
    <p v-else class="local-manual-hint">{{ t.empty }}</p>
  </div>
</template>
