import { computed, onMounted, onUnmounted, ref } from 'vue'

export type PreviewLocale = 'zh-CN' | 'en'
export type PreviewCase = 'short' | 'complete'
interface PreviewLocation {
  locale: PreviewLocale
  caseId: PreviewCase
}

export function readPreviewLocation(href: string, browserLanguage: string): PreviewLocation {
  const search = new URL(href).searchParams
  const lang = search.get('lang')
  const preferredLocale = /^zh(?:-|$)/i.test(browserLanguage) ? 'zh-CN' : 'en'
  return {
    locale: lang === 'zh-CN' || lang === 'en' ? lang : preferredLocale,
    caseId: search.get('case') === 'complete' ? 'complete' : 'short',
  }
}

export function previewShareUrl(href: string, state: PreviewLocation): string {
  const url = new URL(href)
  url.search = new URLSearchParams({ lang: state.locale, case: state.caseId }).toString()
  url.hash = ''
  return url.href
}

export function usePreviewLocation() {
  const language = navigator.language
  const current = ref(readPreviewLocation(location.href, language))
  const locale = computed(() => current.value.locale)
  const caseId = computed(() => current.value.caseId)
  const shareUrl = computed(() => previewShareUrl(location.href, current.value))

  function adoptAddress() {
    current.value = readPreviewLocation(location.href, language)
  }
  function select(next: PreviewLocation) {
    if (next.locale === locale.value && next.caseId === caseId.value) return
    history.pushState(null, '', previewShareUrl(location.href, next))
    current.value = next
  }

  onMounted(() => window.addEventListener('popstate', adoptAddress))
  onUnmounted(() => window.removeEventListener('popstate', adoptAddress))

  return {
    locale,
    caseId,
    shareUrl,
    selectLocale: (value: PreviewLocale) => select({ locale: value, caseId: caseId.value }),
    selectCase: (value: PreviewCase) => select({ locale: locale.value, caseId: value }),
  }
}
