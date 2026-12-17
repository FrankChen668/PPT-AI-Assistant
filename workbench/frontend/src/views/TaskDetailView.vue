<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { ArrowLeft, PanelRightOpen } from 'lucide-vue-next'
import { ApiError } from '@/api/client'
import { downloadProjectPptx, downloadSlidePptx, finalizeProject, reconstructionSourcePath, reconstructVisualSlide } from '@/api/slides'
import { Button } from '@/components/ui/button'
import SlideEditBar from '@/components/task-detail/SlideEditBar.vue'
import SlideInspector from '@/components/task-detail/SlideInspector.vue'
import SlidePreviewCanvas from '@/components/task-detail/SlidePreviewCanvas.vue'
import SlideRail from '@/components/task-detail/SlideRail.vue'
import SlideshowOverlay from '@/components/task-detail/SlideshowOverlay.vue'
import { useTaskDetailStore, errorMessage } from '@/stores/taskDetail'
import { useRecentTasksStore } from '@/stores/recentTasks'
import { useToastStore } from '@/stores/toast'
import { formatDeliveryBlockers } from '@/lib/deliveryBlockers'

const props = defineProps<{ id?: string }>()
const route = useRoute()
const router = useRouter()
const store = useTaskDetailStore()
const recentTasks = useRecentTasksStore()
const toast = useToastStore()
const inspectorOpen = ref(false)
const slideshowOpen = ref(false)
const exportBusy = ref(false)
const operationBusy = ref(false)
const candidatePreview = ref(false)
const candidateConflict = ref(false)
const sourceCompareOpen = ref(false)
let pollTimer: ReturnType<typeof setInterval> | undefined

const taskTitle = computed(() => String(store.task?.title || store.task?.topic || store.task?.task_title || store.task?.project_name || store.project || '未命名作品'))
const missingProject = computed(() => store.status?.project_status === 'missing')
const generationState = computed(() => store.selectedSlide ? store.slideState(store.selectedSlide) : { key: 'empty', label: '选择页面' })
const exportInfo = computed(() => (store.status?.export || {}) as Record<string, unknown>)
const canDownloadWithNotes = computed(() => exportInfo.value.status === 'review_required' && store.status?.delivery_status === 'downloadable_with_notes' && store.status?.artifact_created === true && store.status?.delivery_blocked === false)
const downloadable = computed(() => (store.status?.delivery_approved === true || canDownloadWithNotes.value) && !store.exportInvalidated)
const exportLabel = computed(() => exportBusy.value ? '正在准备…' : '导出 PPTX')
const reconstruction = computed(() => store.status?.reconstruction as { enabled?: boolean; mode?: string } | undefined)
const isReconstruction = computed(() => reconstruction.value?.enabled === true)
const sourcePreview = computed(() => store.project && store.selectedSlide
  ? reconstructionSourcePath(store.project, store.selectedSlide.slide_id, store.previewVersion(store.selectedSlide))
  : '')
const blocker = computed(() => {
  if (missingProject.value) return '作品文件缺失，暂时无法导出。'
  const hardBlockers = store.status?.hard_blockers
  if (store.status?.delivery_blocked && hardBlockers?.length) return formatDeliveryBlockers(hardBlockers)
  const reasons = store.readiness?.reasons
  if (store.readiness?.ready === false && Array.isArray(reasons) && reasons.length) return String(reasons[0])
  return ''
})

async function runOperation(action: () => Promise<unknown>, success?: string) {
  if (operationBusy.value) return
  operationBusy.value = true
  try { await action(); if (success) toast.show(success) }
  catch (error) { toast.show(errorMessage(error), 'error') }
  finally { operationBusy.value = false }
}

async function doExport() {
  if (!store.project || missingProject.value || exportBusy.value) return
  exportBusy.value = true
  try {
    if (!downloadable.value) {
      const response = await finalizeProject(store.project, { fresh: false })
      await Promise.all([store.refreshStatus(), store.refreshReadiness()])
      store.markDeliveryCurrent()
      if (response.data?.finalize_status === 'review_required' && !store.status?.delivery_blocked) toast.show('PPTX 已生成，含待复核说明。')
    }
    if (downloadable.value) {
      await downloadProjectPptx(store.project)
      toast.show(canDownloadWithNotes.value ? '已开始下载 PPTX（含复核说明）。' : '已开始下载 PPTX。')
    } else if (!store.status?.delivery_blocked) toast.show('暂时无法导出，请检查页面提示。', 'error')
    else toast.show(blocker.value || '当前内容尚未通过导出检查。', 'error')
  } catch (error) {
    if (error instanceof ApiError && error.status === 409) {
      const stale = /stale|过期/i.test(`${error.code} ${error.message}`)
      if (stale) store.markExportStale()
      toast.show(stale ? '旧版 PPTX 已过期，请重新生成后下载。' : `导出未完成：${error.message}`, 'error')
      await store.refreshStatus()
    } else toast.show(errorMessage(error), 'error')
  } finally { exportBusy.value = false }
}

async function doSlideDownload() {
  if (!store.selectedSlide || !store.project) return
  try { await downloadSlidePptx(store.project, store.selectedSlide.slide_id); toast.show('已开始下载本页 PPTX。') }
  catch (error) {
    if (error instanceof ApiError && error.status === 409) toast.show('本页导出文件已过期，请重新导出。', 'error')
    else toast.show(errorMessage(error), 'error')
  }
}

async function retryReconstruction() {
  const slide = store.selectedSlide
  if (!slide || !store.project || !isReconstruction.value) return
  await runOperation(async () => {
    await reconstructVisualSlide(store.project!, slide.slide_id, reconstruction.value?.mode || 'auto')
    await Promise.all([store.refreshStatus(), store.refreshReadiness()])
  }, `第 ${slide.slide_no} 页复刻已完成。`)
}

async function openHistory() {
  if (!store.selectedSlide) return
  inspectorOpen.value = true
  await runOperation(() => store.loadRevisions(store.selectedSlide!.slide_id))
}

async function deleteCurrentSlide() {
  const slide = store.selectedSlide
  if (!slide || !window.confirm(`确定删除第 ${slide.slide_no} 页？`)) return
  await runOperation(() => store.removeSlide(slide.slide_id), '本页已删除。')
}

async function acceptCandidate() {
  const slide = store.selectedSlide
  if (!slide) return
  candidatePreview.value = false
  try {
    await store.acceptCandidate(slide.slide_id)
    candidateConflict.value = false
  } catch (error) {
    if (error instanceof ApiError && error.code === 'candidate_base_conflict') {
      candidateConflict.value = true
      await store.refreshStatus()
      toast.show('页面已更新，请放弃候选版后基于最新版重试。', 'error')
    } else toast.show(errorMessage(error), 'error')
  }
}

async function rejectCandidate() {
  if (!store.selectedSlide) return
  await runOperation(async () => {
    await store.rejectCandidate(store.selectedSlide!.slide_id)
    candidatePreview.value = false
    candidateConflict.value = false
  })
}

function onCanvasEdited() {
  const slide = store.selectedSlide
  if (!slide) return
  store.invalidateDelivery(slide.slide_id, true)
  void Promise.all([store.refreshStatus(), store.refreshReadiness()])
  toast.show('页面已保存，旧检查和导出已失效。')
}

function onCanvasConflict() {
  const slide = store.selectedSlide
  if (!slide) return
  store.invalidateDelivery(slide.slide_id, true)
  void store.refreshStatus()
}

async function routeAction() {
  await router.push('/settings/models')
}

async function loadCurrentTask(id?: string) {
  const taskId = id || String(route.params.id || '')
  if (!taskId) return
  try { await store.openTask(taskId) }
  catch { /* Store emits a user-facing error. */ }
}

watch(() => props.id || String(route.params.id || ''), (id) => { void loadCurrentTask(id) }, { immediate: true })
watch(() => store.task, (task) => {
  if (!task) return
  const id = String(task.id || props.id || route.params.id || '')
  if (id) recentTasks.remember(id, {
    title: typeof task.title === 'string' ? task.title : undefined,
    topic: typeof task.topic === 'string' ? task.topic : undefined,
    task_title: typeof task.task_title === 'string' ? task.task_title : undefined,
    project_name: typeof task.project_name === 'string' ? task.project_name : undefined,
  })
}, { immediate: true })
watch(() => store.selectedSlideId, (id) => {
  candidateConflict.value = false
  sourceCompareOpen.value = false
  candidatePreview.value = Boolean(store.selectedSlide?.candidate?.available)
  if (id != null && store.project) void store.loadRevisions(id).catch((error) => toast.show(errorMessage(error), 'error'))
})
watch(() => store.selectedSlide?.candidate?.available, (available) => {
  candidatePreview.value = Boolean(available)
  if (!available) candidateConflict.value = false
})
watch(() => store.project, (project) => {
  if (pollTimer) clearInterval(pollTimer)
  if (project) pollTimer = setInterval(() => { void store.refreshStatus(true).catch((error) => toast.show(errorMessage(error), 'error')) }, 1800)
}, { immediate: true })
onBeforeUnmount(() => { if (pollTimer) clearInterval(pollTimer); store.reset() })
</script>

<template>
  <section class="detail-page" aria-label="作品编辑">
    <header class="task-header">
      <div class="task-heading"><RouterLink to="/" aria-label="返回工作区"><ArrowLeft /></RouterLink><h1>{{ taskTitle }}</h1></div>
      <div class="header-actions">
        <Button v-if="isReconstruction" class="page-info-toggle" variant="outline" size="sm" :aria-pressed="sourceCompareOpen" @click="sourceCompareOpen = !sourceCompareOpen">{{ sourceCompareOpen ? '关闭原图对照' : '原图对照' }}</Button>
        <Button class="page-info-toggle" variant="outline" size="sm" :aria-expanded="inspectorOpen" @click="inspectorOpen = !inspectorOpen"><PanelRightOpen />{{ inspectorOpen ? '收起信息' : '页面信息' }}</Button>
        <details class="page-menu">
          <summary aria-label="本页菜单">···</summary>
          <div class="page-menu-items">
            <button type="button" :disabled="!store.selectedSlide" @click="openHistory">版本历史</button>
            <button type="button" :disabled="!store.selectedSlide?.has_svg || operationBusy" @click="doSlideDownload">导出本页</button>
            <button type="button" class="danger-action" :disabled="!store.selectedSlide || operationBusy || store.slides.length <= 1" @click="deleteCurrentSlide">删除本页</button>
          </div>
        </details>
        <Button :disabled="!store.project || missingProject || exportBusy" @click="doExport">{{ exportLabel }}</Button>
      </div>
    </header>
    <div v-if="missingProject" class="missing-banner" role="alert">作品文件缺失，暂时无法编辑或导出。</div>
    <div v-if="store.loading && !store.status" class="loading-state">正在打开作品…</div>
    <div v-else class="detail-workspace">
      <SlideRail :slides="store.slides" :selected-id="store.selectedSlideId" :state-for="store.slideState" :can-mutate="store.canMutate" :busy="operationBusy" @select="store.selectSlide" @add="runOperation(() => store.addSlide(), '已新增空白页。')" @insert="runOperation(() => store.addSlide(true), '已在当前页后新增空白页。')" @move="(id, delta) => runOperation(() => store.moveSlide(id, delta), '页面顺序已更新。')" @generate-missing="runOperation(() => store.generateMissingPages())" />
      <div class="center-workspace">
        <div v-if="isReconstruction && store.selectedSlide" class="reconstruction-toolbar">
          <span>第 {{ store.selectedSlide.slide_no }} 页 · {{ store.selectedSlide.reconstruction_status === 'generated' ? '已复刻' : '原图已保留' }}</span>
          <Button variant="outline" size="sm" :disabled="operationBusy || store.isSlideGenerating(store.selectedSlide.slide_id)" @click="retryReconstruction">{{ store.selectedSlide.reconstruction_status === 'generated' ? '重新复刻本页' : '重试本页' }}</Button>
        </div>
        <div class="preview-workspace" :class="{ 'with-source': isReconstruction && sourceCompareOpen }">
          <aside v-if="isReconstruction && sourceCompareOpen && sourcePreview" class="source-preview">
            <span>原图 · 第 {{ store.selectedSlide?.slide_no }} 页</span>
            <img :src="sourcePreview" :alt="`原图第 ${store.selectedSlide?.slide_no} 页`" />
          </aside>
          <div class="editable-preview">
            <SlidePreviewCanvas v-if="store.selectedSlide?.has_svg" :project="store.project" :slide="store.selectedSlide" :version="store.previewVersion(store.selectedSlide)" :generation-state="generationState" :error="store.selectedSlide.last_error" :busy="operationBusy" :stale="store.isStaleGenerating(store.selectedSlide)" :candidate-preview="candidatePreview" :candidate-conflict="candidateConflict" @slideshow="slideshowOpen = true" @retry="runOperation(() => store.recoverStaleGeneration(store.selectedSlide!.slide_id))" @toggle-candidate="candidatePreview = $event" @accept-candidate="acceptCandidate" @reject-candidate="rejectCandidate" @edited="onCanvasEdited" @conflict="onCanvasConflict" />
            <div v-else class="blank-stage"><p v-if="!store.selectedSlide">从左侧选择一页开始。</p><SlideEditBar v-else :project="store.project" :slide="store.selectedSlide" :can-mutate="store.canMutate" :busy="operationBusy || store.isSlideGenerating(store.selectedSlide.slide_id)" @generate="(request) => runOperation(() => store.generateSlide(store.selectedSlide!.slide_id, request))" @save-draft="(draft) => runOperation(() => store.saveDraft(store.selectedSlide!.slide_id, draft))" /></div>
            <SlideEditBar v-if="store.selectedSlide?.has_svg" :project="store.project" :slide="store.selectedSlide" :can-mutate="store.canMutate" :busy="operationBusy || store.isSlideGenerating(store.selectedSlide.slide_id)" @generate="(request) => runOperation(() => store.generateSlide(store.selectedSlide!.slide_id, request))" @save-draft="(draft) => runOperation(() => store.saveDraft(store.selectedSlide!.slide_id, draft))" />
          </div>
        </div>
      </div>
      <SlideInspector :open="inspectorOpen" :slide="store.selectedSlide" :revisions="store.revisions" :status="store.status" :can-mutate="store.canMutate" @close="inspectorOpen = false" @load-revisions="store.selectedSlideId != null && store.loadRevisions(store.selectedSlideId)" @restore="(revision) => store.selectedSlide && runOperation(() => store.restoreRevision(store.selectedSlide!.slide_id, revision))" @review="(payload) => store.selectedSlide && runOperation(() => store.saveReview(store.selectedSlide!.slide_id, payload))" />
    </div>
    <SlideshowOverlay :open="slideshowOpen" :project="store.project" :slides="store.slides" :selected-id="store.selectedSlideId" :version-for="store.previewVersion" @close="slideshowOpen = false" @select="store.selectSlide" />
  </section>
</template>

<style scoped>
.detail-page{position:relative;display:flex;height:100vh;min-height:560px;flex-direction:column;overflow:hidden;background:var(--surface-page)}.task-header{display:flex;min-height:62px;align-items:center;justify-content:space-between;gap:16px;border-bottom:1px solid var(--border-subtle);padding:0 20px;background:var(--surface-panel)}.task-heading{display:flex;min-width:0;align-items:center;gap:12px}.task-heading>a{display:grid;width:31px;height:31px;flex:0 0 auto;place-items:center;border:1px solid var(--border-subtle);border-radius:8px;color:var(--text-secondary)}.task-heading>a svg{width:15px;height:15px}.task-heading h1{overflow:hidden;max-width:58vw;margin:0;font-size:14px;font-weight:600;text-overflow:ellipsis;white-space:nowrap}.header-actions{display:flex;align-items:center;gap:8px}.header-actions :deep(button){height:34px;font-size:11px}.page-menu{position:relative}.page-menu>summary{display:grid;width:34px;height:34px;place-items:center;border:1px solid var(--border-subtle);border-radius:8px;color:var(--text-secondary);font-size:18px;cursor:pointer;list-style:none}.page-menu>summary::-webkit-details-marker{display:none}.page-menu-items{position:absolute;z-index:8;top:40px;right:0;display:grid;min-width:150px;gap:2px;padding:5px;border:1px solid var(--border-subtle);border-radius:9px;background:var(--surface-panel);box-shadow:var(--shadow-card)}.page-menu-items button{border:0;border-radius:6px;padding:8px 10px;background:transparent;color:var(--text-primary);font-size:11px;text-align:left}.page-menu-items button:hover:not(:disabled){background:var(--surface-hover)}.page-menu-items button:disabled{opacity:.45}.page-menu-items .danger-action{color:var(--state-danger)}.detail-workspace{position:relative;display:flex;min-height:0;flex:1;overflow:hidden}.center-workspace{display:flex;min-width:0;min-height:0;flex:1;flex-direction:column}.reconstruction-toolbar{display:flex;min-height:42px;align-items:center;justify-content:space-between;gap:12px;border-bottom:1px solid var(--border-subtle);padding:0 14px;background:var(--surface-panel);color:var(--text-secondary);font-size:11px}.reconstruction-toolbar :deep(button){height:30px;font-size:10px}.preview-workspace{display:flex;min-height:0;flex:1;overflow:hidden}.editable-preview{display:flex;min-width:0;min-height:0;flex:1;flex-direction:column}.preview-workspace.with-source .editable-preview{flex:1.15}.source-preview{display:flex;min-width:0;flex:0.85;flex-direction:column;gap:8px;border-right:1px solid var(--border-subtle);padding:12px;background:#f1f2f4;color:var(--text-muted);font-size:10px}.source-preview img{display:block;width:100%;min-height:0;flex:1;object-fit:contain;background:white}.blank-stage{display:grid;min-height:0;flex:1;place-items:center;overflow:auto}.blank-stage>p{color:var(--text-muted);font-size:12px}.loading-state{display:grid;flex:1;place-items:center;color:var(--text-muted);font-size:12px}.detail-page :deep(.inspector){top:0;bottom:0}.missing-banner{padding:9px 18px;background:var(--state-danger-soft);color:var(--state-danger);font-size:11px}@media(max-width:900px){.task-header{padding:0 12px}.task-heading h1{max-width:55vw}}@media(max-width:680px){.detail-page{height:calc(100vh - 20px)}.task-header{padding:0 10px}.detail-workspace :deep(.slide-rail){flex-basis:62px}.detail-workspace :deep(.slide-rail:not(.collapsed) .rail-actions),.detail-workspace :deep(.slide-rail:not(.collapsed) footer){display:none}.preview-workspace.with-source{flex-direction:column}.source-preview{min-height:25%;flex:0 0 25%;border-right:0;border-bottom:1px solid var(--border-subtle)}}
</style>
