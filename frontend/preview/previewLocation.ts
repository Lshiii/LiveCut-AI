import { computed, onMounted, onUnmounted, ref } from 'vue'
import { demoCandidates, demoLines, type DemoLineId } from './demoFixture.ts'

export type PreviewLocale = 'zh-CN' | 'en'
export type PreviewCase = 'short' | 'complete'
interface PreviewAddress {
  locale: PreviewLocale
  caseId: PreviewCase
  lineIds?: readonly DemoLineId[]
}
interface PreviewLocation extends PreviewAddress { lineIds: readonly DemoLineId[] }

const fixtureIds = demoLines.map(line => line.id)

function orderedLines(ids: readonly string[]): DemoLineId[] | undefined {
  const selected = new Set(ids)
  const ordered = fixtureIds.filter(id => selected.has(id))
  return ordered.length === ids.length ? ordered : undefined
}

function presetLines(caseId: PreviewCase): readonly DemoLineId[] {
  return orderedLines(demoCandidates.find(candidate => candidate.id === caseId)!.lineIds)!
}

function sameLines(left: readonly DemoLineId[], right: readonly DemoLineId[]): boolean {
  return left.length === right.length && left.every((id, index) => id === right[index])
}

export function readPreviewLocation(href: string, browserLanguage: string): PreviewLocation {
  const url = new URL(href)
  const search = url.searchParams
  const lang = search.get('lang')
  const preferredLocale = /^zh(?:-|$)/i.test(browserLanguage) ? 'zh-CN' : 'en'
  const caseId = search.get('case') === 'complete' ? 'complete' : 'short'
  const keep = search.getAll('keep')
  let lineIds = presetLines(caseId)
  if (keep.length === 1) {
    const raw = keep[0]!
    if (raw) lineIds = orderedLines(raw.split(',')) ?? lineIds
    else if (/[?&]keep=(?:&|$)/.test(url.search)) lineIds = []
  }
  return {
    locale: lang === 'zh-CN' || lang === 'en' ? lang : preferredLocale,
    caseId, lineIds,
  }
}

export function previewShareUrl(href: string, state: PreviewAddress): string {
  const url = new URL(href)
  const preset = presetLines(state.caseId)
  const selected = state.lineIds === undefined ? preset : orderedLines(state.lineIds) ?? preset
  const search = new URLSearchParams({ lang: state.locale, case: state.caseId })
  if (!sameLines(selected, preset)) search.set('keep', selected.join(','))
  url.search = search.toString()
  url.hash = ''
  return url.href
}

export function usePreviewLocation() {
  const language = navigator.language
  const current = ref(readPreviewLocation(location.href, language))
  const locale = computed(() => current.value.locale)
  const caseId = computed(() => current.value.caseId)
  const lineIds = computed(() => current.value.lineIds)
  const shareUrl = computed(() => previewShareUrl(location.href, current.value))

  function adopt(next: PreviewLocation) {
    // A locale-only navigation keeps the selection reference stable for timeline watchers.
    current.value = sameLines(next.lineIds, lineIds.value) ? { ...next, lineIds: lineIds.value } : next
  }
  function adoptAddress() {
    adopt(readPreviewLocation(location.href, language))
  }
  function select(next: PreviewLocation, replace: boolean) {
    const href = previewShareUrl(location.href, next)
    if (href !== location.href) {
      if (replace) history.replaceState(null, '', href)
      else history.pushState(null, '', href)
    }
    adopt(next)
  }

  onMounted(() => window.addEventListener('popstate', adoptAddress))
  onUnmounted(() => window.removeEventListener('popstate', adoptAddress))

  return {
    locale,
    caseId,
    lineIds,
    shareUrl,
    selectLocale(value: PreviewLocale) {
      if (value !== locale.value) select({ ...current.value, locale: value }, false)
    },
    selectCase(value: PreviewCase) {
      if (value !== caseId.value) select({ locale: locale.value, caseId: value, lineIds: presetLines(value) }, false)
    },
    selectLines(value: ReadonlySet<DemoLineId>) {
      const selected = orderedLines([...value]) ?? presetLines(caseId.value)
      select({ ...current.value, lineIds: selected }, true)
    },
    resetCase() {
      select({ locale: locale.value, caseId: 'short', lineIds: presetLines('short') }, caseId.value === 'short')
    },
  }
}
