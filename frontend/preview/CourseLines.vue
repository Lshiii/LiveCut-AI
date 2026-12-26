<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { topicTime } from '../src/topics'
import { transcriptTime } from '../src/transcriptSearch'
import type { courseTranscript } from './cs50Cut'

const props = defineProps<{
  groups: ReturnType<typeof courseTranscript>
  names: string[]
  locale: 'zh-CN' | 'en'
  cursor: number | null
  canShare: boolean
  canExport: boolean
  includeEdges: boolean
}>()
const emit = defineEmits<{ play: [ms: number]; share: [ms: number]; save: [] }>()
const copy = {
  'zh-CN': {
    hint: '点英文原句播放，点右侧链接图标分享这一句。时间码按成片计算。',
    empty: '这个区间没有字幕。', partial: '部分保留', edge: '仅供核对', source: '原片', follow: '跟随播放',
    link: '分享这句', save: '下载成片 SRT', play: '从这里播放',
  },
  en: {
    hint: 'Select a line to play it or its link icon to share that moment. Times follow the cut.',
    empty: 'No captions in this interval.', partial: 'Partial cue', edge: 'For review only', source: 'Source', follow: 'Follow playback',
    link: 'Share this line', save: 'Download cut SRT', play: 'Play from here',
  },
}
const t = computed(() => copy[props.locale])
const follow = ref(true)
const list = ref<HTMLElement | null>(null)
const selected = computed(() => {
  const ms = props.cursor
  if (ms === null) return null
  return props.groups.find(g => g.editStartMs <= ms && ms < g.editEndMs)?.lines
    .find(line => line.editMs <= ms && ms < line.untilMs)
})
// Scroll only the caption list. Never move the page or take keyboard focus during playback.
function revealLine() {
  const box = list.value
  if (!box || !selected.value || !follow.value) return
  const line = box.querySelector<HTMLElement>('[aria-current="time"]')
  if (!line) return
  const top = line.getBoundingClientRect().top - box.getBoundingClientRect().top
  if (top < 0 || top + line.offsetHeight > box.clientHeight) box.scrollTop += top - box.clientHeight / 3
}
onMounted(revealLine)
watch(() => props.groups, () => { if (list.value) list.value.scrollTop = 0 }, { flush: 'post' })
watch([selected, follow], revealLine, { flush: 'post' })
</script>

<template>
  <div class="course-lines">
    <p>{{ t.hint }}</p>
    <div class="course-lines-actions">
      <label><input v-model="follow" type="checkbox"> {{ t.follow }}</label>
      <button id="course-lines-srt" type="button" :disabled="!canExport" @click="emit('save')">{{ t.save }}</button>
    </div>
    <slot />
    <div ref="list" class="course-lines-scroll" tabindex="0" aria-labelledby="replay-intervals-heading">
      <section v-for="group in groups" :key="group.start_ms" class="course-lines-group">
        <h3><span>{{ String(group.partIndex + 1).padStart(2, '0') }}</span>{{ names[group.partIndex] }}</h3>
        <p v-if="!group.lines.length">{{ t.empty }}</p>
        <div v-for="line in group.lines" :key="line.id" class="course-line"
          :class="{ 'is-current': selected === line }">
          <button type="button" class="course-line-play" :data-line-ms="line.editMs"
            :aria-current="selected === line ? 'time' : undefined" aria-controls="course-replay-video"
            :title="t.play + ' · ' + t.source + ' ' + transcriptTime(line.sourceMs, true)" @click="emit('play', line.editMs)">
            <span class="course-line-clock">{{ topicTime(line.editMs) }}<em v-if="line.partial">{{ line.edge && !includeEdges ? t.edge : t.partial }} · {{ line.untilMs - line.editMs }} ms</em></span>
            <span lang="en">{{ line.text }}</span>
          </button>
          <button v-if="canShare" type="button" class="course-line-share" :data-share-ms="line.editMs"
            :title="t.link" :aria-label="t.link + ' · ' + topicTime(line.editMs)" @click="emit('share', line.editMs)">
            <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true">
              <path d="M10 13.8a4.5 4.5 0 0 0 6.4 0l4-4a4.52 4.52 0 0 0-6.4-6.4l-2 2M14 10.2a4.5 4.5 0 0 0-6.4 0l-4 4A4.52 4.52 0 0 0 10 20.6l2-2" />
            </svg>
          </button>
        </div>
      </section>
    </div>
  </div>
</template>
