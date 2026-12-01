<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { cachedFilmstripFrame, filmstripCellCount, filmstripReadOrder, filmstripTimes, readFilmstrip } from './filmstrip'
import type { SequencePreviewPart } from './sequencePreview'

const props = defineProps<{ url: string; parts: readonly SequencePreviewPart[]; fromMs: number; toMs: number; sourceAspect: number }>()
const emit = defineEmits<{ cover: [url: string, image: string] }>()
const el = ref<HTMLElement | null>(null), size = ref({ width: 0, height: 0 }), visible = ref(false), pageVisible = ref(!document.hidden)
const count = computed(() => filmstripCellCount(size.value.width, size.value.height, props.sourceAspect))
const times = computed(() => filmstripTimes(props.parts, props.fromMs, props.toMs, count.value))
const images = ref(new Map<number, string>())
let observer: IntersectionObserver | undefined, resize: ResizeObserver | undefined
let previousUrl = ''
function visibility() { pageVisible.value = !document.hidden }
watch([() => props.url, () => times.value.join(','), visible, pageVisible], ([url, , inView, shown], _, cleanup) => {
  const samples = times.value
  const retained = new Map<number, string>()
  if (url) {
    for (const ms of samples) {
      const image = (url === previousUrl ? images.value.get(ms) : undefined) ?? cachedFilmstripFrame(url, ms)
      if (image) retained.set(ms, image)
    }
  }
  previousUrl = url
  images.value = retained
  if (!url || !samples.length || !inView || !shown) return

  const first = samples[0]!
  const cover = retained.get(first)
  if (cover) emit('cover', url, cover)
  const pending = filmstripReadOrder(samples).filter(ms => !retained.has(ms))
  if (!pending.length) return
  const abort = new AbortController()
  const timer = window.setTimeout(() => {
    void readFilmstrip(url, pending, abort.signal, (ms, image) => {
      if (abort.signal.aborted) return
      images.value.set(ms, image)
      if (ms === first) emit('cover', url, image)
    }).catch(() => { /* A missing thumbnail leaves the timeline fully interactive. */ })
  }, 230)
  cleanup(() => { clearTimeout(timer); abort.abort() })
}, { flush: 'sync' })
onMounted(() => {
  if (!el.value) return
  resize = new ResizeObserver(([entry]) => {
    if (entry) size.value = { width: entry.contentRect.width, height: entry.contentRect.height }
  })
  resize.observe(el.value)
  observer = new IntersectionObserver(entries => { visible.value = !!entries[0]?.isIntersecting }); observer.observe(el.value)
  document.addEventListener('visibilitychange', visibility)
})
onBeforeUnmount(() => { resize?.disconnect(); observer?.disconnect(); document.removeEventListener('visibilitychange', visibility) })
</script>
<template>
  <div ref="el" class="frame-strip" aria-hidden="true">
    <span v-for="(ms, index) in times" :key="index"><img v-if="images.has(ms)" :src="images.get(ms)" alt="" draggable="false"></span>
  </div>
</template>
<style scoped>
.frame-strip { display:flex; overflow:hidden; width:100%; height:100%; pointer-events:none; background:#26343a; }
.frame-strip span { flex:1 1 0; min-width:0; background:repeating-linear-gradient(135deg,transparent 0 6px,#ffffff0b 6px 7px); }
.frame-strip span + span { border-left:1px solid #10141780; }
.frame-strip img { display:block; width:100%; height:100%; object-fit:cover; }
</style>
