<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import './local-draft-panel.css'

type DraftFeedback = 'saved' | 'invalid' | 'tooLarge' | 'mismatch' | 'durationMismatch' | 'restored'
  | 'readFailed' | 'saveFailed' | 'hashFailed' | 'changed' | 'canceled'
interface PendingDraft {
  filename: string
  expectedVideo: string
  rangeCount: number
  cueCount: number
  hasSubtitles: boolean
}
interface DraftProgress { action: 'save' | 'restore'; percent: number }
const props = defineProps<{
  locale: 'zh-CN' | 'en'
  canSave: boolean
  ready: boolean
  replacing: boolean
  reading: boolean
  pending: PendingDraft | null
  progress: DraftProgress | null
  feedback: DraftFeedback | null
}>()
const emit = defineEmits<{
  save: []
  open: [file: File]
  restore: []
  dismiss: []
  cancel: []
}>()
const labels = {
  'zh-CN': {
    title: '剪辑草稿',
    hint: '草稿包含选段和已载入的字幕文本。请同时保留原 MP4。',
    download: '下载草稿', open: '打开草稿',
    apply: '恢复草稿', replace: '替换当前选段',
    dismiss: '关闭草稿', cancel: '取消草稿操作',
    source: (file: string) => `原片 ${file}`,
    summary: (ranges: number, cues: number) => `${ranges} 个手动区间 · ${cues} 条保留字幕`,
    captions: '包含字幕文本',
    needSource: '请选择原 MP4，再恢复这份草稿。',
    verify: '恢复前会核对当前选择的 MP4。',
    verifyReplace: '核对原 MP4 后，草稿会替换当前选段和字幕。',
    reading: '正在读取草稿…', saving: '正在计算原片指纹…', restoring: '正在核对原片指纹…',
    progress: '草稿进度',
    messages: {
      saved: '已发起草稿下载。',
      invalid: '无法识别这份草稿，请选择从本页下载的草稿文件。',
      tooLarge: '草稿文件超过可读取大小。',
      mismatch: '当前 MP4 与草稿的原片不一致。请选择原 MP4 后重试。',
      durationMismatch: '部分选段超出当前浏览器读取的原片时长。请使用创建草稿时的浏览器。',
      restored: '草稿已恢复。',
      readFailed: '无法读取草稿，请重新选择文件。',
      saveFailed: '无法生成草稿文件，请重试。',
      hashFailed: '无法读取原片以核对文件。请选择同一个 MP4 后重试。',
      changed: '原片或剪辑已更改，请重新进行草稿操作。',
      canceled: '已取消草稿操作。',
    },
  },
  en: {
    title: 'Edit draft',
    hint: 'The draft includes your cuts and any loaded subtitle text. Keep the original MP4 with it.',
    download: 'Download draft', open: 'Open draft',
    apply: 'Apply draft', replace: 'Replace current cuts',
    dismiss: 'Dismiss draft', cancel: 'Cancel draft action',
    source: (file: string) => `Source video ${file}`,
    summary: (ranges: number, cues: number) => `${ranges} manual ${ranges === 1 ? 'range' : 'ranges'} · ${cues} kept ${cues === 1 ? 'subtitle' : 'subtitles'}`,
    captions: 'Includes subtitle text',
    needSource: 'Choose the original MP4 to apply this draft.',
    verify: 'The selected MP4 will be verified before applying the draft.',
    verifyReplace: 'Applying this draft verifies the MP4 and replaces the current cuts and subtitles.',
    reading: 'Reading draft…', saving: 'Checking the source file…', restoring: 'Verifying the original MP4…',
    progress: 'Draft progress',
    messages: {
      saved: 'Draft download requested.',
      invalid: 'This draft could not be recognized. Choose a draft downloaded from this editor.',
      tooLarge: 'The draft file is too large to open.',
      mismatch: 'This MP4 is different from the draft’s source. Choose the original MP4 and try again.',
      durationMismatch: 'Some cuts fall outside the duration this browser reports. Try the browser that created the draft.',
      restored: 'Draft restored.',
      readFailed: 'The draft could not be read. Choose the file again.',
      saveFailed: 'The draft file could not be created. Try again.',
      hashFailed: 'The original MP4 could not be checked. Choose the same file and try again.',
      changed: 'The source or edit changed. Try the draft action again.',
      canceled: 'Draft action canceled.',
    },
  },
}
const t = computed(() => labels[props.locale])
const busy = computed(() => props.reading || props.progress !== null)
const feedbackError = computed(() => props.feedback !== null
  && !['saved', 'restored', 'changed', 'canceled'].includes(props.feedback))
const message = computed(() => props.feedback ? t.value.messages[props.feedback] : '')
const progressLabel = computed(() => props.progress?.action === 'save' ? t.value.saving : t.value.restoring)
const input = ref<HTMLInputElement | null>(null)
const download = ref<HTMLButtonElement | null>(null)
const apply = ref<HTMLButtonElement | null>(null)
const cancel = ref<HTMLButtonElement | null>(null)

function openFile(event: Event) {
  const field = event.currentTarget as HTMLInputElement
  const file = field.files?.item(0)
  field.value = ''
  if (file && !busy.value) emit('open', file)
}
function saveDraft() {
  if (props.canSave && !busy.value) emit('save')
}
function applyDraft() {
  if (props.ready && props.pending && !busy.value) emit('restore')
}
function dismissDraft() {
  if (busy.value) return
  emit('dismiss')
  void nextTick(() => input.value?.focus())
}
watch(() => props.progress?.action, (action, previous) => {
  if (action || !previous || document.activeElement !== cancel.value) return
  void nextTick(() => {
    const target = previous === 'save' ? download.value : apply.value
    const focusTarget = target && !target.disabled ? target : input.value
    focusTarget?.focus()
  })
})
</script>

<template>
  <section class="preview-panel local-draft-panel" aria-labelledby="local-draft-heading">
    <div class="local-draft-toolbar">
      <div class="local-draft-copy">
        <h2 id="local-draft-heading">{{ t.title }}</h2>
        <p id="local-draft-hint">{{ t.hint }}</p>
      </div>
      <div class="local-draft-actions">
        <button ref="download" class="preview-button" type="button" :disabled="!canSave"
          :aria-disabled="busy || undefined" aria-describedby="local-draft-hint" @click="saveDraft">{{ t.download }}</button>
        <div class="local-picker">
          <label class="preview-button" for="local-draft-file">{{ t.open }}</label>
          <input id="local-draft-file" ref="input" type="file" class="local-file-input" accept=".json,application/json"
            :disabled="busy" aria-describedby="local-draft-hint" @change="openFile">
        </div>
        <button v-if="progress" ref="cancel" class="preview-button" type="button" @click="emit('cancel')">{{ t.cancel }}</button>
      </div>
    </div>

    <div v-if="pending" class="local-draft-pending">
      <div class="local-draft-copy">
        <h3>{{ pending.filename }}</h3>
        <p>{{ t.source(pending.expectedVideo) }}</p>
        <p class="local-draft-totals">{{ t.summary(pending.rangeCount, pending.cueCount) }}<span v-if="pending.hasSubtitles"> · {{ t.captions }}</span></p>
        <p id="local-draft-apply-hint">{{ !ready ? t.needSource : replacing ? t.verifyReplace : t.verify }}</p>
      </div>
      <div class="local-draft-actions">
        <button ref="apply" class="preview-button preview-primary" type="button" :disabled="!ready" :aria-disabled="busy || undefined"
          aria-describedby="local-draft-apply-hint" @click="applyDraft">{{ replacing ? t.replace : t.apply }}</button>
        <button class="preview-button" type="button" :disabled="busy" @click="dismissDraft">{{ t.dismiss }}</button>
      </div>
    </div>

    <div v-if="progress" class="local-draft-progress">
      <p role="status">{{ progressLabel }}</p>
      <progress max="100" :value="progress.percent" :aria-label="t.progress"></progress><span aria-hidden="true">{{ progress.percent }}%</span>
    </div>
    <p v-else-if="reading" class="local-draft-status" role="status">{{ t.reading }}</p>
    <p v-else-if="feedbackError" class="local-draft-status local-draft-error" role="alert">{{ message }}</p>
    <p v-else class="local-draft-status" :class="{ 'preview-screen-reader': !message }" role="status">{{ message }}</p>
  </section>
</template>
