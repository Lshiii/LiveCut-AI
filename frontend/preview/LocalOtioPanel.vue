<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { topicTime } from '../src/topics'
import './local-otio-panel.css'

type Feedback = 'invalid' | 'tooLarge' | 'readFailed' | 'sourceMismatch' | 'durationMismatch'
  | 'hashFailed' | 'changed' | 'canceled' | 'applied'

const props = defineProps<{
  locale: 'zh-CN' | 'en'
  ready: boolean
  replacing: boolean
  disabled: boolean
  reading: boolean
  pending: {
    filename: string
    sourceName: string
    durationMs: number
    rangeCount: number
    includeAudio: boolean
    verifiesHash: boolean
  } | null
  progress: number | null
  feedback: Feedback | null
}>()
const emit = defineEmits<{ open: [file: File]; apply: []; dismiss: []; cancel: [] }>()

const labels = {
  'zh-CN': {
    title: 'OTIO 时间线', hint: '打开 LiveCut 导出的单原片硬切时间线，选好原片后再应用。',
    open: '打开 OTIO', apply: '应用时间线', replace: '替换时间选段', dismiss: '关闭时间线', cancel: '取消核对',
    source: '原片', rangeCount: '保留区间', editedDuration: '成片时长', audio: '音轨', withAudio: '保留原声', pictureOnly: '仅画面',
    needSource: '请选择这份时间线对应的原片。',
    checkHash: '应用前会核对原片的 SHA-256。',
    checkFilename: '应用前会核对文件名和原片时长。请确认选择的是同一个原片。',
    applyHint: '应用后按时间线设置音轨，保留已导入的字幕和选中的字幕条目。',
    replaceHint: '应用后会替换现有的时间选段并设置音轨，保留已导入的字幕和选中的字幕条目。',
    reading: '正在读取 OTIO 时间线…', verifying: '正在核对原片指纹…', progress: '原片核对进度',
    messages: {
      invalid: '无法读取此时间线格式，请选择 LiveCut 导出的单原片硬切 OTIO。',
      tooLarge: '时间线文件超过可读取大小。',
      readFailed: '未能读取时间线文件，请重新选择。',
      sourceMismatch: '当前视频和时间线记录的原片不符。请选择原片后再应用。',
      durationMismatch: '原片时长不符，或时间线中的区间超出了当前视频。',
      hashFailed: '未能读取原片指纹，请重新选择同一个原片。',
      changed: '原片或选段已更改，请重新应用时间线。',
      canceled: '已取消核对原片。',
      applied: '已应用 OTIO 时间线。',
    },
  },
  en: {
    title: 'OTIO timeline', hint: 'Open a single-source hard-cut timeline exported by LiveCut, then choose the original video.',
    open: 'Open OTIO', apply: 'Apply timeline', replace: 'Replace time ranges', dismiss: 'Dismiss timeline', cancel: 'Cancel verification',
    source: 'Source video', rangeCount: 'Retained ranges', editedDuration: 'Edited duration', audio: 'Audio', withAudio: 'Keep source audio', pictureOnly: 'Picture only',
    needSource: 'Choose the original video for this timeline.',
    checkHash: 'The original video’s SHA-256 is checked before applying the timeline.',
    checkFilename: 'The filename and source duration are checked before applying the timeline. Make sure you choose the original video.',
    applyHint: 'Applying uses the timeline’s audio setting and keeps loaded subtitles and subtitle selections.',
    replaceHint: 'Applying replaces your time ranges, uses the timeline’s audio setting, and keeps loaded subtitles and subtitle selections.',
    reading: 'Reading the OTIO timeline…', verifying: 'Verifying the original video…', progress: 'Source verification progress',
    messages: {
      invalid: 'This timeline format could not be opened. Choose a single-source hard-cut OTIO exported by LiveCut.',
      tooLarge: 'The timeline file is too large to open.',
      readFailed: 'The timeline file could not be read. Choose it again.',
      sourceMismatch: 'The selected video does not match the timeline’s source. Choose the original video and apply again.',
      durationMismatch: 'The source duration does not match or a range falls outside the selected video.',
      hashFailed: 'The original video could not be verified. Choose the same original file again.',
      changed: 'The source or edit changed. Apply the timeline again.',
      canceled: 'Source verification canceled.',
      applied: 'OTIO timeline applied.',
    },
  },
}
const t = computed(() => labels[props.locale])
const verifying = computed(() => props.progress !== null)
const busy = computed(() => props.disabled || props.reading || verifying.value)
const canApply = computed(() => props.ready && !!props.pending && !busy.value)
const message = computed(() => props.feedback ? t.value.messages[props.feedback] : '')
const feedbackError = computed(() => props.feedback !== null && !['changed', 'canceled', 'applied'].includes(props.feedback))
const input = ref<HTMLInputElement | null>(null)
const applyButton = ref<HTMLButtonElement | null>(null)
const cancelButton = ref<HTMLButtonElement | null>(null)

function openFile(event: Event) {
  const field = event.currentTarget as HTMLInputElement
  const file = field.files?.item(0)
  field.value = ''
  if (file && !busy.value) emit('open', file)
}

function applyTimeline() {
  if (!canApply.value) return
  const focused = document.activeElement === applyButton.value
  emit('apply')
  if (focused) void nextTick(() => {
    if (verifying.value) cancelButton.value?.focus()
    else if (!props.pending && !busy.value) input.value?.focus()
  })
}

function dismissTimeline() {
  if (busy.value) return
  emit('dismiss')
  void nextTick(() => { if (!busy.value) input.value?.focus() })
}

function cancelVerification() {
  if (verifying.value) emit('cancel')
}

watch(verifying, active => {
  if (active || document.activeElement !== cancelButton.value) return
  void nextTick(() => {
    if (canApply.value) applyButton.value?.focus()
    else if (!busy.value) input.value?.focus()
  })
})
</script>

<template>
  <section class="preview-panel local-otio-panel" aria-labelledby="local-otio-heading">
    <div class="local-otio-toolbar">
      <div class="local-otio-copy">
        <h2 id="local-otio-heading">{{ t.title }}</h2>
        <p id="local-otio-hint">{{ t.hint }}</p>
      </div>
      <div class="local-picker">
        <label class="preview-button" for="local-otio-file">{{ t.open }}</label>
        <input id="local-otio-file" ref="input" type="file" class="local-file-input" accept=".otio"
          :disabled="busy" aria-describedby="local-otio-hint" @change="openFile">
      </div>
    </div>

    <article v-if="pending" class="local-otio-pending" aria-labelledby="local-otio-name">
      <h3 id="local-otio-name">{{ pending.filename }}</h3>
      <dl class="local-otio-summary">
        <div><dt>{{ t.source }}</dt><dd>{{ pending.sourceName }}</dd></div>
        <div><dt>{{ t.rangeCount }}</dt><dd>{{ pending.rangeCount }}</dd></div>
        <div><dt>{{ t.editedDuration }}</dt><dd>{{ topicTime(pending.durationMs) }}</dd></div>
        <div><dt>{{ t.audio }}</dt><dd>{{ pending.includeAudio ? t.withAudio : t.pictureOnly }}</dd></div>
      </dl>
      <p v-if="!ready">{{ t.needSource }}</p>
      <p id="local-otio-source-check">{{ pending.verifiesHash ? t.checkHash : t.checkFilename }}</p>
      <p id="local-otio-apply-hint">{{ replacing ? t.replaceHint : t.applyHint }}</p>
      <div class="local-otio-actions">
        <button ref="applyButton" class="preview-button preview-primary" type="button" :disabled="!canApply"
          aria-describedby="local-otio-source-check local-otio-apply-hint" @click="applyTimeline">{{ replacing ? t.replace : t.apply }}</button>
        <button class="preview-button" type="button" :disabled="busy" @click="dismissTimeline">{{ t.dismiss }}</button>
      </div>
    </article>

    <div v-if="verifying" class="local-otio-progress">
      <p role="status">{{ t.verifying }}</p>
      <progress max="100" :value="progress ?? 0" :aria-label="t.progress"></progress>
      <span aria-hidden="true">{{ progress }}%</span>
      <button ref="cancelButton" class="preview-button" type="button" @click="cancelVerification">{{ t.cancel }}</button>
    </div>
    <p v-else-if="reading" class="local-otio-status" role="status">{{ t.reading }}</p>
    <p v-else-if="feedbackError" class="local-otio-status local-otio-error" role="alert">{{ message }}</p>
    <p v-else class="local-otio-status" :class="{ 'preview-screen-reader': !message }" role="status">{{ message }}</p>
  </section>
</template>
