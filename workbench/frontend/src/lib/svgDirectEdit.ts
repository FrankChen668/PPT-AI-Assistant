export type SvgEditMode = 'disabled' | 'readonly' | 'editable'

export function svgEditMode(hasSvg: boolean, candidatePreview: boolean, busy: boolean): SvgEditMode {
  if (!hasSvg || busy) return 'disabled'
  return candidatePreview ? 'readonly' : 'editable'
}

export function svgEditError(error: unknown): string {
  if (typeof error === 'object' && error !== null && 'status' in error && error.status === 409) {
    return '页面已更新，请刷新画布后重试。'
  }
  if (error instanceof Error && error.message) return error.message
  return '保存失败，页面已恢复原样。'
}
