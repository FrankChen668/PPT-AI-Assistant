import { ApiError, apiRequest, type ApiEnvelope } from '@/api/client'
import type { WorkbenchTask } from '@/api/tasks'

export interface SlideState {
  slide_id: number | string
  slide_no: number
  title?: string
  prompt?: string
  page_type?: string
  content_handling?: string
  page_style?: string
  has_svg?: boolean
  status?: string
  qa_status?: string
  qa_status_field?: string
  generation_phase?: string
  reconstruction_status?: string
  generation_completed_at?: string
  restored_at?: string
  lock_updated_at?: string
  updated_at?: string
  last_error?: string
  review_score?: number | null
  review_usable_for_next_edit?: boolean | null
  review_pptx_editable?: boolean | null
  review_issue_tags?: string[]
  review_notes?: string
  review_updated_at?: string
  candidate?: { available?: boolean; stale?: boolean; generated_at?: string } | null
  [key: string]: unknown
}

export interface ProjectStatus {
  project?: string
  project_status?: string
  slides?: SlideState[]
  generation?: { api_key_configured?: boolean; [key: string]: unknown }
  reconstruction?: { enabled?: boolean; mode?: string; source_filename?: string }
  export?: Record<string, unknown>
  export_readiness?: Record<string, unknown>
  delivery_status?: string
  delivery_approved?: boolean
  delivery_blocked?: boolean
  artifact_created?: boolean
  hard_blockers?: string[]
  recommended_next_action?: { key?: string; label?: string; user_message?: string; detail?: string; disabled?: boolean; slide_id?: number | string; [key: string]: unknown }
  user_blocker?: { title?: string; message?: string; detail?: string; [key: string]: unknown }
  [key: string]: unknown
}

export interface TaskDetailResponse {
  task: WorkbenchTask
  project_status?: ProjectStatus
}

export interface Revision {
  revision_id?: string
  id?: string
  name?: string
  created_at?: string
  modified_at?: string
  title?: string
  prompt?: string
  version?: string
  [key: string]: unknown
}

export interface SlideDraft {
  page_type: string
  content_handling: string
  page_style: string
  title: string
  prompt: string
}

export interface SvgEditElement { target_id: string; kind: 'text' | 'shape' | 'group' | 'unsupported'; tag: string; editable: boolean }
export type SvgEditOperation = { type: 'update_text'; target_id: string; text: string } | { type: 'translate'; target_id: string; dx: number; dy: number }

const projectPath = (project: string) => `/api/projects/${encodeURIComponent(project)}`
const slidePath = (project: string, slideId: number | string) => `${projectPath(project)}/slides/${encodeURIComponent(String(slideId))}`

export function slidePreviewPath(project: string, slideId: number | string, version: string) {
  return `${slidePath(project, slideId)}/preview?v=${encodeURIComponent(version)}`
}

export function slideSvgPath(project: string, slideId: number | string) {
  return `${projectPath(project)}/svg?slide=${encodeURIComponent(String(slideId))}`
}

export function reconstructionSourcePath(project: string, slideId: number | string, version = '') {
  const path = `${projectPath(project)}/slides/${encodeURIComponent(String(slideId))}/source`
  return version ? `${path}?v=${encodeURIComponent(version)}` : path
}

export function reconstructVisualSlide(project: string, slideId: number | string, mode = 'auto') {
  return apiRequest<{ generated_slides?: number[]; observation_count?: number }>(
    `${slidePath(project, slideId)}/reconstruct`,
    { method: 'POST', body: JSON.stringify({ mode }), timeoutMs: 15 * 60 * 1000 },
  )
}

export async function getWorkbenchTask(taskId: string) {
  return apiRequest<TaskDetailResponse>(`/api/workbench/tasks/${encodeURIComponent(taskId)}`)
}

export function activateWorkbenchTask(taskId: string) {
  return apiRequest<{ task: WorkbenchTask }>(`/api/workbench/tasks/${encodeURIComponent(taskId)}/activate`, { method: 'POST', body: '{}' })
}

export function getProjectStatus(project: string) {
  return apiRequest<ProjectStatus>(`${projectPath(project)}/status`)
}

export function getProjectStatusLite(project: string) {
  return apiRequest<ProjectStatus>(`${projectPath(project)}/status-lite`)
}

export function getExportReadiness(project: string) {
  return apiRequest<Record<string, unknown>>(`${projectPath(project)}/export-readiness`)
}

export function appendSlide(project: string, draft: Partial<SlideDraft> = {}) {
  return apiRequest<{ slide_id: number | string }>(`${projectPath(project)}/slides`, {
    method: 'POST', body: JSON.stringify({ page_type: draft.page_type || 'content', content_handling: draft.content_handling || 'preserve', page_style: draft.page_style || 'business_simple', title: '', prompt: '' }),
  })
}

export function insertSlideAfter(project: string, slideId: number | string, draft: Partial<SlideDraft> = {}) {
  return apiRequest<{ slide_id: number | string }>(`${slidePath(project, slideId)}/insert-after`, {
    method: 'POST', body: JSON.stringify({ page_type: draft.page_type || 'content', content_handling: draft.content_handling || 'preserve', page_style: draft.page_style || 'business_simple', title: '', prompt: '' }),
  })
}

export function deleteSlide(project: string, slideId: number | string) {
  return apiRequest<{ selected_slide_id?: number | string }>(slidePath(project, slideId), { method: 'DELETE' })
}

export function reorderSlides(project: string, slideIds: Array<number | string>) {
  return apiRequest<{ slide_ids: Array<number | string> }>(`${projectPath(project)}/reorder-slides`, {
    method: 'POST', body: JSON.stringify({ slide_ids: slideIds }),
  })
}

export function saveSlideDraft(project: string, slideId: number | string, draft: SlideDraft) {
  return apiRequest<SlideDraft>(`${slidePath(project, slideId)}/draft`, { method: 'PATCH', body: JSON.stringify(draft) })
}

export function getSlideSvgEditState(project: string, slideId: number | string) {
  return apiRequest<{ slide_id: number | string; base_hash: string; elements: SvgEditElement[] }>(`${slidePath(project, slideId)}/svg-edit-state`)
}

export function patchSlideSvgElements(project: string, slideId: number | string, baseHash: string, operations: SvgEditOperation[]) {
  return apiRequest<{ slide_id: number | string; base_hash: string; revision: string; changed: boolean }>(`${slidePath(project, slideId)}/svg-elements`, {
    method: 'PATCH', body: JSON.stringify({ base_hash: baseHash, operations }),
  })
}

export function autoGenerateSlide(project: string, slideId: number | string, payload: Partial<SlideDraft> & { iteration_note?: string; candidate?: boolean }) {
  return apiRequest<Record<string, unknown>>(`${slidePath(project, slideId)}/auto-generate`, { method: 'POST', body: JSON.stringify(payload), timeoutMs: 15 * 60 * 1000 })
}

export function acceptSlideCandidate(project: string, slideId: number | string) {
  return apiRequest<Record<string, unknown>>(`${slidePath(project, slideId)}/candidate-accept`, { method: 'POST', body: '{}' })
}

export function rejectSlideCandidate(project: string, slideId: number | string) {
  return apiRequest<Record<string, unknown>>(`${slidePath(project, slideId)}/candidate-reject`, { method: 'POST', body: '{}' })
}

export function autoGenerateProject(project: string, payload: { max_workers?: number } = {}) {
  return apiRequest<Record<string, unknown>>(`${projectPath(project)}/auto-generate`, { method: 'POST', body: JSON.stringify(payload), timeoutMs: 15 * 60 * 1000 })
}

export function runSlideQa(project: string, slideId: number | string) {
  return apiRequest<Record<string, unknown>>(`${slidePath(project, slideId)}/qa`, { method: 'POST', body: '{}', timeoutMs: 15 * 60 * 1000 })
}

export function runProjectQa(project: string) {
  return apiRequest<Record<string, unknown>>(`${projectPath(project)}/qa`, { method: 'POST', body: '{}', timeoutMs: 15 * 60 * 1000 })
}

export async function getSlideRevisions(project: string, slideId: number | string) {
  return apiRequest<{ slide_id: number | string; revisions: Revision[] }>(`${slidePath(project, slideId)}/revisions`)
}

export function restoreSlideRevision(project: string, slideId: number | string, revisionId: string) {
  return apiRequest<Record<string, unknown>>(`${slidePath(project, slideId)}/restore-revision`, { method: 'POST', body: JSON.stringify({ revision_name: revisionId }) })
}

export function submitSlideReview(project: string, slideId: number | string, review: Record<string, unknown>) {
  return apiRequest<Record<string, unknown>>(`${slidePath(project, slideId)}/review`, { method: 'POST', body: JSON.stringify(review) })
}

export function finalizeProject(project: string, payload: Record<string, unknown> = { fresh: false }) {
  return apiRequest<Record<string, unknown>>(`${projectPath(project)}/finalize`, { method: 'POST', body: JSON.stringify(payload), timeoutMs: 15 * 60 * 1000 })
}

async function binaryDownload(path: string, filenameFallback: string): Promise<{ blob: Blob; filename: string }> {
  let response: Response
  try {
    response = await fetch(path, { headers: { Accept: 'application/vnd.openxmlformats-officedocument.presentationml.presentation' } })
  } catch (cause) {
    throw new ApiError(cause instanceof Error ? cause.message : '文件下载失败。', { status: 0, code: 'NETWORK_ERROR', cause })
  }
  if (!response.ok) {
    const text = await response.text().catch(() => '')
    let payload: unknown
    try { payload = JSON.parse(text) } catch { payload = undefined }
    const envelope = payload as ApiEnvelope | undefined
    throw new ApiError(envelope?.message || text || `HTTP ${response.status}`, {
      status: response.status,
      code: envelope?.error?.code || 'HTTP_ERROR',
      context: envelope?.error?.context,
      payload,
    })
  }
  const blob = await response.blob()
  if (!blob.size) throw new ApiError('下载文件为空，请重新生成后再试。', { status: response.status, code: 'EMPTY_DOWNLOAD' })
  const disposition = response.headers.get('content-disposition') || ''
  const filename = disposition.match(/filename\*?=(?:UTF-8''|\")?([^\";]+)/i)?.[1]
  return { blob, filename: filename ? decodeURIComponent(filename.replace(/\"/g, '')) : filenameFallback }
}

export async function downloadProjectPptx(project: string) {
  const result = await binaryDownload(`${projectPath(project)}/export-pptx`, `${project}.pptx`)
  saveBlob(result.blob, result.filename)
  return result
}

export async function downloadSlidePptx(project: string, slideId: number | string) {
  const path = `${slidePath(project, slideId)}/export-pptx`
  await apiRequest(path, { method: 'POST', body: '{}' })
  const result = await binaryDownload(`${path}?_=${Date.now()}`, `${project}-slide-${slideId}.pptx`)
  saveBlob(result.blob, result.filename)
  return result
}

function saveBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = filename
  anchor.click()
  setTimeout(() => URL.revokeObjectURL(url), 0)
}
