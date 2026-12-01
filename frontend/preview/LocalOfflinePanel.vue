<script setup lang="ts">
import { computed } from 'vue'
import { useLocalOffline } from './localOffline'
import './local-offline-panel.css'

const props = defineProps<{ locale: 'zh-CN' | 'en' }>()
const { production, state, revision, failure, lowStorage, prepare } = useLocalOffline()
const labels = {
  'zh-CN': {
    title: '离线编辑',
    prepare: '准备离线使用', update: '检查离线更新', retry: '重试离线准备',
    dev: '发布版本支持准备离线使用。',
    unsupported: '当前浏览器不支持离线准备。',
    checking: '正在检查离线状态…',
    idle: '先联网准备编辑器和导出工具，之后可离线重新打开此页。',
    working: '正在准备离线编辑器…',
    ready: '可以离线使用。',
    waiting: '更新已准备好。关闭编辑器标签页并重新打开，即可完成更新。',
    keepDraft: '如有剪辑，关闭前请下载草稿。',
    media: '重新打开编辑器后，请再次选择原片和需要的字幕。',
    storage: '浏览器存储空间快满了。如果准备失败，请腾出一些空间。',
    progress: '正在准备离线使用',
    errors: {
      occupied: '此地址已由其他离线应用管理。',
      partial: '离线文件不完整，点击重试可重新准备。',
      unavailable: '暂时无法完成离线准备。请检查网络与浏览器存储后重试。',
      updateFailed: '更新失败，现有离线编辑器仍可用。请在联网时重试。',
    },
  },
  en: {
    title: 'Offline editor',
    prepare: 'Prepare offline use', update: 'Check for update', retry: 'Retry offline preparation',
    dev: 'Offline preparation is available in the production build.',
    unsupported: 'Offline preparation is unavailable in this browser.',
    checking: 'Checking offline availability…',
    idle: 'Prepare the editor and export tools while online, then reopen this page offline.',
    working: 'Preparing the offline editor…',
    ready: 'Ready for offline use.',
    waiting: 'An update is ready. Close the editor tabs and reopen this page to finish updating.',
    keepDraft: 'Download a draft before closing to keep your cuts.',
    media: 'Choose the source video and any subtitles again when you reopen the editor.',
    storage: 'Browser storage is nearly full. Free some space if preparation fails.',
    progress: 'Preparing offline use',
    errors: {
      occupied: 'Another offline app manages this page’s address.',
      partial: 'The offline copy is incomplete. Retry to prepare it again.',
      unavailable: 'Offline preparation could not finish. Check your connection and browser storage, then retry.',
      updateFailed: 'The update failed. Your offline copy is still ready. Check for updates again while online.',
    },
  },
}
const t = computed(() => labels[props.locale])
const waiting = computed(() => state.value === 'waiting')
const busy = computed(() => state.value === 'checking' || state.value === 'working')
const actionLabel = computed(() => waiting.value || state.value === 'ready' ? t.value.update
  : state.value === 'error' ? t.value.retry : t.value.prepare)
const statusMessage = computed(() => state.value === 'unsupported' ? (production ? t.value.unsupported : t.value.dev)
  : state.value === 'error' ? t.value.errors[failure.value ?? 'unavailable'] : t.value[state.value])
</script>

<template>
  <section class="preview-panel local-offline-panel" aria-labelledby="local-offline-heading"
    :data-offline-state="state" :data-offline-revision="revision">
    <div class="local-offline-copy">
      <h2 id="local-offline-heading">{{ t.title }}</h2>
      <p v-if="state === 'error'" id="local-offline-state" class="local-offline-error" role="alert">{{ statusMessage }}</p>
      <p v-else id="local-offline-state" class="local-offline-status" role="status">{{ statusMessage }}</p>
      <p v-if="waiting">{{ t.keepDraft }}</p>
      <p v-else-if="state === 'ready'">{{ t.media }}</p>
      <p v-if="failure === 'updateFailed'" class="local-offline-storage" role="status">{{ t.errors.updateFailed }}</p>
      <p v-if="lowStorage" class="local-offline-storage">{{ t.storage }}</p>
      <progress v-if="state === 'working'" :aria-label="t.progress"></progress>
    </div>
    <button v-if="state !== 'unsupported'" type="button" class="preview-button" :disabled="waiting || failure === 'occupied'"
      :aria-disabled="busy || undefined" :aria-busy="busy" aria-describedby="local-offline-state" @click="prepare">
      {{ actionLabel }}
    </button>
  </section>
</template>
