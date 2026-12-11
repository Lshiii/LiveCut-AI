<script setup lang="ts">
const props = defineProps<{ disabled: boolean; sampleRoughCut?: boolean; preparedRoughCut?: boolean;
  scheduledRoughCut?: boolean; awaitingScheduledClip?: boolean }>()
const emit = defineEmits<{ roughCut: []; preparedRoughCut: []; scheduledRoughCut: []; sampleRoughCut: []; describe: []; range: []; resume: [] }>()
function openRoughCut() {
  if (props.scheduledRoughCut) emit('scheduledRoughCut')
  else if (props.preparedRoughCut) emit('preparedRoughCut')
  else emit('roughCut')
}
</script>

<template>
  <section class="edit-start" aria-label="开始剪辑">
    <header><h2>开始剪辑</h2><button class="text-button" :disabled="disabled" @click="emit('resume')">继续剪辑 →</button></header>
    <button class="edit-path edit-path-primary" :disabled="disabled || awaitingScheduledClip" @click="openRoughCut">
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 6h16v12H4zM8 6v12m8-12v12m-5-8 3 2-3 2z"/></svg>
      <span v-if="scheduledRoughCut"><strong>查看已预约的粗剪</strong><small>查看进度和候选方案</small></span>
      <span v-else-if="awaitingScheduledClip"><strong>粗剪预约处理中</strong><small>可在任务详情查看预约状态</small></span>
      <span v-else><strong>{{ preparedRoughCut ? '带入已暂存的粗剪要求' : '生成一条粗剪' }}</strong><small>{{ preparedRoughCut ? '核对要求后再生成方案' : '描述要保留的内容，按原片顺序拼成一条' }}</small></span><i aria-hidden="true">›</i>
    </button>
    <button v-if="sampleRoughCut" type="button" class="sample-rough-cut text-button" :disabled="disabled" @click="emit('sampleRoughCut')">用样片要求试跑</button>
    <button class="edit-path" :disabled="disabled" @click="emit('describe')">
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 5h16v11H9l-5 4zM8 9h8m-8 3h5"/></svg>
      <span><strong>按需求找片段</strong><small>查找具体内容，核对独立的候选片段</small></span><i aria-hidden="true">›</i>
    </button>
    <button class="edit-path" :disabled="disabled" @click="emit('range')">
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M8 4H4v16h4m8-16h4v16h-4M8 9h8m-8 5h5"/></svg>
      <span><strong>按原句选片段</strong><small>自己选起句和止句，保留中间原音画</small></span><i aria-hidden="true">›</i>
    </button>
  </section>
</template>

<style scoped>
.edit-start { min-width:0; padding:16px; color:var(--workspace-text); border-bottom:1px solid var(--workspace-border); }
header { display:flex; align-items:center; justify-content:space-between; gap:8px; margin-bottom:10px; }
h2 { font-size:16px; font-weight:650; }
.edit-path { display:flex; align-items:center; gap:10px; width:100%; min-height:61px; padding:9px 11px; text-align:left; border:1px solid var(--workspace-border); border-radius:7px; background:var(--studio-raised); color:var(--workspace-text); }
.edit-path + .edit-path, .sample-rough-cut + .edit-path { margin-top:7px; }
.sample-rough-cut { min-height:36px; margin-top:3px; }
.edit-path-primary { border-color:var(--workspace-accent); background:var(--workspace-accent-soft); }
.edit-path:hover,.edit-path:focus-visible { border-color:var(--workspace-accent); background:var(--workspace-accent-soft); }
.edit-path svg { width:23px; height:23px; fill:none; stroke:var(--workspace-accent); stroke-width:1.6; stroke-linecap:round; stroke-linejoin:round; flex:none; }
.edit-path span { flex:1; min-width:0; }
.edit-path strong,.edit-path small { display:block; }
.edit-path strong { font-size:14px; }
.edit-path small { margin-top:3px; color:var(--workspace-muted); font-size:12px; }
.edit-path i { color:var(--workspace-muted); font:20px/1 sans-serif; }
@media(max-width:760px) { .edit-start { padding:12px; border:1px solid var(--workspace-border); border-radius:9px; background:var(--workspace-surface); } }
</style>
