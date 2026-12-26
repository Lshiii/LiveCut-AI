<script setup lang="ts">
import { computed, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { parseTopicTime, topicTime } from '../src/topics'
import { downloadBlob } from '../src/useMp4Export'
import type { LocalCue } from './localCut'
import type { LocalSubtitles } from './localMediaPair'
import { appendSpeech, speechModel, speechSubtitles, speechWindows, type SpeechLanguage } from './speechTranscript'
import { runSpeech } from './localSpeech'
import { useSpeechBackup } from './useSpeechBackup'
import SpeechBackupRow from './SpeechBackupRow.vue'
import './local-speech.css'

const props = defineProps<{
  source: number; file: File; durationMs: number; locale: 'zh-CN' | 'en'; busy: boolean; position: number
  playing: boolean
}>()
const emit = defineEmits<{
  apply: [source: number, file: File, result: LocalSubtitles]
  listen: [source: number, start: number, end: number]
  pause: []
}>()

const copy = {
  'zh-CN': {
    title: '没有字幕？从原声生成', open: '本机转写', close: '收起',
    intro: 'Whisper 在浏览器内运行，不上传视频或音频。生成字幕后就能按主题粗剪。',
    download: '下载 Whisper Base 模型（57 MiB）', pick: '选择模型文件', language: '原声语言',
    setup: '首次使用请从 Hugging Face 下载模型，再选择下载的文件。已有模型可以直接选用。网页会核对文件，模型不会写入草稿。',
    languageAuto: '自动检测', zh: '中文', en: '英语', from: '开始时间', to: '结束时间', here: '从播放位置开始',
    range: '请输入 分:秒 或 时:分:秒，结束时间不能超过原片，每次最多 150 分钟。',
    note: '每段最多 30 秒。CPU 转写可能比播放更久，建议先试转。', needModel: '已找回进度。重新选择同一模型文件，即可继续转写。',
    elapsed: '本轮已用', pause: '暂停回听',
    start: '开始转写', sample: '先试转一段（最多 30 秒）', resume: '继续转写', stop: '停止并保留进度', reset: '重新设置',
    confirm: '重新设置会丢弃本页的转写和校对。已存进度会保留。', discard: '丢弃并重设', cancel: '取消',
    load: '正在核验并加载模型', decode: '正在读取原声', listen: '正在转写', paused: '已停止，可继续', done: '转写完成',
    stats: (n: number, all: number, count: number) => `已完成 ${n} / ${all} 段 · ${count} 条字幕`,
    review: '核对字幕', listenAt: '从原片回听', line: '编辑第', unit: '条字幕', previous: '上一页', next: '下一页',
    risk: '识别可能有误，尤其是数字和专有名词。点击时间回听，直接改字。清空一行可跳过该句。',
    number: '含数字', srt: '下载原片 SRT', partial: '下载已完成部分', apply: '使用这些字幕', applyPartial: '仅使用已完成部分',
    partialHint: '应用后只能检索已转写的部分，并结束本轮转写。下载 SRT 不影响继续转写。',
    busy: '请先完成正在进行的文件操作或导出。', empty: '这段未识别出语音。可调整时间或语言后重试。',
    invalid: '请至少保留一条有效字幕，不要输入时间码行。字幕总量最多 1 MiB、10,000 条。',
    MODEL: '模型文件未通过校验。请使用上方链接下载完整的 ggml-base-q5_1.bin。',
    NO_AUDIO: '未找到音轨。请导入有声视频，或直接打开配套字幕。',
    UNSUPPORTED_AUDIO: '浏览器无法解码这条音轨。请换用支持该格式的桌面浏览器或导入字幕。',
    AUDIO_READ: '读取音频失败。请检查原片后重试。',
    RUNTIME: '无法启动 Whisper。请使用支持 WebAssembly 的桌面浏览器，或改用完整工作台。',
    INFERENCE: '本段转写失败，之前完成的部分已保留。', TIMEOUT: '本段处理超过 5 分钟，已停止。可继续重试。',
    LIMIT: '字幕将超过 10,000 条或 1 MiB。请下载已完成部分，缩短转写范围。', SAVE: '下载失败，请检查浏览器下载设置。',
  },
  en: {
    title: 'Need subtitles?', open: 'Transcribe locally', close: 'Collapse',
    intro: 'Whisper runs in your browser. Your video and audio stay on this device. Use the transcript to cut by topic.',
    download: 'Download Whisper Base (57 MiB)', pick: 'Choose model file', language: 'Spoken language',
    setup: 'Download the model from Hugging Face once, then choose the downloaded file. The editor verifies it and keeps it out of your drafts.',
    languageAuto: 'Auto-detect', zh: 'Chinese', en: 'English', from: 'Start time', to: 'End time', here: 'Start at playhead',
    range: 'Enter mm:ss or hh:mm:ss within the video. Select up to 150 minutes at a time.',
    note: 'Chunks last up to 30 seconds. CPU transcription may take longer than playback. Try a sample first.',
    needModel: 'Progress restored. Choose the same model file again to resume.',
    elapsed: 'Elapsed', pause: 'Pause playback',
    start: 'Start transcription', sample: 'Try up to 30 seconds', resume: 'Continue', stop: 'Stop and keep progress', reset: 'Change settings',
    confirm: 'Discard this session’s transcript and corrections? Saved progress stays in this browser.', discard: 'Discard and reset', cancel: 'Cancel',
    load: 'Verifying and loading model', decode: 'Reading audio', listen: 'Transcribing', paused: 'Stopped, ready to resume', done: 'Transcription complete',
    stats: (n: number, all: number, count: number) => `${n} / ${all} chunks done · ${count} subtitles`,
    review: 'Check the transcript', listenAt: 'Listen from', line: 'Edit subtitle ', unit: '', previous: 'Previous', next: 'Next',
    risk: 'Check numbers and names carefully. Select a time to listen, edit the words or clear a line to omit it.',
    number: 'Number', srt: 'Download source SRT', partial: 'Download partial SRT', apply: 'Use these subtitles', applyPartial: 'Use completed part only',
    partialHint: 'Applying now ends this transcription. Only finished lines will be searchable. Download the SRT to keep a copy without ending the run.',
    busy: 'Finish the current file operation or export first.', empty: 'No speech recognized. Check the range or language and retry.',
    invalid: 'Keep at least one valid line and avoid timecode rows. Subtitles must fit 1 MiB and 10,000 cues.',
    MODEL: 'The file did not pass verification. Use the link above to download the full ggml-base-q5_1.bin.',
    NO_AUDIO: 'No audio track found. Choose a video with sound or import subtitles.',
    UNSUPPORTED_AUDIO: 'Cannot decode this audio. Try a supported desktop browser or import subtitles.',
    AUDIO_READ: 'Audio could not be read. Check the source file and retry.',
    RUNTIME: 'Whisper could not start. Try a desktop browser with WebAssembly or use the full Workbench.',
    INFERENCE: 'Transcription failed for this chunk. Earlier chunks are still available.',
    TIMEOUT: 'This chunk took over five minutes. Processing stopped. You can retry.',
    LIMIT: 'This would exceed 10,000 subtitles or 1 MiB. Download completed lines and select a shorter range.', SAVE: 'Download failed. Check your browser settings.',
  },
}
const t = computed(() => copy[props.locale])
const expanded = ref(false)
const model = shallowRef<File | null>(null)
const language = ref<SpeechLanguage>(props.locale === 'en' ? 'en' : 'zh')
const from = ref(topicTime(0)), to = ref(topicTime(props.durationMs))
const windows = computed(() => speechWindows({
  startMs: parseTopicTime(from.value) ?? NaN, endMs: parseTopicTime(to.value) ?? NaN,
}, props.durationMs))
const lines = shallowRef<LocalCue[]>([])
const completed = ref(0)
const backup = useSpeechBackup(props.file, props.durationMs, () => ({
  startMs: windows.value[0]?.startMs ?? 0, endMs: windows.value.at(-1)?.endMs ?? 0,
  language: language.value, completed: completed.value, lines: lines.value,
}))
const { state: backupState, checking, percent, saved } = backup
function restore() {
  if (props.busy || running.value || completed.value) return
  const record = backup.restore()
  if (!record) return
  from.value = topicTime(record.startMs)
  to.value = topicTime(record.endMs)
  language.value = record.language
  lines.value = record.lines
  completed.value = record.completed
  page.value = 0
  issue.value = model.value && model.value.size !== speechModel.bytes ? 'MODEL' : null
}
const finished = computed(() => completed.value > 0 && completed.value === windows.value.length)
const controller = shallowRef<AbortController | null>(null)
const running = computed(() => !!controller.value)
const locked = computed(() => running.value || completed.value > 0 || checking.value)
const stage = ref<'load' | 'decode' | 'listen'>('load')
const stopped = ref(false)
const confirming = ref(false)
const issues = ['MODEL', 'NO_AUDIO', 'UNSUPPORTED_AUDIO', 'AUDIO_READ', 'RUNTIME', 'INFERENCE', 'TIMEOUT', 'LIMIT', 'SAVE', 'invalid'] as const
const issue = ref<typeof issues[number] | null>(null)
const page = ref(0)
const size = 8
const lastPage = computed(() => Math.max(0, Math.ceil(lines.value.length / size) - 1))
const shown = computed(() => lines.value.slice(page.value * size, (page.value + 1) * size))
const canStart = computed(() => model.value?.size === speechModel.bytes && windows.value.length > 0 && !running.value
  && !checking.value && !props.busy && !finished.value && !confirming.value && backupState.value !== 'found')
const elapsed = ref(0)
watch(controller, (task, _, cleanup) => {
  if (!task) return
  elapsed.value = 0
  const begin = performance.now()
  const timer = setInterval(() => { elapsed.value = Math.floor((performance.now() - begin) / 1000) }, 1000)
  cleanup(() => clearInterval(timer))
}, { flush: 'sync' })
function pick(event: Event) {
  if (running.value || confirming.value || finished.value) return
  const input = event.currentTarget as HTMLInputElement
  const file = input.files?.item(0)
  if (!file) return
  model.value = file
  issue.value = file.size === speechModel.bytes ? null : 'MODEL'
  stopped.value = false
  input.value = ''
}
function stop() {
  controller.value?.abort()
  controller.value = null
  stopped.value = true
}
watch(() => props.busy, busy => {
  if (busy && running.value) stop()
  if (busy) backup.cancel()
}, { flush: 'sync' })
onBeforeUnmount(stop)
function reset() {
  if (!confirming.value || running.value || checking.value || backupState.value === 'saving') return
  backup.disconnect()
  lines.value = []
  completed.value = page.value = 0
  confirming.value = stopped.value = false
  issue.value = null
}
async function start(sample: boolean) {
  if (!canStart.value || !model.value) return
  const task = new AbortController()
  controller.value = task
  stage.value = 'decode'
  issue.value = null
  stopped.value = false
  const pending = windows.value.slice(completed.value, sample ? completed.value + 1 : undefined)
  try {
    await runSpeech(props.file, model.value, language.value, pending, lines.value.length, task.signal,
      value => { if (controller.value === task) stage.value = value },
      additions => {
        if (controller.value !== task) return
        lines.value = appendSpeech(lines.value, additions, props.durationMs)
        completed.value++
        void backup.save()
      })
  } catch (error) {
    if (task.signal.aborted) return
    const code = error instanceof Error ? error.message : ''
    issue.value = issues.find(key => key === code) ?? 'RUNTIME'
  } finally {
    if (controller.value === task) controller.value = null
  }
}
function correct(cue: LocalCue, event: Event) {
  if (running.value || checking.value || !lines.value.includes(cue)) return
  cue.text = (event.target as HTMLInputElement).value
  lines.value = lines.value.slice()
  void backup.save()
  if (issue.value === 'invalid') issue.value = null
}
function useResult(download: boolean) {
  if (props.busy || running.value || checking.value || (!download && backupState.value === 'saving')
    || !lines.value.length || confirming.value) return
  let result: LocalSubtitles
  try { result = speechSubtitles(lines.value, props.durationMs) }
  catch { issue.value = 'invalid'; return }
  if (download) {
    try { downloadBlob(new Blob([result.text], { type: 'application/x-subrip;charset=utf-8' }), result.filename) }
    catch { issue.value = 'SAVE' }
  } else emit('apply', props.source, props.file, result)
}
</script>

<template>
  <section class="preview-panel local-speech" aria-labelledby="speech-title">
    <header class="speech-row">
      <div><h2 id="speech-title">{{ t.title }}</h2><p>{{ t.intro }}</p></div>
      <button id="speech-open" class="preview-button" :aria-expanded="expanded" aria-controls="speech-body"
        :disabled="running || checking" @click="expanded = !expanded">{{ expanded ? t.close : t.open }}</button>
    </header>
    <div v-if="expanded" id="speech-body">
      <div class="speech-row speech-model">
        <div>
          <a class="preview-link" :href="speechModel.url" target="_blank" rel="noopener noreferrer">{{ t.download }}</a>
          <p>{{ t.setup }}</p>
        </div>
        <div class="local-picker">
          <span class="preview-button" aria-hidden="true">{{ t.pick }}</span>
          <input id="speech-model-file" class="local-file-input" type="file" accept=".bin" :aria-label="t.pick" :disabled="running || finished || confirming" @change="pick">
        </div>
      </div>
      <p v-if="model" class="speech-name">{{ model.name }}</p>
      <div class="speech-fields">
        <label>{{ t.language }}
          <select id="speech-language" v-model="language" :disabled="locked">
            <option value="zh">{{ t.zh }}</option><option value="en">{{ t.en }}</option><option value="auto">{{ t.languageAuto }}</option>
          </select>
        </label>
        <label>{{ t.from }}<input id="speech-from" v-model="from" :disabled="locked" maxlength="24" spellcheck="false"></label>
        <label>{{ t.to }}<input id="speech-to" v-model="to" :disabled="locked" maxlength="24" spellcheck="false"></label>
        <button type="button" class="preview-button" :disabled="locked || position >= durationMs" @click="from = topicTime(position)">{{ t.here }}</button>
      </div>
      <p v-if="!windows.length" class="local-error" role="alert">{{ t.range }}</p>
      <p v-else>{{ t.note }}</p>
      <SpeechBackupRow v-if="!confirming" :locale="locale" :state="backupState" :progress="saved" :percent="percent"
        :busy="busy" :running="running" :completed="completed" @check="backup.check" @restore="restore"
        @remove="backup.remove" @disconnect="backup.disconnect" />
      <p v-if="!model && completed && !finished">{{ t.needModel }}</p>
      <div class="speech-row speech-actions">
        <button v-if="running" id="speech-stop" class="preview-button" @click="stop">{{ t.stop }}</button>
        <template v-else-if="!confirming">
          <button v-if="!finished" id="speech-start" class="preview-button preview-primary" :disabled="!canStart" @click="start(false)">{{ completed ? t.resume : t.start }}</button>
          <button v-if="!completed && windows.length > 1" id="speech-sample" class="preview-button" :disabled="!canStart" @click="start(true)">{{ t.sample }}</button>
          <button v-if="completed" class="preview-button" :disabled="checking || backupState === 'saving'" @click="confirming = true">{{ t.reset }}</button>
        </template>
        <template v-else>
          <strong role="alert">{{ t.confirm }}</strong>
          <button class="preview-button" @click="confirming = false">{{ t.cancel }}</button>
          <button id="speech-discard" class="preview-button" @click="reset">{{ t.discard }}</button>
        </template>
      </div>
      <div id="speech-status" role="status" :data-completed="completed" :data-total="windows.length">
        <template v-if="running || stopped || completed">
          <progress v-if="windows.length" :max="windows.length" :value="completed" :aria-label="t.title"></progress>
          {{ running ? t[stage] : finished ? t.done : t.paused }} · {{ t.stats(completed, windows.length, lines.length) }}
        </template>
      </div>
      <p v-if="running" class="speech-clock">{{ t.elapsed }} {{ topicTime(elapsed * 1000).split('.')[0] }}</p>
      <p v-if="issue" id="speech-error" class="local-error" role="alert">{{ t[issue] }}</p>
      <p v-else-if="finished && !lines.length">{{ t.empty }}</p>
      <p v-if="busy">{{ t.busy }}</p>
      <div v-if="lines.length && !running && !confirming" class="speech-review">
        <div class="speech-row">
          <h3>{{ t.review }}</h3>
          <button v-if="playing" id="speech-pause" class="preview-button" @click="emit('pause')">{{ t.pause }}</button>
          <div v-if="lastPage" class="speech-row">
            <button class="preview-button" :disabled="page === 0" @click="page--">{{ t.previous }}</button>
            {{ page + 1 }} / {{ lastPage + 1 }}
            <button class="preview-button" :disabled="page === lastPage" @click="page++">{{ t.next }}</button>
          </div>
        </div>
        <p>{{ t.risk }}</p>
        <div v-for="cue in shown" :key="cue.id" class="speech-line">
          <button class="preview-button" :data-speech-seek="cue.id" :aria-label="t.listenAt + ' ' + topicTime(cue.start_ms)"
            :disabled="busy" @click="emit('listen', source, cue.start_ms, cue.end_ms)">{{ topicTime(cue.start_ms) }}</button>
          <input :data-speech-line="cue.id" :value="cue.text" :aria-label="t.line + cue.id + t.unit" maxlength="1000" :readonly="checking" @input="correct(cue, $event)">
          <small v-if="/[0-9０-９]/.test(cue.text)">{{ t.number }}</small>
        </div>
        <p v-if="!finished">{{ t.partialHint }}</p>
        <div class="speech-row speech-actions">
          <button id="speech-apply" class="preview-button preview-primary" :disabled="busy || checking || backupState === 'saving'" @click="useResult(false)">{{ finished ? t.apply : t.applyPartial }}</button>
          <button id="speech-download" class="preview-button" :disabled="busy || checking" @click="useResult(true)">{{ finished ? t.srt : t.partial }}</button>
        </div>
      </div>
    </div>
  </section>
</template>
