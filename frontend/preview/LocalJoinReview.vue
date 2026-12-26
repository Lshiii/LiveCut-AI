<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { JoinReview } from './cutJoins'
import { topicTime } from '../src/topics'
import './local-join-review.css'

const props = defineProps<{
  locale: 'zh-CN' | 'en'
  rows: readonly JoinReview[]
  total: number
  limit: number | null
  active: string | null
  busy: boolean
  editing: boolean
  manual: boolean
  added: number
}>()
const emit = defineEmits<{
  listen: [row: JoinReview, withLead: boolean]
  restore: [row: JoinReview]
  undo: []
  stop: []
}>()
const labels = {
  'zh-CN': {
    title: '检查接点', pair: (n: number) => '第 ' + n + ' → ' + (n + 1) + ' 段',
    turn: '从转折或承接词开始', inside: '入点在字幕中间', plain: '',
    listen: '听接点', stop: '停止试听', lead: '看原片前文', compare: '试听补回后', add: '确认补回',
    merge: '补回后会连成一段',
    after: '补回后总长', over: '超出原要求', undo: '撤销补回', restored: '已补回前文',
    dirty: '请先保存区间或取消手动编辑。', adjust: '只在「按时间」下修改入点。',
    origin: '原片入点', original: '现在从这里开始', check: '这段曾被剪掉，请先核对是否符合原要求。',
  },
  en: {
    title: 'Check joins', pair: (n: number) => 'Clips ' + n + ' → ' + (n + 1),
    turn: 'Starts with a transition', inside: 'Starts mid-caption', plain: '',
    listen: 'Play join', stop: 'Stop preview', lead: 'See previous lines', compare: 'Hear with context', add: 'Add context',
    merge: 'This will join the two clips',
    after: 'New length', over: 'Over the brief by', undo: 'Undo addition', restored: 'Context added',
    dirty: 'Finish or cancel the manual edit first.', adjust: 'Switch to By time to change the in point.',
    origin: 'Source in', original: 'Current opening', check: 'This passage was left out. Check it against your brief.',
  },
}
const t = computed(() => labels[props.locale])
const selected = ref(0)
const opened = ref(false)
const row = computed(() => props.rows.find(item => item.index === selected.value))
watch(() => props.rows, rows => {
  opened.value = false
  const retained = props.added && rows.find(row => row.index === selected.value)
  selected.value = (retained || rows.find(row => row.kind !== 'plain') || rows[0])?.index ?? 0
}, { immediate: true })
function change(event: Event) {
  emit('stop')
  selected.value = Number((event.target as HTMLSelectElement).value)
  opened.value = false
}
const seconds = (ms: number) => String(ms / 1000) + ' s'
function toggle() {
  if (opened.value && props.active === 'context') emit('stop')
  opened.value = !opened.value
}
</script>

<template>
  <section v-if="rows.length || added" class="join-review" :aria-label="t.title">
    <div v-if="added" class="join-saved" role="status">
      <span>{{ t.restored }} · +{{ seconds(added) }} · {{ topicTime(total) }}</span>
      <button id="join-undo" class="preview-button" type="button" :disabled="busy || editing" @click="emit('undo')">{{ t.undo }}</button>
    </div>
    <template v-if="row">
      <div class="join-tools">
        <label for="join-select">{{ t.title }}</label>
        <select id="join-select" :value="row.index" :disabled="busy" :aria-describedby="row.kind === 'plain' ? undefined : 'join-warning'" @change="change">
          <option v-for="item in rows" :key="item.index" :value="item.index">
            {{ t.pair(item.index) }} · {{ topicTime(item.at) }}{{ item.kind === 'plain' ? '' : ' *' }}
          </option>
        </select>
        <button id="join-play" type="button" class="preview-button" :disabled="busy" :aria-pressed="active === 'join'"
          @click="row && emit('listen', row, false)">{{ active === 'join' ? t.stop : t.listen }}</button>
        <button v-if="row.lead" id="join-toggle" type="button" class="join-toggle" :aria-expanded="opened"
          @click="toggle">{{ t.lead }} <span aria-hidden="true">{{ opened ? '−' : '+' }}</span></button>
        <span v-if="row.kind !== 'plain'" id="join-warning">* {{ t[row.kind] }}</span>
      </div>
      <div v-if="opened && row.lead" id="join-proposal" class="join-compare">
        <p class="join-info">{{ t.origin }} · {{ topicTime(row.lead.start) }} → {{ topicTime(row.after.start_ms) }}</p>
        <p class="join-excerpt">{{ row.lead.text }}</p>
        <p v-if="row.opening" class="join-opening">{{ t.original }} · {{ row.opening }}</p>
        <p class="join-info">{{ t.check }}</p>
        <div class="join-length">
          <b>+{{ seconds(row.lead.added) }}</b>
          <span>{{ t.after }} {{ topicTime(total + row.lead.added) }}</span>
          <strong v-if="limit && total + row.lead.added > limit" id="join-over">{{ t.over }} {{ seconds(total + row.lead.added - limit) }}</strong>
          <span v-if="row.lead.merges">{{ t.merge }}</span>
        </div>
        <div class="join-tools">
          <button type="button" class="preview-button" id="join-compare" :disabled="busy" :aria-pressed="active === 'context'"
            @click="row && emit('listen', row, true)">{{ active === 'context' ? t.stop : t.compare }}</button>
          <button v-if="manual" type="button" class="preview-button preview-primary" id="join-add"
            :disabled="busy || editing" @click="row && emit('restore', row)">{{ t.add }}</button>
          <span v-else>{{ t.adjust }}</span>
        </div>
      </div>
    </template>
    <p v-if="editing && (added || opened)" class="join-info">{{ t.dirty }}</p>
  </section>
</template>
