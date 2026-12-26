<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import { DEFERRED_ROUGH_CUT_MAX_CALLS, DEFERRED_ROUGH_CUT_MIN_CALLS, validDeferredRoughCut } from './deferredRoughCut'
import { WAITING_ROUGH_CUT_LIMIT } from './waitingRoughCutBrief'

const props = defineProps<{
  disabled?: boolean
  submitDisabled?: boolean
  quick: boolean
  checking?: boolean
  chapterBudget: number
  source: 'asr' | 'local' | 'srt'
  sampleBrief?: string
  needsSubtitle: boolean
  split: boolean
  submitting: boolean
}>()
const emit = defineEmits<{ submit: []; subtitle: [] }>()
const instruction = defineModel<string>('instruction', { required: true })
const budget = defineModel<number | ''>('budget', { required: true })
const input = ref<HTMLTextAreaElement | null>(null)
const examples = [
  { title: '教程', text: '剪一条入门教程，成片不超过 90 秒。先说解决什么问题，再保留一个完整的操作示例和结果。跳过开场和重复演示。' },
  { title: '访谈', text: '保留一个有争议的问题、嘉宾的回答和支撑观点的例子。跳过寒暄和广告，成片不超过 2 分钟。' },
  { title: '直播', text: '剪一条商品介绍，成片不超过 60 秒。保留商品名称、适用人群和实际使用方法，去掉闲聊和重复报价。' },
]
const validBudget = computed(() => validDeferredRoughCut('x', budget.value))
const canSubmit = computed(() => !props.disabled && !props.submitDisabled && validDeferredRoughCut(instruction.value, budget.value))
function fill(text: string) {
  if (instruction.value.trim() || props.disabled) return
  instruction.value = text
  void nextTick(() => input.value?.focus())
}
</script>

<template>
  <section class="analysis-rough-cut-setup" aria-labelledby="brief-title">
    <div class="brief-heading">
      <label id="brief-title" for="analysis-rough-cut-instruction">想剪一条什么视频？</label>
      <span>{{ instruction.length }} / {{ WAITING_ROUGH_CUT_LIMIT }}</span>
    </div>
    <div class="brief-input">
      <textarea id="analysis-rough-cut-instruction" ref="input" v-model="instruction" :disabled="disabled"
        :maxlength="WAITING_ROUGH_CUT_LIMIT" rows="4" aria-describedby="analysis-rough-cut-help"
        placeholder="保留哪些内容，跳过什么，想剪多长？&#10;例如，讲清方法和一个完整示例，跳过开场，90 秒以内。"></textarea>
      <div v-if="!instruction.trim() && sampleBrief" class="brief-examples">
        <button id="analysis-sample-brief" type="button" :disabled="disabled" @click="fill(sampleBrief)">用样片要求试跑</button>
        <span>填入要求，核对后再提交</span>
      </div>
      <div v-else-if="!instruction.trim()" class="brief-examples">
        <span>试填要求</span>
        <button v-for="example in examples" :key="example.title" type="button" :disabled="disabled" @click="fill(example.text)">{{ example.title }}</button>
      </div>
    </div>
    <div class="cut-limit">
      <div v-if="checking" role="status"><strong>正在检查可用的剪辑方式…</strong></div>
      <div v-else><strong>{{ quick ? '快速粗剪' : '先分析章节，再粗剪' }}</strong>
        <span v-if="quick">按全片原句找片段，跳过章节生成</span>
        <span v-else>分析另计最多 {{ chapterBudget }} 次文本请求</span>
      </div>
      <details>
        <summary>粗剪上限 {{ validBudget ? budget + ' 次' : '待设置' }}</summary>
        <div class="budget-popover">
          <label for="analysis-rough-cut-budget">粗剪文本请求上限</label>
          <input id="analysis-rough-cut-budget" v-model.number="budget" :disabled="disabled" type="number"
            :min="DEFERRED_ROUGH_CUT_MIN_CALLS" :max="DEFERRED_ROUGH_CUT_MAX_CALLS" step="1" :aria-invalid="!validBudget"
            aria-describedby="analysis-rough-cut-budget-help">
          <p id="analysis-rough-cut-budget-help">限 {{ DEFERRED_ROUGH_CUT_MIN_CALLS }}～{{ DEFERRED_ROUGH_CUT_MAX_CALLS }} 次，含重试。关闭设置后保留本次修改。</p>
        </div>
      </details>
    </div>
    <p v-if="!validBudget" class="limit-alert" role="alert">请填写 {{ DEFERRED_ROUGH_CUT_MIN_CALLS }}～{{ DEFERRED_ROUGH_CUT_MAX_CALLS }} 之间的整数。</p>
    <button v-if="needsSubtitle" class="primary cut-go" type="button" :disabled="disabled" @click="emit('subtitle')">先选择配套字幕</button>
    <button v-else id="analysis-create-and-reserve-button" type="button" class="primary cut-go" :disabled="!canSubmit" @click="canSubmit && emit('submit')">
      <svg v-if="!submitting" viewBox="0 0 20 20" aria-hidden="true"><path d="M4 4.5a1 1 0 0 1 1.5-.86l10 5.5a1 1 0 0 1 0 1.72l-10 5.5A1 1 0 0 1 4 15.5z"/></svg>
      {{ submitting ? '正在提交…' : '生成粗剪草稿' }}
    </button>
    <p id="analysis-rough-cut-help" class="brief-help">
      {{ source === 'srt' ? '使用配套字幕，跳过转写' : source === 'local' ? '本地 Whisper 转写' : split ? '云端分段转写，最多提交 10 次' : '云端整段转写，最多提交 1 次' }}。可先连播，确认后导出。
    </p>
  </section>
</template>

<style scoped>
.analysis-rough-cut-setup { display:grid; gap:11px; margin-bottom:12px; }
.brief-heading,.brief-examples,.cut-limit,.budget-popover { display:flex; align-items:center; gap:8px; }
.brief-heading,.cut-limit { justify-content:space-between; }
.brief-heading label { font-weight:620; font-size:14px; }
.brief-heading span,.brief-examples span,.cut-limit span,.brief-help,.budget-popover p { font-size:12px; color:var(--workspace-muted); line-height:1.6; }
.brief-heading span { font-variant-numeric:tabular-nums; }
.brief-input { padding:11px 12px; display:flex; flex-direction:column; background:var(--studio-well); border:1px solid var(--workspace-control-border); border-radius:8px; }
.brief-input:focus-within { border-color:var(--workspace-accent); box-shadow:0 0 0 2px var(--workspace-accent-soft); }
textarea { box-sizing:border-box; width:100%; min-height:83px; display:block; padding:0; resize:vertical; color:inherit; font:inherit; font-size:14px; line-height:1.55; border:0; background:transparent; }
textarea:focus { outline:none; }
textarea::placeholder { color:var(--workspace-muted); }
.brief-examples { flex-wrap:wrap; gap:6px; padding-top:6px; }
.brief-examples span { margin-right:3px; }
.brief-examples button { min-height:27px; color:var(--workspace-text); border:1px solid var(--workspace-border); border-radius:5px; padding:3px 10px; background:var(--studio-raised); font-size:12px; }
.brief-examples button:hover { border-color:var(--workspace-accent); color:var(--workspace-accent); }
.cut-limit { position:relative; gap:6px; flex-wrap:wrap; font-size:13px; }
.cut-limit span { display:block; }
.cut-limit summary { font-size:12px; color:var(--workspace-accent); cursor:pointer; padding:5px 0; }
.budget-popover { position:absolute; right:0; top:100%; z-index:3; background:var(--studio-raised); border:1px solid var(--workspace-control-border); border-radius:8px; padding:12px; flex-wrap:wrap; max-width:265px; box-shadow:0 8px 18px #0004; }
.budget-popover input { width:5em; min-height:32px; }
.budget-popover p,.brief-help,.limit-alert { margin:0; }
.limit-alert { font-size:12px; color:var(--studio-warning); }
.cut-go { width:100%; min-height:40px; display:flex; align-items:center; justify-content:center; gap:6px; font-weight:650; font-size:14px; }
.cut-go svg { width:16px; height:16px; fill:currentColor; }
.brief-help { margin-top:-4px; text-align:center; }
</style>
