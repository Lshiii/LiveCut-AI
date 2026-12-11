<script setup lang="ts">
import { computed, ref } from 'vue'
import type { IntentPart, IntentUtterance } from './intentClips'
import { topicTime } from './topics'

const props = defineProps<{ part: IntentPart; utterances: IntentUtterance[]; disabled: boolean; canEdit?: boolean; editDisabled?: boolean }>()
const emit = defineEmits<{ seek: [timeMs: number]; edit: [utteranceId: string, event: MouseEvent] }>()
const PAGE_SIZE = 24
const open = ref(false)
const offset = ref(0)
const bounds = computed(() => {
  const start = props.utterances.findIndex(row => row.utterance_id === props.part.start_utterance_id)
  const end = props.utterances.findIndex(row => row.utterance_id === props.part.end_utterance_id)
  if (start < 0 || end < start || props.utterances[start]?.start_ms !== props.part.start_ms
    || props.utterances[end]?.end_ms !== props.part.end_ms) return null
  return { start, end, count: end - start + 1 }
})
const visibleRows = computed(() => {
  const range = bounds.value
  return open.value && range ? props.utterances.slice(range.start + offset.value, Math.min(range.end + 1, range.start + offset.value + PAGE_SIZE)) : []
})
</script>

<template>
  <details v-if="bounds" class="intent-part-transcript" @toggle="open = ($event.target as HTMLDetailsElement).open">
    <summary>核对本段全部原句 <span>{{ bounds.count }} 句</span></summary>
    <template v-if="open">
      <ol class="part-transcript-rows">
        <li v-for="row in visibleRows" :key="row.utterance_id">
          <button type="button" class="text-button part-transcript-seek" :disabled="disabled" @click="emit('seek', row.start_ms)">
            <time>{{ topicTime(row.start_ms) }}</time><span>{{ row.text }}</span>
          </button>
          <button v-if="canEdit" type="button" class="text-button part-transcript-edit" :disabled="disabled || editDisabled"
            :aria-label="`在逐句粗剪中定位 ${topicTime(row.start_ms)}`" @click="emit('edit', row.utterance_id, $event)">逐句剪</button>
        </li>
      </ol>
      <nav v-if="bounds.count > PAGE_SIZE" class="part-transcript-pages" aria-label="本段原句分页">
        <button type="button" class="text-button" :disabled="offset === 0" @click="offset -= PAGE_SIZE">上一页</button>
        <span role="status">{{ offset + 1 }}–{{ offset + visibleRows.length }} / {{ bounds.count }} 句</span>
        <button type="button" class="text-button" :disabled="offset + PAGE_SIZE >= bounds.count" @click="offset += PAGE_SIZE">下一页</button>
      </nav>
    </template>
  </details>
</template>

<style scoped>
.intent-part-transcript { margin: 8px 0; color: var(--workspace-muted, #675f56); font-size: 13px; }
summary { cursor: pointer; width: fit-content; max-width: 100%; padding: 4px 0; color: var(--workspace-text, #292621); }
summary span { margin-inline-start: 6px; color: var(--workspace-muted, #675f56); }
.part-transcript-rows { padding: 0; margin: 6px 0; list-style: none; border: 1px solid var(--workspace-border, #e4e0d8); border-radius: 8px; }
.part-transcript-rows li + li { border-top: 1px solid var(--workspace-border, #e4e0d8); }
.part-transcript-rows li { display: flex; align-items: flex-start; }
.part-transcript-seek { display: flex; align-items: baseline; gap: 10px; flex: 1; min-width: 0; padding: 8px 10px; text-align: left; line-height: 1.6; }
.part-transcript-edit { flex: none; margin: 2px 4px 2px 0; padding: 6px 8px; white-space: nowrap; }
.part-transcript-rows time { flex: none; font-variant-numeric: tabular-nums; }
.part-transcript-rows span { min-width: 0; color: var(--workspace-text, #292621); white-space: pre-wrap; overflow-wrap: anywhere; }
.part-transcript-pages { display: flex; flex-wrap: wrap; gap: 8px 12px; align-items: center; }
.part-transcript-pages button { padding: 4px 0; }
</style>
