<script setup lang="ts">
import { ref, watch } from 'vue'

const props = defineProps<{
  id: string
  url: string
  result: { state: 'copied' } | { state: 'manual'; focusLink: boolean } | null
  copy: { shareLabel: string; shareManual: string; closeShare: string; copied: string }
}>()
const emit = defineEmits<{ close: [] }>()
const field = ref<HTMLInputElement | null>(null)
function selectLink() {
  field.value?.focus()
  field.value?.select()
}
watch(() => props.result, result => {
  if (result?.state === 'manual' && result.focusLink) selectLink()
}, { flush: 'post' })
</script>

<template>
  <div v-if="result?.state === 'manual'" class="preview-share-panel" @keydown.esc.prevent.stop="emit('close')">
    <label :for="id">{{ copy.shareLabel }}</label>
    <input :id="id" ref="field" type="url" :value="url" readonly :aria-describedby="`${id}-hint`" @click="selectLink">
    <p :id="`${id}-hint`">{{ copy.shareManual }}</p>
    <button type="button" class="preview-button" @click="emit('close')">{{ copy.closeShare }}</button>
  </div>
  <p class="preview-share-notice" role="status" :class="{ 'preview-screen-reader': result?.state !== 'copied' }">
    {{ result?.state === 'copied' ? copy.copied : '' }}
  </p>
</template>
