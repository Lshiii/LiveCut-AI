<script setup lang="ts">
import { computed } from 'vue'
import { DEFERRED_ROUGH_CUT_MAX_CALLS, DEFERRED_ROUGH_CUT_MIN_CALLS, validDeferredRoughCut } from './deferredRoughCut'
import { WAITING_ROUGH_CUT_LIMIT } from './waitingRoughCutBrief'

const props = defineProps<{ disabled?: boolean; submitDisabled?: boolean }>()
const emit = defineEmits<{ submit: [] }>()
const instruction = defineModel<string>('instruction', { required: true })
const budget = defineModel<number | ''>('budget', { required: true })
const canSubmit = computed(() => !props.disabled && !props.submitDisabled
  && validDeferredRoughCut(instruction.value, budget.value))

function submit() {
  if (canSubmit.value) emit('submit')
}
</script>

<template>
  <details class="analysis-rough-cut-setup">
    <summary>分析并预约粗剪</summary>
    <p id="analysis-rough-cut-help" class="help">工作台和执行器保持运行时，分析完成后会按要求生成粗剪方案。回来可核对候选再导出。</p>
    <label class="field-label" for="analysis-rough-cut-instruction">粗剪要求</label>
    <textarea id="analysis-rough-cut-instruction" v-model="instruction" :disabled="disabled" :maxlength="WAITING_ROUGH_CUT_LIMIT"
      rows="3" aria-describedby="analysis-rough-cut-help"
      placeholder="例如：保留关键结论和完整示例，跳过开场，控制在 2 分钟以内。"></textarea>
    <div class="rough-cut-actions">
      <label for="analysis-rough-cut-budget">粗剪文本请求上限</label>
      <input id="analysis-rough-cut-budget" v-model.number="budget" :disabled="disabled" type="number"
        :min="DEFERRED_ROUGH_CUT_MIN_CALLS" :max="DEFERRED_ROUGH_CUT_MAX_CALLS" step="1"
        aria-describedby="analysis-rough-cut-budget-help">
    </div>
    <p id="analysis-rough-cut-budget-help" class="help">限 {{ DEFERRED_ROUGH_CUT_MIN_CALLS }}～{{ DEFERRED_ROUGH_CUT_MAX_CALLS }} 次，含重试。分析和粗剪分别计数。</p>
    <button id="analysis-create-and-reserve-button" type="button" class="primary"
      :disabled="!canSubmit" @click="submit">创建分析并预约粗剪</button>
  </details>
</template>

<style scoped>
.analysis-rough-cut-setup { margin:10px 0; padding:10px 12px; border:1px solid var(--workspace-border); border-radius:7px; }
summary { min-height:28px; font-weight:650; cursor:pointer; }
.help { margin:6px 0 8px; }
textarea { box-sizing:border-box; width:100%; min-width:0; min-height:84px; padding:8px; border:1px solid var(--workspace-control-border); border-radius:6px; background:var(--studio-raised); color:var(--workspace-text); resize:vertical; }
.rough-cut-actions { display:flex; flex-wrap:wrap; align-items:center; gap:6px 10px; margin-top:8px; }
.rough-cut-actions input { width:5em; min-height:36px; padding:4px 8px; border:1px solid var(--workspace-control-border); border-radius:6px; background:var(--studio-raised); color:var(--workspace-text); }
button { max-width:100%; min-height:36px; }
</style>
