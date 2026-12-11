<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'

defineProps<{ originalUrl: string }>()
const emit = defineEmits<{ 'choose-subtitles': [] }>()
const commands = {
  windows: "py -3.11 scripts/transcribe-local.py 'C:\\path\\video.mp4' --docker --download-model",
  unix: "python3 scripts/transcribe-local.py '/path/video.mp4' --docker --download-model",
} as const
const system = ref<keyof typeof commands>('windows')
const command = computed(() => commands[system.value])
const feedback = ref<'copying' | 'copied' | 'manual' | null>(null)
const message = computed(() => feedback.value ? {
  copying: '正在复制命令…',
  copied: '命令已复制。运行前请替换示例原片路径。',
  manual: '未能复制命令。请在命令框中手动选择并复制。',
}[feedback.value] : '')
let operation = 0
let alive = true

function clearFeedback() { operation++; feedback.value = null }
watch(system, clearFeedback, { flush: 'sync' })
function onToggle(event: Event) {
  if (!(event.currentTarget as HTMLDetailsElement).open) clearFeedback()
}
async function copyCommand() {
  if (!alive || feedback.value === 'copying') return
  const owner = ++operation
  const value = command.value
  feedback.value = 'copying'
  try {
    const clipboard = globalThis.navigator?.clipboard
    if (!clipboard?.writeText) throw new Error('Clipboard unavailable')
    await clipboard.writeText(value)
    if (alive && owner === operation) feedback.value = 'copied'
  } catch {
    if (alive && owner === operation) feedback.value = 'manual'
  }
}
onBeforeUnmount(() => { alive = false; operation++ })
</script>

<template>
  <details id="local-subtitle-guide" class="local-subtitle-guide" @toggle="onToggle">
    <summary>没有字幕？在本机生成 SRT</summary>
    <div class="subtitle-guide-body">
      <p>在当前工作台的解压目录打开终端。需要 Python 3.11+ 和正在运行的 Docker Linux 容器引擎。</p>
      <p id="local-subtitle-path-hint">把引号内的示例换成本机原片路径。电脑上没有这份文件时，可<a id="local-subtitle-original" :href="originalUrl" download>下载当前原片</a>。</p>
      <div class="subtitle-guide-system">
        <label for="local-subtitle-os">命令格式</label>
        <select id="local-subtitle-os" v-model="system">
          <option value="windows">Windows PowerShell</option>
          <option value="unix">macOS 或 Linux</option>
        </select>
      </div>
      <textarea id="local-subtitle-command" :value="command" readonly rows="3" spellcheck="false"
        aria-label="本机字幕生成命令" aria-describedby="local-subtitle-path-hint"></textarea>
      <div class="subtitle-guide-actions">
        <button id="local-subtitle-copy" class="secondary" type="button" :aria-disabled="feedback === 'copying' || undefined"
          :aria-busy="feedback === 'copying' || undefined" aria-describedby="local-subtitle-copy-feedback"
          @click="copyCommand">复制命令</button>
        <a href="https://github.com/Lshiii/LiveCut-AI#local-subtitles" target="_blank" rel="noopener noreferrer">完整步骤与续跑说明</a>
      </div>
      <p id="local-subtitle-copy-feedback" class="subtitle-guide-status" role="status" aria-atomic="true">{{ message }}</p>
      <p>首次准备镜像和约 142 MiB 的模型需要联网。转写在本机无网络容器中运行，无需 API 密钥。</p>
      <p>SRT 默认保存在原片旁。核对后为同一份原片选用这份字幕。</p>
      <button id="local-subtitle-next" class="secondary subtitle-guide-next" type="button" @click="emit('choose-subtitles')">前往字幕选择</button>
    </div>
  </details>
</template>

<style scoped>
.local-subtitle-guide { margin-bottom: 12px; border: 1px solid var(--workspace-border); border-radius: 8px; color: var(--workspace-text); font-size: 12px; }
summary { padding: 9px 11px; cursor: pointer; font-weight: 600; }
.subtitle-guide-body { display: grid; gap: 8px; padding: 0 11px 11px; min-width: 0; }
p { margin: 0; color: var(--workspace-muted); line-height: 1.6; }
.subtitle-guide-system, .subtitle-guide-actions { display: flex; align-items: center; flex-wrap: wrap; gap: 8px 12px; }
select, textarea { border: 1px solid var(--workspace-control-border); border-radius: 6px; background: var(--workspace-canvas); color: var(--workspace-text); }
select { max-width: 100%; min-height: 34px; padding: 5px 8px; }
textarea { width: 100%; min-width: 0; padding: 8px; resize: vertical; font: 12px/1.6 var(--workspace-mono); }
button { min-height: 36px; padding: 6px 10px; }
button[aria-disabled="true"] { cursor: wait; opacity: .7; }
.subtitle-guide-next { justify-self: start; }
a { color: var(--workspace-accent); text-decoration: underline; text-underline-offset: 3px; }
.subtitle-guide-status { color: var(--workspace-text); }
.subtitle-guide-status:empty { display: none; }
</style>
