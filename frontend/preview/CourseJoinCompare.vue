<script setup lang="ts">
import { computed } from 'vue'
import { topicTime } from '../src/topics'
import type { CourseJoin, JoinPlayback } from './courseJoins'

const props = defineProps<{ locale: 'zh-CN' | 'en'; playback: JoinPlayback; dirty: boolean; busy: boolean }>()
const emit = defineEmits<{ listen: [selection: { index: number; restored: boolean }]; confirm: [join: CourseJoin] }>()
const labels = {
  'zh-CN': {
    current: '听当前接点', restored: '听补回后', total: '补回后总长', over: '超出原要求',
    add: '确认补回', max: '补回后超过网页上限 3 分钟。', dirty: '请先应用或还原手动输入的剪点。',
  },
  en: {
    current: 'Current cut', restored: 'With context', total: 'New length', over: 'Over brief by',
    add: 'Restore footage', max: 'This would exceed the three-minute limit.', dirty: 'Apply or revert your pending time edits first.',
  },
}
const t = computed(() => labels[props.locale])
const row = computed(() => props.playback.join)
</script>

<template>
  <div id="course-join-compare">
    <p id="course-join-impact">
      <span>{{ t.total }} <b>{{ topicTime(row.total) }}</b> (+{{ row.added / 1000 }} s)</span>
      <strong v-if="row.over">{{ t.over }} {{ row.over / 1000 }} s</strong>
    </p>
    <div class="course-join-actions">
      <button v-for="restored in [false, true]" :key="Number(restored)" type="button"
        :id="restored ? 'course-join-with' : 'course-join-current'" aria-controls="course-replay-video"
        :aria-pressed="playback.restored === restored" :disabled="busy" @click="emit('listen', { index: row.index, restored })">
        {{ restored ? t.restored : t.current }}
      </button>
      <button id="course-join-apply" class="replay-primary" type="button" aria-describedby="course-join-impact"
        :disabled="busy || dirty || !row.canApply" @click="emit('confirm', row)">{{ t.add }}</button>
    </div>
    <p v-if="dirty || !row.canApply" role="status">{{ dirty ? t.dirty : t.max }}</p>
  </div>
</template>
