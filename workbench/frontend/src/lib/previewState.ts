export const PREVIEW_BASE_WIDTH = 1280
export const PREVIEW_BASE_HEIGHT = 720
export const DEFAULT_ZOOM_OPTIONS = [0.75, 1, 1.25, 1.5, 2]

function normalizedZoomOptions(options?: number[]) {
  const values = Array.isArray(options) && options.length ? options : DEFAULT_ZOOM_OPTIONS
  return values.filter((value) => Number.isFinite(value) && value > 0).sort((a, b) => a - b)
}

export function closestScale(scale: number, options?: number[]) {
  const sorted = normalizedZoomOptions(options)
  return sorted.reduce((closest, value) => Math.abs(value - scale) < Math.abs(closest - scale) ? value : closest, sorted[0] || scale)
}

export function computeFitScale(width: number, height: number, padding = 28) {
  const availableWidth = Math.max(240, Number(width || 0) - padding)
  const availableHeight = Math.max(160, Number(height || 0) - padding)
  return Math.max(0.2, Number(Math.min(availableWidth / PREVIEW_BASE_WIDTH, availableHeight / PREVIEW_BASE_HEIGHT).toFixed(4)))
}

export function busyMessage(message?: string) { return message || '正在处理...' }

export function createPreviewState() {
  let mode: 'fit' | 'manual' = 'fit'
  let manualScale = 1
  let hasContent = false
  return {
    get mode() { return mode },
    get manualScale() { return manualScale },
    get hasContent() { return hasContent },
    loadPrefs(saved?: { mode?: string; scale?: unknown }, options?: number[]) {
      mode = saved?.mode === 'manual' ? 'manual' : 'fit'
      const value = Number(saved?.scale)
      manualScale = Number.isFinite(value) && value > 0 ? value : 1
      if (!normalizedZoomOptions(options).includes(manualScale)) manualScale = 1
      return { mode, manualScale }
    },
    savePrefs() { return { mode, scale: manualScale } },
    setHasContent(value: unknown) { hasContent = Boolean(value) },
    setMode(nextMode: string, scale = manualScale) {
      mode = nextMode === 'manual' ? 'manual' : 'fit'
      if (mode === 'manual') manualScale = scale
      return { mode, manualScale }
    },
    currentScale(fitScale: number) { return mode === 'fit' ? fitScale : manualScale },
    closestScale,
    nextZoomScale(direction: number, current: number, options?: number[]) {
      const sorted = normalizedZoomOptions(options)
      if (!sorted.length) return manualScale
      const anchor = closestScale(current, sorted)
      let index = sorted.findIndex((value) => value === anchor)
      if (index < 0) index = sorted.findIndex((value) => value >= current)
      if (index < 0) index = sorted.length - 1
      return sorted[Math.max(0, Math.min(sorted.length - 1, index + direction))]
    },
  }
}

export interface PreviewSlide { slide_id?: number | string; has_svg?: boolean; generation_completed_at?: string; restored_at?: string; svg_edited_at?: string; lock_updated_at?: string; updated_at?: string }

export function slidePreviewVersion(slide?: PreviewSlide, localRevision = 0) {
  const serverKey = [slide?.generation_completed_at, slide?.restored_at, slide?.svg_edited_at].filter(Boolean).join('|') || slide?.lock_updated_at || slide?.updated_at || 'initial'
  return `${serverKey}:${localRevision}`
}

export function shouldRequestPreview(project: string, slideId: number | string | undefined, slide?: PreviewSlide) {
  return Boolean(project && slideId !== undefined && slideId !== null && slide?.has_svg)
}

export function makeSlidePreviewUrl(project: string, slideId: number | string, version: string) {
  return `/api/projects/${encodeURIComponent(project)}/slides/${encodeURIComponent(String(slideId))}/preview?v=${encodeURIComponent(version)}`
}

export function makeSlideCandidatePreviewUrl(project: string, slideId: number | string, version: string) {
  return `/api/projects/${encodeURIComponent(project)}/slides/${encodeURIComponent(String(slideId))}/candidate-preview?v=${encodeURIComponent(version)}`
}

export function currentPreviewMatches(frame: { project?: string; slide?: string; src?: string } | null, project: string, slideId: number | string, url: string) {
  return Boolean(frame && frame.project === project && frame.slide === String(slideId) && frame.src === url)
}

export function shouldReloadPreview(frame: { project?: string; slide?: string; src?: string } | null, project: string, slideId: number | string, url: string) {
  return !currentPreviewMatches(frame, project, slideId, url)
}

export function createLoadFallback(onTimeout: () => void, delay = 15_000) {
  let timer: ReturnType<typeof setTimeout> | undefined
  return {
    start() { this.clear(); timer = setTimeout(onTimeout, delay) },
    clear() { if (timer !== undefined) clearTimeout(timer); timer = undefined },
  }
}
