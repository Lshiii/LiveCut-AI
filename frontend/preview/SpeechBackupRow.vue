<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { topicTime } from '../src/topics'
import type { useSpeechBackup } from './useSpeechBackup'
import { speechWindows } from './speechTranscript'
import type { SpeechProgress } from './speechBackup'

const props = defineProps<{
  state: ReturnType<typeof useSpeechBackup>['state']['value']
  locale: 'en' | 'zh-CN'
  progress?: SpeechProgress
  percent: number
  completed: number
  busy: boolean
  running: boolean
}>()
const emit = defineEmits<{ check: []; restore: []; remove: []; disconnect: [] }>()
const copy = {
  'zh-CN': {
    off: '默认只保留到关页。可在此浏览器保存字幕与进度，重选原片后找回。共享电脑慎用。',
    check: '保存或找回进度', checking: '正在核对原片', ready: '已开启，每段完成后自动保存到此浏览器。只保存字幕和进度。',
    saving: '正在保存…', saved: '已存到此浏览器，改字也会自动保存。重选原片后可找回。',
    found: '找到已存进度', restore: '恢复字幕和进度', different: '本页已有转写。需先重新设置，再找回旧进度。',
    invalid: '已存进度损坏或版本不兼容。可以保留副本，继续在本页转写。',
    failed: '无法核对原片或访问本机存储。请下载 SRT 备份，仍可在本页继续。',
    conflict: '另一页改动了进度，本页已停存。请先下载本页字幕，再重新核对。',
    limit: '这次修改未保存。请检查字幕内容和长度，修改后会重试。',
    remove: '清除本机记录', confirm: '只清除这条原片的已存字幕和进度，本页内容不变。', yes: '确认清除',
    removing: '清除中…', removed: '已关闭自动保存，本机记录已清除。当前转写会保留到关页。',
    skip: '仅本页转写', cancel: '取消', stop: '暂停后可设置跨页面续转。',
  },
  en: {
    off: 'By default progress is lost on reload. Save subtitles and progress in this browser to resume later. Avoid shared devices.',
    check: 'Save or find progress', checking: 'Checking video', ready: 'Saving subtitles and progress in this browser after each chunk.',
    saving: 'Saving…', saved: 'Saved in this browser, including corrections. Reopen the video to resume.',
    found: 'Saved progress', restore: 'Restore transcript', different: 'You have work in this tab. Reset the current run before restoring.',
    invalid: 'The saved record is invalid or incompatible. You can leave it and continue in this tab.',
    failed: 'Cannot check the file or access browser storage. Download an SRT for backup. You can continue here.',
    conflict: 'Progress changed in another tab. Saving stopped. Download this transcript before checking again.',
    limit: 'This change could not be saved. Check the subtitle text and size. Editing will retry.',
    remove: 'Clear saved copy', confirm: 'Delete saved progress and captions for this video only? Work in this tab stays.', yes: 'Delete saved copy',
    removing: 'Clearing…', removed: 'Saved copy cleared. Work stays in this tab until you reload.',
    skip: 'Use this tab only', cancel: 'Cancel', stop: 'Stop transcription to set up saving across sessions.',
  },
}
const t = computed(() => copy[props.locale])
const confirming = ref(false)
watch(() => [props.state, props.running, props.busy], () => { confirming.value = false })
const summary = computed(() => {
  const p = props.progress
  if (!p) return ''
  const chunks = speechWindows(p, p.endMs)
  return [topicTime(p.startMs) + '–' + topicTime(p.endMs), p.language, p.completed + ' / ' + chunks.length].join(' · ')
})
</script>

<template>
  <div class="speech-row speech-backup">
    <template v-if="confirming">
      <span role="alert">{{ t.confirm }}</span>
      <button type="button" class="preview-button" @click="confirming = false">{{ t.cancel }}</button>
      <button type="button" class="preview-button" id="speech-delete" @click="emit('remove')">{{ t.yes }}</button>
    </template>
    <template v-else>
      <div id="speech-backup-state" role="status" :data-state="state">
        {{ t[state] }} <span v-if="state === 'checking'">{{ percent }}%</span>
        <strong v-if="state === 'found'">{{ summary }}</strong>
        <span v-if="state === 'found' && completed">{{ t.different }}</span>
        <span v-if="state === 'off' && running">{{ t.stop }}</span>
      </div>
      <button v-if="state === 'checking'" type="button" class="preview-button" @click="emit('disconnect')">{{ t.cancel }}</button>
      <template v-else-if="!running && !busy">
        <button v-if="['off', 'removed', 'failed', 'conflict'].includes(state)" id="speech-backup"
          type="button" class="preview-button" @click="emit('check')">{{ t.check }}</button>
        <button v-if="state === 'found' && !completed" id="speech-restore" type="button"
          class="preview-button preview-primary" @click="emit('restore')">{{ t.restore }}</button>
        <button v-if="['found', 'invalid', 'ready'].includes(state)" type="button" class="preview-button"
          @click="emit('disconnect')">{{ t.skip }}</button>
        <button v-if="['found', 'invalid', 'saved', 'limit'].includes(state)" id="speech-remove"
          class="preview-button" type="button" @click="confirming = true">{{ t.remove }}</button>
      </template>
    </template>
  </div>
</template>

<style scoped>
.speech-backup { margin: 10px 0; padding: 8px 12px; border-radius: 7px; background: var(--preview-green-soft); }
.speech-backup strong { font-family: var(--preview-mono); }
.speech-backup [data-state="failed"], .speech-backup [data-state="limit"], .speech-backup [data-state="invalid"],
.speech-backup [data-state="conflict"] { color: #942d26; }
</style>
