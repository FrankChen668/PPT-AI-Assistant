import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { ApiError } from '@/api/client'
import {
  activateWorkbenchTask, appendSlide, autoGenerateSlide, deleteSlide, getExportReadiness,
  acceptSlideCandidate, getProjectStatus, getProjectStatusLite, getSlideRevisions, getWorkbenchTask,
  insertSlideAfter, reorderSlides, restoreSlideRevision, runSlideQa, saveSlideDraft, submitSlideReview,
  rejectSlideCandidate,
} from '@/api/slides'
import type { ProjectStatus, Revision, SlideDraft, SlideState } from '@/api/slides'
import { slidePreviewVersion } from '@/lib/previewState'
import { useToastStore } from '@/stores/toast'

const idKey = (id: number | string) => String(id)
const sortedSlides = (slides: SlideState[] = []) => [...slides].sort((a, b) => Number(a.slide_no) - Number(b.slide_no))
const activeServerPhases = new Set(['queued', 'starting', 'running', 'retrying'])

interface QueueEntry { id: number | string; key: string; run: () => Promise<void>; resolve: (value: unknown) => void; reject: (reason?: unknown) => void }
interface SlideGenerationRequest { draft?: SlideDraft; iterationNote?: string; candidate?: boolean }

export const useTaskDetailStore = defineStore('taskDetail', () => {
  const toast = useToastStore()
  const task = ref<Record<string, unknown> | null>(null)
  const taskId = ref('')
  const project = ref('')
  const status = ref<ProjectStatus | null>(null)
  const readiness = ref<Record<string, unknown> | null>(null)
  const selectedSlideId = ref<number | string | null>(null)
  const revisions = ref<Revision[]>([])
  const loading = ref(false)
  const actionBusy = ref(false)
  const activeGenerationIds = ref<string[]>([])
  const queuedGenerationIds = ref<string[]>([])
  const batchPausedReason = ref('')
  const invalidatedSlideIds = ref<string[]>([])
  const exportInvalidated = ref(false)
  const localPreviewRevision = ref<Record<string, number>>({})
  const slides = computed(() => sortedSlides(status.value?.slides))
  const selectedSlide = computed(() => slides.value.find((slide) => idKey(slide.slide_id) === idKey(selectedSlideId.value ?? '')) ?? null)
  const canMutate = computed(() => Boolean(project.value && status.value?.project_status !== 'missing'))

  let contextToken = 0
  let statusSequence = 0
  let revisionSequence = 0
  let activeCount = 0
  const generationPromises = new Map<string, Promise<unknown>>()
  const generationQueue: QueueEntry[] = []

  function currentContext(token: number, projectName: string) { return token === contextToken && project.value === projectName }
  function generationKey(id: number | string) { return `${project.value}:${idKey(id)}` }
  function isSlideGenerating(id: number | string) { const key = generationKey(id); return activeGenerationIds.value.includes(key) || queuedGenerationIds.value.includes(key) }
  function requireProject() {
    if (!project.value) throw new Error('请先打开一个任务。')
    if (status.value?.project_status === 'missing') throw new Error('项目文件缺失，无法继续编辑。')
    return project.value
  }

  async function openTask(id: string) {
    const token = ++contextToken
    statusSequence += 1
    revisionSequence += 1
    taskId.value = id
    task.value = null
    project.value = ''
    status.value = null
    readiness.value = null
    selectedSlideId.value = null
    revisions.value = []
    invalidatedSlideIds.value = []
    exportInvalidated.value = false
    localPreviewRevision.value = {}
    loading.value = true
    try {
      const taskResponse = await getWorkbenchTask(id)
      if (token !== contextToken) return
      const taskData = taskResponse.data?.task as Record<string, unknown> | undefined
      task.value = taskData ?? null
      project.value = String(taskData?.project_name || taskResponse.data?.project_status?.project || '')
      if (!project.value) throw new Error('任务没有关联项目。')
      await activateWorkbenchTask(id)
      if (token !== contextToken) return
      const projectName = project.value
      const [statusResult, readinessResult] = await Promise.allSettled([getProjectStatus(projectName), getExportReadiness(projectName)])
      if (!currentContext(token, projectName)) return
      if (statusResult.status === 'rejected') throw statusResult.reason
      status.value = statusResult.value.data ?? {}
      readiness.value = readinessResult.status === 'fulfilled' ? readinessResult.value.data ?? null : status.value.export_readiness ?? null
      selectedSlideId.value = slides.value[0]?.slide_id ?? null
    } catch (error) {
      if (token === contextToken) toast.show(errorMessage(error), 'error')
      throw error
    } finally {
      if (token === contextToken) loading.value = false
    }
  }

  async function refreshStatus(lite = false) {
    const projectName = project.value
    if (!projectName) return null
    const token = contextToken
    const sequence = ++statusSequence
    const response = lite ? await getProjectStatusLite(projectName) : await getProjectStatus(projectName)
    if (!currentContext(token, projectName) || sequence !== statusSequence) return null
    const incoming = response.data ?? {}
    if (lite && status.value) {
      const previous = new Map((status.value.slides ?? []).map((slide) => [idKey(slide.slide_id), slide]))
      status.value = {
        ...status.value,
        ...incoming,
        slides: sortedSlides((incoming.slides ?? []).map((slide) => ({ ...previous.get(idKey(slide.slide_id)), ...slide }))),
      }
    } else {
      status.value = incoming
      if (readiness.value) status.value.export_readiness = readiness.value
    }
    return status.value
  }

  async function refreshReadiness() {
    const projectName = project.value
    if (!projectName) return null
    const token = contextToken
    const response = await getExportReadiness(projectName)
    if (!currentContext(token, projectName)) return null
    readiness.value = response.data ?? null
    return readiness.value
  }

  function selectSlide(id: number | string) {
    if (slides.value.some((slide) => idKey(slide.slide_id) === idKey(id))) selectedSlideId.value = id
  }

  function slideNoById(id: number | string) { return slides.value.find((slide) => idKey(slide.slide_id) === idKey(id))?.slide_no }
  function slideIdByNo(no: number) { return slides.value.find((slide) => Number(slide.slide_no) === no)?.slide_id }
  function previewVersion(slide: SlideState) { return slidePreviewVersion(slide, localPreviewRevision.value[idKey(slide.slide_id)] ?? 0) }

  async function loadRevisions(id: number | string = selectedSlideId.value ?? '') {
    const projectName = requireProject()
    if (id === '') { revisions.value = []; return [] }
    const token = contextToken
    const sequence = ++revisionSequence
    const response = await getSlideRevisions(projectName, id)
    if (!currentContext(token, projectName) || sequence !== revisionSequence || idKey(selectedSlideId.value ?? '') !== idKey(id)) return []
    revisions.value = response.data?.revisions ?? []
    return revisions.value
  }

  function invalidateDelivery(id: number | string, refreshPreview = false) {
    const key = idKey(id)
    if (!invalidatedSlideIds.value.includes(key)) invalidatedSlideIds.value.push(key)
    exportInvalidated.value = true
    if (refreshPreview) localPreviewRevision.value[key] = (localPreviewRevision.value[key] ?? 0) + 1
  }

  function markDeliveryCurrent() {
    invalidatedSlideIds.value = []
    exportInvalidated.value = false
  }

  function markExportStale() { exportInvalidated.value = true }

  async function addSlide(insertAfter = false) {
    const projectName = requireProject()
    if (status.value?.deck_type === 'single' && status.value?.workflow_mode === 'single_page') throw new Error('单页任务只能保留 1 页。需要多页 PPT 时，请新建多页任务。')
    const response = insertAfter && selectedSlideId.value != null
      ? await insertSlideAfter(projectName, selectedSlideId.value)
      : await appendSlide(projectName)
    const newId = response.data?.slide_id
    await refreshStatus()
    if (newId != null) selectSlide(newId)
    revisions.value = []
    return newId
  }

  async function removeSlide(id: number | string) {
    const projectName = requireProject()
    const oldSlides = slides.value
    if (oldSlides.length <= 1) throw new Error('至少保留一页，不能删除当前唯一页面。')
    const oldIndex = oldSlides.findIndex((slide) => idKey(slide.slide_id) === idKey(id))
    const token = contextToken
    const result = await deleteSlide(projectName, id)
    if (!currentContext(token, projectName)) return
    const safeId = result.data?.selected_slide_id
    const fallback = oldIndex > 0 ? oldSlides[oldIndex - 1]?.slide_id : oldSlides[1]?.slide_id
    if (idKey(selectedSlideId.value ?? '') === idKey(id)) selectedSlideId.value = safeId ?? fallback ?? null
    await refreshStatus()
    if (selectedSlideId.value != null && !slides.value.some((slide) => idKey(slide.slide_id) === idKey(selectedSlideId.value!))) selectedSlideId.value = slides.value[0]?.slide_id ?? null
    revisions.value = []
  }

  async function moveSlide(id: number | string, delta: number) {
    const projectName = requireProject()
    const order = slides.value.map((slide) => slide.slide_id)
    const index = order.findIndex((item) => idKey(item) === idKey(id))
    const destination = index + delta
    if (index < 0 || destination < 0 || destination >= order.length) return
    order.splice(index, 1)
    order.splice(destination, 0, id)
    const token = contextToken
    await reorderSlides(projectName, order)
    if (!currentContext(token, projectName)) return
    selectedSlideId.value = id
    invalidateDelivery(id)
    await refreshStatus()
    revisions.value = []
  }

  async function saveDraft(id: number | string, draft: SlideDraft) {
    const projectName = requireProject()
    const token = contextToken
    await saveSlideDraft(projectName, id, draft)
    if (!currentContext(token, projectName)) return
    invalidateDelivery(id)
    await refreshStatus()
    toast.show('页面草稿已保存。')
  }

  async function qaSlide(id: number | string) {
    const projectName = requireProject()
    const token = contextToken
    const result = await runSlideQa(projectName, id)
    if (!currentContext(token, projectName)) return result
    await refreshStatus()
    return result
  }

  function drainGenerationQueue() {
    while (activeCount < 3 && generationQueue.length) {
      const entry = generationQueue.shift()!
      queuedGenerationIds.value = queuedGenerationIds.value.filter((value) => value !== entry.key)
      activeCount += 1
      activeGenerationIds.value = [...activeGenerationIds.value, entry.key]
      void entry.run().then(entry.resolve, entry.reject).finally(() => {
        activeCount -= 1
        activeGenerationIds.value = activeGenerationIds.value.filter((value) => value !== entry.key)
        generationPromises.delete(entry.key)
        drainGenerationQueue()
      })
    }
  }

  async function generateSlide(slideId: number | string, request: string | SlideGenerationRequest = '') {
    const projectName = requireProject()
    const id = idKey(slideId)
    const key = `${projectName}:${id}`
    const existing = generationPromises.get(key)
    if (existing) return existing
    const token = contextToken
    let resolvePromise!: (value: unknown) => void
    let rejectPromise!: (reason?: unknown) => void
    const promise = new Promise<unknown>((resolve, reject) => { resolvePromise = resolve; rejectPromise = reject })
    generationPromises.set(key, promise)
    queuedGenerationIds.value = [...queuedGenerationIds.value, key]
    generationQueue.push({
      id,
      key,
      resolve: resolvePromise,
      reject: rejectPromise,
      run: async () => {
        if (!currentContext(token, projectName)) return
        const slide = slides.value.find((item) => idKey(item.slide_id) === id)
        if (!slide) throw new Error('页面已不存在，请重新打开作品。')
        const generation = typeof request === 'string' ? { iterationNote: request } : request
        const draft = generation.draft
        const payload = {
          page_type: draft?.page_type || slide.page_type || 'content',
          content_handling: draft?.content_handling || slide.content_handling || 'preserve',
          page_style: draft?.page_style || slide.page_style || 'business_simple',
          title: draft?.title ?? slide.title ?? '',
          prompt: draft?.prompt ?? slide.prompt ?? '',
          iteration_note: generation.iterationNote || '',
          ...(generation.candidate ? { candidate: true } : {}),
        }
        try { await autoGenerateSlide(projectName, id, payload) }
        catch (error) {
          if (currentContext(token, projectName)) await refreshStatus()
          throw error
        }
        if (!currentContext(token, projectName)) return
        if (generation.candidate) {
          await refreshStatus()
        } else {
          invalidateDelivery(id, true)
          await refreshStatus()
          await qaSlide(id)
        }
        toast.show(generation.candidate ? `第 ${slideNoById(id) ?? ''} 页候选版本已生成。` : `第 ${slideNoById(id) ?? ''} 页已完成生成与检查。`)
      },
    })
    drainGenerationQueue()
    return promise
  }

  function isStaleGenerating(slide: SlideState) {
    return (activeServerPhases.has(String(slide.generation_phase || '').toLowerCase()) || slide.status === 'generating' || slide.status === 'qa_running' || slide.qa_status === 'running')
      && !isSlideGenerating(slide.slide_id)
  }

  async function recoverStaleGeneration(id: number | string) {
    await refreshStatus(true)
    const slide = slides.value.find((item) => idKey(item.slide_id) === idKey(id))
    if (!String(slide?.prompt || '').trim()) throw new Error('此页还没有生成提示词，请先补全完整草稿。')
    return generateSlide(id)
  }

  async function generateMissingPages() {
    requireProject()
    batchPausedReason.value = ''
    const candidates = slides.value.filter((slide) => !slide.has_svg && String(slide.prompt || '').trim())
    let cursor = 0
    let failures = 0
    let consecutive = 0
    const stop = () => consecutive >= 3 || failures >= 5 || (failures >= 3 && failures / Math.max(cursor, 1) > 0.1)
    const worker = async () => {
      while (cursor < candidates.length && !stop()) {
        const slide = candidates[cursor++]
        try { await generateSlide(slide.slide_id); consecutive = 0 }
        catch (error) {
          failures += 1
          consecutive += 1
          batchPausedReason.value = errorMessage(error)
        }
      }
    }
    await Promise.all(Array.from({ length: Math.min(3, candidates.length) }, worker))
    if (stop()) toast.show(`批量生成已暂停：${batchPausedReason.value || '连续失败达到保护阈值。'}`, 'error')
    else if (candidates.length) toast.show('缺页生成队列已完成。')
    return { total: candidates.length, failures, paused: stop() }
  }

  async function restoreRevision(id: number | string, revision: Revision) {
    const projectName = requireProject()
    const revisionId = String(revision.name || revision.revision_id || revision.id || '')
    if (!revisionId) throw new Error('版本缺少可恢复的 ID。')
    const token = contextToken
    await restoreSlideRevision(projectName, id, revisionId)
    if (!currentContext(token, projectName)) return
    invalidateDelivery(id, true)
    await refreshStatus()
    await loadRevisions(id)
    toast.show('已恢复此版本；旧 QA 与导出状态已失效。')
  }

  async function acceptCandidate(id: number | string) {
    const projectName = requireProject()
    const token = contextToken
    await acceptSlideCandidate(projectName, id)
    if (!currentContext(token, projectName)) return
    invalidateDelivery(id, true)
    await Promise.all([refreshStatus(), refreshReadiness(), loadRevisions(id)])
    toast.show('已采用候选版本；页面检查和导出已更新。')
  }

  async function rejectCandidate(id: number | string) {
    const projectName = requireProject()
    const token = contextToken
    await rejectSlideCandidate(projectName, id)
    if (!currentContext(token, projectName)) return
    await refreshStatus()
    toast.show('已放弃候选版本，原页面保持不变。')
  }

  async function saveReview(id: number | string, review: Record<string, unknown>) {
    const projectName = requireProject()
    await submitSlideReview(projectName, id, review)
    await Promise.all([refreshStatus(), refreshReadiness()])
    toast.show('人工复核已保存。')
  }

  function slideState(slide: SlideState) {
    if (queuedGenerationIds.value.includes(generationKey(slide.slide_id))) return { key: 'waiting', label: '等待中' }
    if (isSlideGenerating(slide.slide_id) || activeServerPhases.has(String(slide.generation_phase || '').toLowerCase()) || slide.status === 'qa_running' || slide.qa_status === 'running') return { key: 'generating', label: '生成中' }
    if (slide.last_error || slide.status === 'failed' || slide.qa_status === 'failed') return { key: 'failed', label: '生成失败' }
    return slide.has_svg ? { key: 'ready', label: '已生成' } : { key: 'empty', label: '待生成' }
  }

  function reset() {
    contextToken += 1
    statusSequence += 1
    revisionSequence += 1
    task.value = null; taskId.value = ''; project.value = ''; status.value = null; readiness.value = null
    selectedSlideId.value = null; revisions.value = []; activeGenerationIds.value = []; queuedGenerationIds.value = []
    invalidatedSlideIds.value = []; exportInvalidated.value = false; localPreviewRevision.value = {}
  }

  return {
    task, taskId, project, status, readiness, selectedSlideId, selectedSlide, revisions, slides, loading, actionBusy,
    activeGenerationIds, queuedGenerationIds, batchPausedReason, invalidatedSlideIds, exportInvalidated, localPreviewRevision,
    canMutate, openTask, refreshStatus, refreshReadiness, markDeliveryCurrent, markExportStale, selectSlide, slideNoById, slideIdByNo, previewVersion, isSlideGenerating,
    loadRevisions, addSlide, removeSlide, moveSlide, saveDraft, qaSlide, generateSlide, isStaleGenerating, recoverStaleGeneration,
    generateMissingPages, restoreRevision, acceptCandidate, rejectCandidate, saveReview, slideState, invalidateDelivery, reset,
  }
})

export function errorMessage(error: unknown) {
  if (error instanceof ApiError && error.status === 409) return error.message || '操作与当前生成状态冲突，请稍后重试。'
  return error instanceof Error ? error.message : '操作失败，请稍后重试。'
}
