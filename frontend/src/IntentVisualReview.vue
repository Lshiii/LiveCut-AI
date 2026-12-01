<script setup lang="ts">
import { computed, ref } from 'vue'
import { clipVisualFrameUrl, type IntentVisualComparison, type IntentVisualReview } from './intentVisualReview'
import { topicTime } from './topics'

const props = defineProps<{ review: IntentVisualReview; comparison?: IntentVisualComparison; requestId: string; active: boolean }>()
const emit = defineEmits<{ locate: [sourceMs: number] }>()
const failedImages = ref<Set<string>>(new Set())
const labels = {
  SKIPPED: '本次未触发',
  SUPPORTED: '画面问题有截图支持',
  MISMATCH: '抽样画面与核验问题不符',
  INSUFFICIENT: '抽样证据不足',
  UNAVAILABLE: '本次未能核验',
}
const groups = computed(() => {
  if (props.comparison) return [
    { key: 'PRIMARY', label: '首选候选', observation: props.comparison.primary },
    { key: 'ALTERNATIVE', label: '备选候选', observation: props.comparison.alternative },
  ]
  return props.review.status === 'SKIPPED' ? [] : [{ key: 'single', label: '', observation: props.review }]
})
const frameCount = computed(() => groups.value.reduce((count, group) => count + group.observation.frames.length, 0))
function markImageFailed(id: string) {
  failedImages.value = new Set(failedImages.value).add(id)
}
</script>

<template>
  <section class="intent-visual-review" aria-label="初稿画面核验">
    <h4>画面核验 <span v-if="comparison">初稿 · 两个候选对照</span><span v-else :data-verdict="review.status">初稿 · {{ labels[review.status] }}</span></h4>
    <p v-if="review.status === 'SKIPPED'">本次未发起视觉模型请求。</p>
    <template v-else>
      <p class="visual-check-question">核验问题 · {{ review.question }}</p>
      <div :class="{ 'intent-visual-comparison': comparison }">
        <div v-for="group in groups" :key="group.key" class="intent-visual-observation"
          :class="{ 'visual-check-priority': comparison?.selected === group.key }">
          <h5 v-if="comparison">{{ group.label }} <small v-if="comparison.selected === group.key">优先核对结果</small></h5>
          <small v-if="comparison" :data-verdict="group.observation.status">{{ labels[group.observation.status] }}</small>
          <p>{{ group.observation.summary }}</p>
          <small>原片核验区间 {{ topicTime(group.observation.candidate.start_ms) }} → {{ topicTime(group.observation.candidate.end_ms) }}</small>
          <ul v-if="group.observation.frames.length" class="intent-visual-frames">
            <li v-for="frame in group.observation.frames" :key="frame.frame_id">
              <button type="button" class="text-button" :disabled="!active"
                :aria-label="`回看画面 ${topicTime(frame.timestamp_ms)}`" @click="emit('locate', frame.timestamp_ms)">
                <img v-if="!failedImages.has(frame.frame_id)" :src="clipVisualFrameUrl(props.requestId, frame.frame_id)"
                  alt="" loading="lazy" decoding="async" @error="markImageFailed(frame.frame_id)">
                <small v-else>截图暂不可用</small>
                <span>{{ topicTime(frame.timestamp_ms) }}</span>
              </button>
            </li>
          </ul>
        </div>
      </div>
      <small v-if="frameCount">本次视觉核验使用了 {{ frameCount }} 张原片截图，集中在一次模型请求中。点击截图可定位原片。成片保留区间以剪辑方案为准。</small>
    </template>
  </section>
</template>

<style scoped>
.intent-visual-review { min-width:0; padding:12px; margin:12px 0; border:1px solid var(--workspace-border); border-radius:8px; background:var(--studio-raised); overflow-wrap:anywhere; }
.intent-visual-review h4 { display:flex; flex-wrap:wrap; gap:6px 10px; margin:0 0 6px; font-size:14px; }
.intent-visual-review h4 span { color:var(--workspace-muted); font-size:12px; }
.intent-visual-review [data-verdict="MISMATCH"] { color:var(--studio-warning); }
.intent-visual-review p { margin:4px 0; font-size:13px; white-space:pre-wrap; }
.intent-visual-review small { color:var(--workspace-muted); }
.visual-check-question { font-weight:600; }
.intent-visual-comparison { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(240px,100%),1fr)); gap:8px; margin:8px 0; }
.intent-visual-comparison .intent-visual-observation { min-width:0; padding:8px; border:1px solid var(--workspace-border); border-radius:6px; }
.intent-visual-comparison .visual-check-priority { border-color:var(--workspace-accent); }
.intent-visual-observation h5 { display:flex; flex-wrap:wrap; align-items:baseline; gap:4px 8px; margin:0; font-size:13px; }
.intent-visual-observation h5 small { font-weight:500; }
.intent-visual-frames { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(90px,100%),1fr)); gap:8px; padding:0; margin:8px 0; list-style:none; }
.intent-visual-frames button { display:grid; gap:4px; width:100%; min-height:36px; justify-items:center; overflow:hidden; }
.intent-visual-frames img { width:100%; height:clamp(54px,10vw,132px); object-fit:contain; background:var(--studio-well); border-radius:4px; }
.intent-visual-frames button:focus-visible { outline:2px solid var(--workspace-accent); outline-offset:2px; }
</style>
