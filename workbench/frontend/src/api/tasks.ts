import { apiRequest, type ApiEnvelope } from './client'

export interface WorkbenchTask {
  id: string
  title?: string
  topic?: string
  task_title?: string
  project_name?: string
  user_prompt?: string
  workflow_mode?: string
  status?: string
  project_status?: string
  export_status?: string
  recommended_action?: string
  slide_count?: number
  updated_at?: string
}

export interface CreateTaskPayload {
  prompt: string
  deck_type: 'single' | 'multi'
  page_count: number
  scene: string
  style_profile: string
  palette_id: string
  polish_effort: 'fast' | 'balanced'
  template_mode: string
  selected_template_id: string
  workflow_mode: 'prompt_deck' | 'document_deck'
  source_inputs: string[]
}

export interface CreatedTask {
  project?: string
  task_id: string
  task_title?: string
  workflow_mode?: string
  page_count?: number
}

export interface VisualSourcePage {
  page_no: number
  width_px: number
  height_px: number
  source_hash: string
  asset_regions: number[][]
  preview_url: string
}

export interface VisualUpload {
  upload_id: string
  filename: string
  page_count: number
  source_hash: string
  pages: VisualSourcePage[]
}

export interface VisualModelInfo { available: boolean; provider: string; model: string; message?: string }

export interface ProjectStatus {
  generation?: { api_key_configured?: boolean }
}

export async function listTasks() {
  const response = await apiRequest<{ tasks: WorkbenchTask[] }>('/api/workbench/tasks')
  return response.data?.tasks ?? []
}

export function createTask(payload: CreateTaskPayload) {
  return apiRequest<CreatedTask>('/api/workbench/tasks', { method: 'POST', body: JSON.stringify(payload) })
}

export function activateTask(id: string) {
  return apiRequest<{ task: WorkbenchTask }>(`/api/workbench/tasks/${encodeURIComponent(id)}/activate`, { method: 'POST', body: '{}' })
}

export function archiveTask(id: string) {
  return apiRequest<{ task: WorkbenchTask }>(`/api/workbench/tasks/${encodeURIComponent(id)}/archive`, { method: 'POST', body: '{}' })
}

export function deleteTaskRecoverably(id: string) {
  return apiRequest(`/api/workbench/tasks/${encodeURIComponent(id)}/delete`, { method: 'POST', body: '{}' })
}

export function purgeTask(id: string) {
  return apiRequest(`/api/workbench/tasks/${encodeURIComponent(id)}`, { method: 'DELETE' })
}

export function uploadDocument(filename: string, contentBase64: string) {
  return apiRequest<{ filename: string; size_bytes: number; source_path: string; relative_path?: string }>(
    '/api/workbench/uploads',
    { method: 'POST', body: JSON.stringify({ filename, content_base64: contentBase64 }) },
  )
}

export function uploadVisualSource(filename: string, contentBase64: string) {
  return apiRequest<VisualUpload>('/api/workbench/reconstruction/uploads', {
    method: 'POST', body: JSON.stringify({ filename, content_base64: contentBase64 }), timeoutMs: 120_000,
  })
}

export function getVisualModel() {
  return apiRequest<VisualModelInfo>('/api/workbench/reconstruction/model')
}

export function startVisualReplica(uploadId: string, mode: 'auto' | 'editable_first' | 'fidelity_first') {
  return apiRequest<CreatedTask & { page_count: number; model?: string }>('/api/workbench/reconstruction/start', {
    method: 'POST', body: JSON.stringify({ upload_id: uploadId, mode }), timeoutMs: 120_000,
  })
}

export function getProjectStatus(project: string) {
  return apiRequest<ProjectStatus>(`/api/projects/${encodeURIComponent(project)}/status`)
}

export function autoGenerateProject(project: string) {
  return apiRequest<{ generated_slides?: (number | string)[] }>(`/api/projects/${encodeURIComponent(project)}/auto-generate`, { method: 'POST', body: '{}', timeoutMs: 15 * 60 * 1000 })
}

export function reviewGeneratedSlide(project: string, slideId: number | string) {
  return apiRequest(`/api/projects/${encodeURIComponent(project)}/slides/${encodeURIComponent(String(slideId))}/qa`, { method: 'POST', body: '{}', timeoutMs: 15 * 60 * 1000 })
}

export type TaskListResponse = ApiEnvelope<{ tasks: WorkbenchTask[] }>
