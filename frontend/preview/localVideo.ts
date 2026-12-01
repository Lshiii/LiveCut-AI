/** A native-player Blob MIME hint, not a decoder or codec support guarantee. */
export function localVideoMime(filename: unknown): 'video/mp4' | 'video/webm' | null {
  if (typeof filename !== 'string' || /[/\\\p{Cc}\p{Surrogate}]/u.test(filename)) return null
  const extension = /\.(mp4|mov|webm)$/i.exec(filename)?.[1]?.toLowerCase()
  if (extension === 'mp4' || extension === 'mov') return 'video/mp4'
  return extension === 'webm' ? 'video/webm' : null
}

/** WebM may declare a short container tail after the last decoded packet. Never shift its clock. */
export function webmTailContainsEnd(endMs: number, packetDuration: number, metadataDuration: number | null): boolean {
  return Number.isSafeInteger(endMs) && endMs > 0 && Number.isFinite(packetDuration) && packetDuration > 0
    && metadataDuration !== null && Number.isFinite(metadataDuration) && metadataDuration > packetDuration
    // The local renderer runs at 30fps; only an independently declared tail within one frame is eligible.
    && (metadataDuration - packetDuration) * 1000 <= 1000 / 30 + 1e-6
    && endMs > packetDuration * 1000 && endMs <= metadataDuration * 1000 + 1e-6
}
