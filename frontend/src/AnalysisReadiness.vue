<script setup lang="ts">
import { computed } from 'vue'
import { analysisReadinessChecks, type ExecutorState } from './executors'

const props = defineProps<{ state: ExecutorState; useOcr?: boolean; reuseAsr?: boolean }>()
const checks = computed(() => analysisReadinessChecks(props.state, !!props.useOcr, !!props.reuseAsr))
const labels = {
  CONFIGURED: '检测到配置',
  MISSING: '缺少配置',
  INVALID: '配置有误',
  UNKNOWN: '尚未核实',
  NO_EXECUTOR: '暂无执行器',
}
const hint = computed(() => {
  if (checks.value.some(check => check.status === 'NO_EXECUTOR')) return '请启动能处理该阶段的分析 Worker。'
  if (checks.value.some(check => check.status === 'INVALID' || check.status === 'MISSING')) {
    return '请检查相应配置或 OCR 依赖，然后重启分析 Worker。'
  }
  return '此处检查 Worker 的本地配置。模型服务在分析时连接。'
})
</script>

<template>
  <section class="analysis-readiness" aria-label="分析前检查" aria-live="polite">
    <h3>分析前检查</h3>
    <p v-if="state.status === 'loading'">正在读取执行服务状态…</p>
    <p v-else-if="state.status === 'unavailable' || state.status === 'stale'">执行服务状态待核实，正在刷新。</p>
    <template v-else>
      <dl>
        <div v-for="check in checks" :key="check.key">
          <dt>{{ check.label }}</dt><dd :data-status="check.status">{{ labels[check.status] }}</dd>
        </div>
      </dl>
      <p>{{ hint }}</p>
    </template>
  </section>
</template>

<style scoped>
.analysis-readiness { margin-top: 12px; padding: 10px 12px; border: 1px solid var(--workspace-border); border-radius: 7px; }
h3 { margin: 0; font-size: 13px; font-weight: 600; }
dl { margin: 8px 0 0; }
dl > div { display: flex; justify-content: space-between; align-items: baseline; gap: 4px 8px; flex-wrap: wrap; margin-bottom: 4px; font-size: 12px; }
dd { margin: 0; font-weight: 600; color: var(--workspace-muted); }
dd[data-status="CONFIGURED"] { color: var(--workspace-accent); }
dd[data-status="MISSING"], dd[data-status="INVALID"], dd[data-status="NO_EXECUTOR"] { color: var(--studio-warning); }
p { margin: 6px 0 0; font-size: 12px; line-height: 1.45; color: var(--workspace-muted); }
</style>
