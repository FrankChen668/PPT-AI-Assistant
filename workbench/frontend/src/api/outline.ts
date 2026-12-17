import { apiRequest } from './client'
import type { CreateTaskPayload, CreatedTask } from './tasks'

export interface OutlineSlide {
  id?: number | string
  title: string
  body: string
  prompt?: string
  claims: string[]
  claim_boundary: string
  acceptance_criteria: string[]
  narrative_intent: string
  visual_intent?: string
  content?: Record<string, string>
  source_refs: string[]
}

export interface GeneratedOutline {
  deck_thesis: string
  slides: OutlineSlide[]
  page_count: number
  claim_boundary_defaulted_count: number
}

export interface OutlineConfirmPayload extends CreateTaskPayload {
  raw_prompt: string
  deck_thesis: string
  slides: OutlineSlide[]
}

export function generateOutline(payload: CreateTaskPayload) {
  return apiRequest<GeneratedOutline>('/api/outline/generate', { method: 'POST', body: JSON.stringify(payload) })
}

export function confirmOutline(payload: OutlineConfirmPayload) {
  return apiRequest<CreatedTask>('/api/outline/confirm', { method: 'POST', body: JSON.stringify(payload) })
}

export function invalidateOutlineEvidenceForEdit(slide: Partial<OutlineSlide>, field: string) {
  if (field === 'title' || field === 'body' || field === 'support' || field.startsWith('claims:')) slide.source_refs = []
  if (field === 'claims:0') slide.claim_boundary = 'open'
}

export function outlineReviewEntries(slide: Partial<OutlineSlide>) {
  const entries: { label: string; value: string }[] = []
  const intent = String(slide.narrative_intent || '').trim()
  const boundary = String(slide.claim_boundary || '').trim()
  const refs = Array.isArray(slide.source_refs) ? slide.source_refs.filter((item) => typeof item === 'string').map((item) => item.trim()).filter(Boolean) : []
  if (intent) entries.push({ label: '页面作用', value: intent })
  if (boundary) entries.push({ label: '结论边界', value: boundary })
  entries.push({ label: '依据来源', value: refs.length ? refs.join('、') : '未标注' })
  return entries
}

export function outlineBoundaryNoticeText(count: number) {
  return Number.isInteger(count) && count > 0
    ? `本次生成的大纲有 ${count} 页的结论边界由系统补为 open（模型未给出或取值非法），请人工确认这些页的结论强度。`
    : ''
}

export function newOutlineSlide(id: number): OutlineSlide {
  return { id, title: '', body: '', prompt: '', claims: [''], claim_boundary: 'open', acceptance_criteria: [], narrative_intent: '', visual_intent: '', content: {}, source_refs: [] }
}
