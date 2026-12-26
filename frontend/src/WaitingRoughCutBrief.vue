<script setup lang="ts">
import { computed, ref } from 'vue'
import { BrowserDraftStore, type DraftAssessment } from './browserDrafts'
import DraftBackupPanel from './DraftBackupPanel.vue'
import { DEFERRED_ROUGH_CUT_MIN_CALLS, DEFERRED_ROUGH_CUT_MAX_CALLS } from './deferredRoughCut'
import { useDeferredRoughCut } from './useDeferredRoughCut'
import { latestWaitingRoughCutBrief, WAITING_ROUGH_CUT_LIMIT, waitingRoughCutText,
  type WaitingRoughCutBrief, type WaitingRoughCutSource } from './waitingRoughCutBrief'

const props = defineProps<{ source: WaitingRoughCutSource; status: string; blocked: boolean; active?: boolean; online?: boolean }>()
const emit = defineEmits<{ continue: [brief: WaitingRoughCutBrief]; openScheduled: [clipRequestId: string] }>()
const store = new BrowserDraftStore(() => localStorage)
const instruction = ref(latestWaitingRoughCutBrief(store, props.source))
const edited = ref(false), draftExpanded = ref(false)
const maxTextCalls = ref<number | ''>(DEFERRED_ROUGH_CUT_MIN_CALLS)
const enabled = () => props.active !== false && props.online !== false
const { request, pending, unavailable, error, checking, reconcile, arm, cancel, refresh } = useDeferredRoughCut(props.source, enabled)
const waiting = computed(() => props.status === 'QUEUED' || props.status === 'RUNNING')
const ready = computed(() => props.status === 'REVIEW_READY')
const brief = computed<WaitingRoughCutBrief>(() => ({
  version: 1, ...props.source, instruction: instruction.value.trim() ? instruction.value : '',
}))
const showDraft = computed(() => waiting.value || !!instruction.value || edited.value)
const reservationActive = computed(() => request.value?.status === 'WAITING' || request.value?.status === 'SUBMITTED')
const reserveVisible = computed(() => waiting.value && !unavailable.value && !reconcile.value
  && (!request.value || request.value.status === 'CANCELLED'))
const inputsValid = computed(() => typeof maxTextCalls.value === 'number' && Number.isInteger(maxTextCalls.value)
  && maxTextCalls.value >= DEFERRED_ROUGH_CUT_MIN_CALLS && maxTextCalls.value <= DEFERRED_ROUGH_CUT_MAX_CALLS)
const actionsEnabled = computed(() => enabled() && !props.blocked && !pending.value)
const canArm = computed(() => reserveVisible.value && actionsEnabled.value && !checking.value && inputsValid.value
  && !!waitingRoughCutText(brief.value, props.source))
const canCancel = computed(() => request.value?.status === 'WAITING' && props.status !== 'CANCELLED' && actionsEnabled.value)
const manualAvailable = computed(() => !reservationActive.value && !reconcile.value && !pending.value)
const canContinue = computed(() => manualAvailable.value && (!checking.value || !enabled()) && ready.value
  && !props.blocked && !!waitingRoughCutText(brief.value, props.source))
const scheduledClipId = computed(() => request.value?.status === 'SUBMITTED' && !reconcile.value ? request.value.clip_request_id : null)
const awaitingScheduledClip = computed(() => request.value?.status === 'WAITING' || reconcile.value)
const waitingReservation = computed(() => request.value?.status === 'WAITING'
  && !pending.value && !reconcile.value && !unavailable.value && !error.value ? request.value : null)
const reservationMessage = computed(() => {
  switch (request.value?.status) {
    case 'WAITING':
      if (props.status === 'CANCELLED') return '分析已取消，正在核对预约状态。'
      if (props.status === 'FAILED') return '预约已保存。若可重试同一次分析，成功后会开始粗剪。'
      if (ready.value) return '分析已完成，等待创建粗剪请求。'
      return '预约已保存。素材准备好后会自动开始粗剪。可以关闭网页，请保持工作台服务和执行器运行。'
    case 'SUBMITTED': return '粗剪请求已创建。可前往按需剪辑查看进度和候选。'
    case 'CANCELLED': return '粗剪预约已取消。'
    case 'FAILED': return '预约未能创建粗剪请求。分析完成后可带入暂存的要求手动提交。'
    default: return ''
  }
})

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
function reserveRoughCut() {
  if (canArm.value && typeof maxTextCalls.value === 'number') void arm(brief.value.instruction.trim(), maxTextCalls.value)
}
function reconcileReservation() {
  if (actionsEnabled.value && reconcile.value) void arm()
}
function cancelReservation() {
  if (canCancel.value) void cancel()
}
function openScheduled() {
  const id = scheduledClipId.value
  if (id && ready.value && actionsEnabled.value) emit('openScheduled', id)
}
const reservationId = computed(() => reconcile.value || error.value ? null : request.value?.id)
defineExpose({ reservationId, editing: edited, canContinue, continueRoughCut, scheduledClipId, awaitingScheduledClip, openScheduled, waitingReservation })
</script>

<template>
  <section v-if="showDraft || request || reconcile || error" class="waiting-rough-cut-brief" aria-labelledby="waiting-rough-cut-label">
    <h3 id="waiting-rough-cut-label">{{ reservationActive ? '本次粗剪' : waiting ? '先写粗剪要求' : '粗剪要求' }}</h3>
    <div v-if="request || reconcile" class="deferred-reservation">
      <p v-if="pending" role="status">正在处理粗剪预约…</p>
      <p v-else-if="reconcile" role="status">预约结果待核对。重试将使用原要求和调用上限。</p>
      <p v-else role="status">{{ reservationMessage }}</p>
      <details v-if="request && !reconcile">
        <summary>查看预约要求 · 最多 {{ request.max_text_calls }} 次文本模型调用</summary>
        <p class="deferred-saved-instruction">{{ request.instruction }}</p>
      </details>
      <div v-if="reconcile || reservationActive" class="deferred-actions">
        <button v-if="reconcile" type="button" class="secondary" :disabled="!actionsEnabled" @click="reconcileReservation">重试原预约</button>
        <button v-else-if="request?.status === 'WAITING'" type="button" class="secondary" :disabled="!canCancel" @click="cancelReservation">取消预约</button>
        <button v-else type="button" class="primary" :disabled="!ready || !actionsEnabled" @click="openScheduled">查看粗剪请求</button>
      </div>
    </div>
    <div v-if="error" class="deferred-error">
      <p role="status">{{ error }}</p>
      <button v-if="!reconcile" type="button" class="text-button" :disabled="!actionsEnabled || checking" @click="refresh">刷新预约状态</button>
    </div>
    <button v-if="showDraft && reservationActive && !edited" class="text-button" type="button"
      :aria-expanded="draftExpanded" @click="draftExpanded = !draftExpanded">{{ draftExpanded ? '收起本机草稿' : '另写一份本机草稿' }}</button>
    <template v-if="showDraft && (!reservationActive || draftExpanded || edited)">
      <label for="waiting-rough-cut-brief" class="draft-label">本机草稿</label>
      <p id="waiting-rough-cut-help" class="help">
        {{ reservationActive ? '可继续编辑草稿，已预约的要求和次数上限保持不变。'
          : waiting ? '可以先写要保留的内容、取舍和时长。草稿会暂存在当前浏览器。'
            : ready ? '分析已完成。带入剪辑页后可继续修改，再生成方案。'
              : '当前任务还没有可用的分析结果。可以复制这份要求，或在同一任务恢复后继续。' }}
      </p>
      <textarea id="waiting-rough-cut-brief" v-model="instruction" :maxlength="WAITING_ROUGH_CUT_LIMIT" rows="3"
        :disabled="pending" aria-describedby="waiting-rough-cut-help"
        placeholder="例如：保留关键结论和完整示例，跳过开场，不超过 2 分钟。" @input="edited = true"></textarea>
      <div class="waiting-rough-cut-actions">
        <button v-if="manualAvailable && ready" id="waiting-rough-cut-continue" type="button" class="primary"
          :disabled="!canContinue" @click="continueRoughCut">带入整片粗剪</button>
        <span class="help">{{ instruction.length }} / {{ WAITING_ROUGH_CUT_LIMIT }} 字符</span>
      </div>
      <div v-if="reserveVisible" class="deferred-reservation">
        <p class="help">预约后，服务端会在分析完成时按当前要求生成整片粗剪方案，供你核对。</p>
        <div class="deferred-actions">
          <label for="deferred-rough-cut-budget">文本模型调用上限
            <input id="deferred-rough-cut-budget" v-model.number="maxTextCalls" type="number" :min="DEFERRED_ROUGH_CUT_MIN_CALLS"
              :max="DEFERRED_ROUGH_CUT_MAX_CALLS" step="1" aria-describedby="deferred-budget-help" :aria-invalid="!inputsValid" :disabled="pending">
          </label>
          <button id="deferred-rough-cut-arm" type="button" class="primary" :disabled="!canArm" @click="reserveRoughCut">分析完成后自动粗剪</button>
        </div>
        <p id="deferred-budget-help" class="help" :class="{ 'invalid-budget': !inputsValid }">
          {{ DEFERRED_ROUGH_CUT_MIN_CALLS }}–{{ DEFERRED_ROUGH_CUT_MAX_CALLS }} 次，含重试。
        </p>
      </div>
      <DraftBackupPanel kind="rough-cut-brief" :document-id="source.jobId" :value="edited ? brief : null"
        :blocked="blocked || pending" :assess="assess" @restore="restore" />
    </template>
  </section>
</template>

<style scoped>
.waiting-rough-cut-brief { display:grid; gap:8px; margin:14px 0; padding:12px; border:1px solid var(--workspace-border); border-radius:8px; }
h3 { font-size:14px; font-weight:650; }
.draft-label { font-weight:600; }
.help { margin:0; }
textarea { width:100%; min-width:0; min-height:84px; padding:8px; border:1px solid var(--workspace-control-border); border-radius:6px; background:var(--studio-raised); color:var(--workspace-text); resize:vertical; }
.waiting-rough-cut-actions { display:flex; align-items:center; flex-wrap:wrap; justify-content:space-between; gap:8px; }
.waiting-rough-cut-actions .help { margin-left:auto; }
.waiting-rough-cut-actions button, .deferred-actions button { min-height:36px; }
.deferred-reservation { display:grid; gap:8px; padding:10px; border:1px solid var(--workspace-border); border-radius:6px; }
.deferred-reservation summary { color:var(--workspace-muted); cursor:pointer; }
.deferred-saved-instruction { margin-top:8px; white-space:pre-wrap; overflow-wrap:anywhere; }
.deferred-actions { display:flex; flex-wrap:wrap; gap:8px 12px; align-items:center; }
.deferred-actions label { display:flex; align-items:center; gap:8px; }
.deferred-actions input { width:5em; min-height:36px; padding:4px 8px; border:1px solid var(--workspace-control-border); border-radius:6px; background:var(--studio-raised); color:var(--workspace-text); }
.invalid-budget,
.deferred-error p { color:var(--studio-warning); }
.waiting-rough-cut-brief :deep(.draft-backup) { max-height:min(230px,45dvh); border:1px solid var(--workspace-border); border-radius:6px; }
</style>
