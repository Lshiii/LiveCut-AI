<script setup lang="ts">
import { computed } from 'vue'
import { analysisReadinessChecks, type ExecutorState } from './executors'

const props = defineProps<{
  state: ExecutorState
  useOcr?: boolean
  reuseAsr?: boolean
  compact?: boolean
  canUseSubtitles?: boolean
  localWhisper?: 'setup' | 'ready'
  canSkipOcr?: boolean
}>()
const emit = defineEmits<{ 'use-subtitles': []; 'use-local-whisper': []; 'skip-ocr': [] }>()
const checks = computed(() => analysisReadinessChecks(props.state, !!props.useOcr, !!props.reuseAsr))
const labels = {
  CONFIGURED: '检测到配置',
  MISSING: '缺少配置',
  INVALID: '配置有误',
  UNKNOWN: '尚未核实',
  NO_EXECUTOR: '暂无执行器',
}
const nextSteps = computed(() => {
  const fresh = props.state.status === 'fresh' ? checks.value : []
  const configuration = fresh.filter(check => check.status === 'MISSING' || check.status === 'INVALID')
  const textConfig = configuration.find(check => check.key === 'text')
  const text = !!textConfig
  const asr = configuration.some(check => check.key === 'asr')
  const ocr = configuration.some(check => check.key === 'ocr')
  const ocrWorker = fresh.some(check => check.key === 'ocr' && check.status === 'NO_EXECUTOR')
  const worker = fresh.some(check => check.status === 'NO_EXECUTOR')
  return { text, invalidText: textConfig?.status === 'INVALID', asr, ocr, ocrWorker, worker,
    model: text || asr, available: text || asr || ocr || worker }
})
const needsOcrSetup = computed(() => nextSteps.value.ocr || nextSteps.value.ocrWorker)
const canChooseSubtitle = computed(() => !props.compact && props.canUseSubtitles && nextSteps.value.asr)
const canChooseLocalWhisper = computed(() => !props.compact && props.localWhisper === 'ready' && nextSteps.value.asr)
const canTurnOffOcr = computed(() => !props.compact && props.canSkipOcr && needsOcrSetup.value)
const canTestText = computed(() => !props.compact && props.state.status === 'fresh'
  && checks.value.some(check => check.key === 'text' && check.status === 'CONFIGURED'))
const configGuide = 'https://github.com/Lshiii/LiveCut-AI#本地启动'
const localSubtitlesGuide = 'https://github.com/Lshiii/LiveCut-AI#local-subtitles'
const textGuide = 'https://github.com/Lshiii/LiveCut-AI#test-text-model'
const localTextGuide = 'https://lshiii.github.io/LiveCut-AI/start.html#local-text-model'
const localWhisperGuide = 'https://lshiii.github.io/LiveCut-AI/start.html#hosted-text-local-whisper'
const workerGuide = 'https://github.com/Lshiii/LiveCut-AI#开发模式与计算-worker'
const dockerOcrGuide = 'https://github.com/Lshiii/LiveCut-AI#docker-local-ocr'
const compactHint = computed(() => {
  if (nextSteps.value.worker) return '可先导入视频。开始分析前，请启动能处理所需阶段的 Worker。'
  if (nextSteps.value.invalidText) return '可先导入视频。开始分析前，请核对文本模型配置或重新选择模型。'
  if (nextSteps.value.text) return '可先导入视频。开始分析前，请配置文本模型。'
  if (nextSteps.value.asr) return '自动语音转写需要 DashScope。已有匹配的 SRT 或 WebVTT 时，可以在导入后选择已有字幕。'
  return '画面文字分析需要 OCR 依赖和文本模型。可按启动方式开启，或仅使用转写。'
})
function chooseSubtitle() { if (canChooseSubtitle.value) emit('use-subtitles') }
function chooseLocalWhisper() { if (canChooseLocalWhisper.value) emit('use-local-whisper') }
function turnOffOcr() { if (canTurnOffOcr.value) emit('skip-ocr') }
</script>

<template>
  <section v-if="!compact || nextSteps.available" class="analysis-readiness" :class="{ 'analysis-readiness-compact': compact }"
    aria-label="分析前检查" aria-live="polite">
    <h3>分析前检查</h3>
    <template v-if="compact">
      <p>{{ compactHint }}</p>
      <p v-if="nextSteps.text">在 Docker 版启动目录用 <code>--setup</code> 配置云端文本模型。也可用 <code>--local-model</code> 启动本地 GGUF，或用 <code>--select-local-model</code> 保存本地模型供以后启动时复用。本地文本模型无需云端 API 密钥。</p>
      <div class="readiness-links">
        <a v-if="nextSteps.worker" :href="workerGuide" target="_blank" rel="noopener noreferrer">查看 Worker 启动方法</a>
        <template v-if="nextSteps.text">
          <a :href="textGuide" target="_blank" rel="noopener noreferrer">配置云端文本模型</a>
          <a :href="localTextGuide" target="_blank" rel="noopener noreferrer">使用本地 GGUF 模型</a>
        </template>
        <template v-else-if="!nextSteps.worker">
          <a v-if="nextSteps.asr" :href="localSubtitlesGuide" target="_blank" rel="noopener noreferrer">在本机生成字幕</a>
          <a v-else :href="dockerOcrGuide" target="_blank" rel="noopener noreferrer">查看 Docker OCR 设置</a>
        </template>
      </div>
    </template>
    <p v-else-if="state.status === 'loading'">正在读取执行服务状态…</p>
    <p v-else-if="state.status === 'unavailable' || state.status === 'stale'">执行服务状态待核实，正在刷新。</p>
    <template v-else>
      <dl>
        <div v-for="check in checks" :key="check.key">
          <dt>{{ check.label }}</dt><dd :data-status="check.status">{{ labels[check.status] }}</dd>
        </div>
      </dl>
      <div v-if="nextSteps.available" class="readiness-actions">
        <div v-if="canChooseSubtitle || canChooseLocalWhisper || canTurnOffOcr" class="readiness-shortcuts">
          <button v-if="canChooseLocalWhisper" type="button" class="secondary" @click="chooseLocalWhisper">改用本地 Whisper</button>
          <button v-if="canChooseSubtitle" type="button" class="secondary" @click="chooseSubtitle">使用已有字幕</button>
          <button v-if="canTurnOffOcr" type="button" class="secondary" @click="turnOffOcr">仅使用转写</button>
        </div>
        <p v-if="nextSteps.worker">请启动能处理所需阶段的 Worker。</p>
        <template v-if="nextSteps.text">
          <p>Docker 版可用 <code>--setup</code> 配置云端文本模型。手动配置百炼默认模型时，使用 <code>DASHSCOPE_API_KEY</code>。连接 OpenAI 兼容云端文本服务时，设置 <code>LIVECUT_TEXT_API_STYLE=openai</code>，再填 <code>LIVECUT_TEXT_BASE_URL</code>、<code>LIVECUT_TEXT_MODEL</code> 和 <code>LIVECUT_TEXT_API_KEY</code>。</p>
          <p>本地 GGUF 文本模型无需云端 API 密钥。Docker 版可用 <code>--local-model</code> 启动，或用 <code>--select-local-model</code> 保存本地模型供以后启动时复用。</p>
        </template>
        <p v-if="nextSteps.asr">云端自动语音转写需要 <code>DASHSCOPE_API_KEY</code>。有匹配的 SRT 或 WebVTT 时可直接使用。选择本地转写或已有字幕后，章节分析仍使用配置好的文本模型。</p>
        <template v-if="needsOcrSetup">
          <p>画面文字分析需要同一个 Worker 安装本地 OCR 依赖并配置文本模型。</p>
          <p>使用 Docker 时，在 <code>.env.workbench</code> 或 <code>--env-file</code> 指定的文件中设置 <code>LIVECUT_WORKBENCH_OCR=1</code>，再运行原有启动命令。原生运行可按 Worker 启动方法安装 OCR 依赖。</p>
        </template>
        <p v-if="nextSteps.model">手动配置 Docker 版时，修改 <code>.env.workbench</code> 或 <code>--env-file</code> 指定的文件后重启。原生运行请更新 Worker 的环境配置并重启。</p>
        <div class="readiness-links">
          <template v-if="nextSteps.text">
            <a :href="textGuide" target="_blank" rel="noopener noreferrer">配置云端文本模型</a>
            <a :href="localTextGuide" target="_blank" rel="noopener noreferrer">使用本地 GGUF 模型</a>
          </template>
          <a v-if="nextSteps.asr" :href="configGuide" target="_blank" rel="noopener noreferrer">查看语音转写配置</a>
          <a v-if="nextSteps.asr" :href="localSubtitlesGuide" target="_blank" rel="noopener noreferrer">在本机生成字幕</a>
          <a v-if="needsOcrSetup" :href="dockerOcrGuide" target="_blank" rel="noopener noreferrer">查看 Docker OCR 设置</a>
          <a v-if="nextSteps.worker || needsOcrSetup" :href="workerGuide" target="_blank" rel="noopener noreferrer">查看 Worker 启动方法</a>
        </div>
      </div>
      <p v-else>此处检查 Worker 的本地配置。模型服务在分析时连接。</p>
      <p v-if="localWhisper === 'setup'">需要本地转写时，在 Docker 版启动目录运行 <code>--setup-local-asr</code>。 <a :href="localWhisperGuide" target="_blank" rel="noopener noreferrer">查看本地 Whisper 启用步骤</a></p>
      <a v-if="canTestText" :href="textGuide" target="_blank" rel="noopener noreferrer">测试文本模型连接</a>
    </template>
  </section>
</template>

<style scoped>
.analysis-readiness { margin-top: 12px; padding: 10px 12px; border: 1px solid var(--workspace-border); border-radius: 7px; }
.analysis-readiness-compact { max-width: 38rem; text-align: left; }
h3 { margin: 0; font-size: 13px; font-weight: 600; }
dl { margin: 8px 0 0; }
dl > div { display: flex; justify-content: space-between; align-items: baseline; gap: 4px 8px; flex-wrap: wrap; margin-bottom: 4px; font-size: 12px; }
dd { margin: 0; font-weight: 600; color: var(--workspace-muted); }
dd[data-status="CONFIGURED"] { color: var(--workspace-accent); }
dd[data-status="MISSING"], dd[data-status="INVALID"], dd[data-status="NO_EXECUTOR"] { color: var(--studio-warning); }
p { margin: 6px 0 0; font-size: 12px; line-height: 1.45; color: var(--workspace-muted); }
.readiness-actions { border-top: 1px solid var(--workspace-border); margin-top: 8px; }
.readiness-actions code { overflow-wrap: anywhere; }
.readiness-shortcuts { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 6px; }
.readiness-links { display: flex; flex-wrap: wrap; gap: 4px 12px; }
a { display: inline-block; margin-top: 6px; color: var(--workspace-accent); font-size: 12px; text-underline-offset: 2px; }
</style>
