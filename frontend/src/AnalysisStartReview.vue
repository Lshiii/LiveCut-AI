<script setup lang="ts">
import { onMounted, ref } from 'vue'
import type { AnalysisStartReview } from './analysisStart'

const props = defineProps<{ review: AnalysisStartReview; busy: boolean }>()
const emit = defineEmits<{ confirm: [review: AnalysisStartReview]; dismiss: [review: AnalysisStartReview] }>()
const back = ref<HTMLButtonElement | null>(null)
onMounted(() => { if (!document.hidden) back.value?.focus() })
</script>

<template>
  <section class="analysis-start-review" aria-labelledby="analysis-start-review-title">
    <div role="alert">
      <h3 id="analysis-start-review-title">请先核对分析配置</h3>
      <ul>
        <li v-for="issue in review.issues" :key="issue.key">{{ issue.label }} · {{ issue.status === 'MISSING' ? '缺少配置' : '配置有误' }}</li>
      </ul>
      <p>这是当前执行器上报的配置状态。继续创建后，任务可能在运行中失败。<template v-if="review.usesAsr && review.issues.some(issue => issue.key !== 'asr')">语音转写可能先开始并产生用量。</template></p>
    </div>
    <div class="analysis-start-actions">
      <button ref="back" type="button" class="secondary" @click="emit('dismiss', props.review)">返回检查</button>
      <button type="button" class="text-button" :disabled="busy" @click="emit('confirm', props.review)">{{ review.operation === 'resume-rough-cut' ? '仍然重新分析并接续粗剪' : review.operation === 'rough-cut' ? '仍然创建并预约粗剪' : '仍然创建任务' }}</button>
    </div>
  </section>
</template>

<style scoped>
.analysis-start-review { margin-top:10px; padding:12px; border:1px solid var(--workspace-border); border-left:3px solid var(--studio-warning); border-radius:7px; background:var(--studio-raised); }
h3 { margin:0; font-size:14px; color:var(--studio-warning); }
ul { margin:6px 0; padding-left:20px; }
p { margin:0; color:var(--workspace-muted); }
.analysis-start-actions { display:flex; flex-wrap:wrap; align-items:center; gap:8px 12px; margin-top:10px; }
.analysis-start-actions button { min-height:36px; }
</style>
