<script setup lang="ts">
import { computed, ref } from 'vue'
import { BrowserDraftStore, type DraftAssessment } from './browserDrafts'
import DraftBackupPanel from './DraftBackupPanel.vue'
import { latestWaitingRoughCutBrief, WAITING_ROUGH_CUT_LIMIT, waitingRoughCutText,
  type WaitingRoughCutBrief, type WaitingRoughCutSource } from './waitingRoughCutBrief'

const props = defineProps<{ source: WaitingRoughCutSource; status: string; blocked: boolean }>()
const emit = defineEmits<{ continue: [brief: WaitingRoughCutBrief] }>()
const store = new BrowserDraftStore(() => localStorage)
const instruction = ref(latestWaitingRoughCutBrief(store, props.source))
const edited = ref(false)
const waiting = computed(() => props.status === 'QUEUED' || props.status === 'RUNNING')
const ready = computed(() => props.status === 'REVIEW_READY')
const brief = computed<WaitingRoughCutBrief>(() => ({
  version: 1, ...props.source, instruction: instruction.value.trim() ? instruction.value : '',
}))
const canContinue = computed(() => ready.value && !props.blocked && !!waitingRoughCutText(brief.value, props.source))

function assess(data: unknown): DraftAssessment {
  const text = waitingRoughCutText(data, props.source)
  if (text === null) return { title: '来源不匹配', description: '这份暂存与当前视频或分析不匹配。', compatible: false }
  return { title: text ? '粗剪要求' : '已清空的要求', description: text.slice(0, 100), compatible: true }
}

function restore(data: unknown) {
  const text = waitingRoughCutText(data, props.source)
  if (text === null) return
  instruction.value = text
  edited.value = true
}

function continueRoughCut() {
  if (canContinue.value) emit('continue', brief.value)
}
defineExpose({ canContinue, continueRoughCut })
</script>

<template>
  <section v-if="waiting || instruction || edited" class="waiting-rough-cut-brief" aria-labelledby="waiting-rough-cut-label">
    <label id="waiting-rough-cut-label" for="waiting-rough-cut-brief">先写粗剪要求</label>
    <p id="waiting-rough-cut-help" class="help" role="status">
      {{ waiting ? '分析期间可先写要保留的内容、取舍和时长，要求暂存在当前浏览器。'
        : ready ? '分析已完成。带入剪辑页后可继续修改，再生成方案。'
          : '当前任务还没有可用的分析结果。可以复制这份要求，或在同一任务恢复后继续。' }}
    </p>
    <textarea id="waiting-rough-cut-brief" v-model="instruction" :maxlength="WAITING_ROUGH_CUT_LIMIT" rows="3"
      aria-describedby="waiting-rough-cut-help" placeholder="例如：保留关键结论和完整示例，跳过开场，不超过 2 分钟。"
      @input="edited = true"></textarea>
    <div class="waiting-rough-cut-actions">
      <button id="waiting-rough-cut-continue" type="button" :class="ready ? 'primary' : 'secondary'"
        :disabled="!canContinue" @click="continueRoughCut">带入整片粗剪</button>
      <span class="help">{{ instruction.length }} / {{ WAITING_ROUGH_CUT_LIMIT }} 字符</span>
    </div>
    <DraftBackupPanel kind="rough-cut-brief" :document-id="source.jobId" :value="edited ? brief : null"
      :blocked="blocked" :assess="assess" @restore="restore" />
  </section>
</template>

<style scoped>
.waiting-rough-cut-brief { display:grid; gap:8px; margin:14px 0; padding:12px; border:1px solid var(--workspace-border); border-radius:8px; }
label { font-weight:650; }
.help { margin:0; }
textarea { width:100%; min-width:0; min-height:84px; padding:8px; border:1px solid var(--workspace-control-border); border-radius:6px; background:var(--studio-raised); color:var(--workspace-text); resize:vertical; }
.waiting-rough-cut-actions { display:flex; align-items:center; flex-wrap:wrap; justify-content:space-between; gap:8px; }
.waiting-rough-cut-actions button { min-height:36px; }
.waiting-rough-cut-brief :deep(.draft-backup) { max-height:min(230px,45dvh); border:1px solid var(--workspace-border); border-radius:6px; }
</style>
