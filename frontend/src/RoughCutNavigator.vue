<script setup lang="ts">
import type { RoughCutEntry } from './roughCutReview'
import { topicTime } from './topics'

defineProps<{
  entries: readonly RoughCutEntry[]
  position: number | null
  disabled: boolean
  editable: boolean
  undoable?: boolean
  audition?: string
}>()
defineEmits<{
  jump: [entry: RoughCutEntry]
  context: [entry: RoughCutEntry]
  remove: [entry: RoughCutEntry]
  undo: []
  adjust: [index: number, field: 'start' | 'end', event: Event]
}>()
</script>

<template>
  <section class="cut-navigator" aria-label="按成片顺序回看">
    <header><strong>保留片段</strong><span>点原句定位到成片</span></header>
    <div v-if="undoable" class="hint" role="status">
      <span>已从草稿移除一段</span>
      <button :disabled="!editable" type="button" @click="$emit('undo')">撤销移除</button>
    </div>
    <ol>
      <li v-for="(entry, i) in entries" :key="entry.index"
        :class="{ current: position !== null && position >= entry.offset && position < (entries[i+1]?.offset ?? Infinity) }">
        <button class="jump" type="button" :disabled="disabled" :title="entry.firstLine"
          :aria-label="`定位到成片第 ${i + 1} 段，${entry.firstLine}`" @click="$emit('jump', entry)">
          <time>{{ topicTime(entry.offset) }}</time><span>{{ entry.firstLine }}</span>
        </button>
        <div v-if="entry.warning" class="hint">
          <span>{{ entry.warning }}</span>
          <button v-if="entry.listen" :disabled="disabled" type="button"
            :aria-pressed="audition === 'context:' + i" @click="$emit('context', entry)">{{
              audition === 'context:' + i ? '停止回听' : entry.excludedBefore ? '回听已排除的前文' : '回听前文'
            }}</button>
          <button v-if="editable" type="button" @click="$emit('adjust', i, entry.edge, $event)">调整剪点</button>
          <button v-if="editable && entry.intro && entries.length > 1" type="button"
            :aria-label="'移除第 ' + (i + 1) + ' 段开场介绍'" @click="$emit('remove', entry)">移除这一段</button>
        </div>
      </li>
    </ol>
  </section>
</template>

<style scoped>
.cut-navigator { margin: 10px 0; }
header, .hint { display:flex; flex-wrap:wrap; align-items:center; gap:4px 12px; }
header { justify-content:space-between; font-size:13px; margin-bottom:8px; }
header span { color:var(--workspace-muted); font-size:12px; }
ol { margin:0; padding:0; list-style:none; display:grid; gap:4px; }
li { min-width:0; background:var(--workspace-surface); border-radius:6px; border-left:3px solid transparent; }
li.current { background:var(--workspace-accent-soft); border-left-color:var(--workspace-accent); }
button { font:inherit; background:none; border:0; color:inherit; cursor:pointer; }
button:disabled { cursor:default; opacity:.6; }
.jump { display:grid; width:100%; min-width:0; grid-template-columns:auto minmax(0,1fr); align-items:baseline; gap:11px; padding:9px 10px; text-align:left; font-size:13px; }
.jump span { overflow:hidden; white-space:nowrap; text-overflow:ellipsis; }
.jump time { color:var(--workspace-muted); font-size:12px; font-variant-numeric:tabular-nums; }
.current time, button:enabled:hover { color:var(--workspace-accent); }
.hint { margin:-3px 10px 4px; min-height:28px; font-size:12px; line-height:1.6; }
.hint span { color:var(--studio-warning); }
.hint button { padding:4px 0; color:var(--workspace-accent); }
.hint button:hover { text-decoration:underline; }
</style>
