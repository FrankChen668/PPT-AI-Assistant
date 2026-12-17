<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Expand, Minus, Play, Plus, RotateCw } from 'lucide-vue-next'
import { getSlideSvgEditState, patchSlideSvgElements, type SlideState, type SvgEditElement, type SvgEditOperation } from '@/api/slides'
import { svgEditError, svgEditMode } from '@/lib/svgDirectEdit'
import { computeFitScale, createLoadFallback, createPreviewState, makeSlideCandidatePreviewUrl, makeSlidePreviewUrl, shouldReloadPreview, shouldRequestPreview } from '@/lib/previewState'

const props = defineProps<{ project: string; slide: SlideState | null; version: string; generationState: { key: string; label: string }; error?: string; busy?: boolean; stale?: boolean; candidatePreview?: boolean; candidateConflict?: boolean }>()
const emit = defineEmits<{ slideshow: []; retry: []; toggleCandidate: [candidate: boolean]; acceptCandidate: []; rejectCandidate: []; edited: []; conflict: [] }>()
const viewport = ref<HTMLElement | null>(null)
const frame = ref<HTMLIFrameElement | null>(null)
const loaded = ref(false)
const loadFailed = ref(false)
const editHint = ref('')
const selected = ref<SvgEditElement | null>(null)
const dragging = ref(false)
const editingText = ref(false)
const zoomStateVersion = ref(0)
const fitWidth = ref(900)
const fitHeight = ref(560)
const prefKey = 'workbench.next.preview.v1'
const zoomOptions = [0.75, 1, 1.25, 1.5, 2]
const previewState = createPreviewState()
try { previewState.loadPrefs(JSON.parse(localStorage.getItem(prefKey) || '{}'), zoomOptions) } catch { previewState.loadPrefs(undefined, zoomOptions) }
const fitScale = computed(() => computeFitScale(fitWidth.value, fitHeight.value, 42))
// The preview state uses closure fields, so this ref invalidates the computed scale after zoom changes.
const scale = computed(() => {
  void zoomStateVersion.value
  return previewState.currentScale(fitScale.value)
})
const frameWidth = computed(() => `${1280 * scale.value}px`)
const frameHeight = computed(() => `${720 * scale.value}px`)
const editMode = computed(() => svgEditMode(Boolean(props.slide?.has_svg), Boolean(props.candidatePreview), Boolean(props.busy)))
const expectedUrl = computed(() => props.slide && shouldRequestPreview(props.project, props.slide.slide_id, props.slide)
  ? props.candidatePreview
    ? makeSlideCandidatePreviewUrl(props.project, props.slide.slide_id, props.version)
    : makeSlidePreviewUrl(props.project, props.slide.slide_id, props.version)
  : '')
let fallback = createLoadFallback(() => { loadFailed.value = true; loaded.value = false })
let resizeObserver: ResizeObserver | undefined
let editDocument: Document | undefined
let svgRoot: SVGSVGElement | undefined
let elements = new Map<string, SvgEditElement>()
let selectionBox: SVGRectElement | undefined
let hash = ''
let editSetupKey = ''
let editPendingKey = ''
let drag: { target: SVGElement; id: string; x: number; y: number; dx: number; dy: number; transform: string } | undefined
let editor: { input: HTMLInputElement; layer: SVGForeignObjectElement; target: SVGElement; id: string } | undefined
let bindings: Array<[Document, string, EventListener]> = []

function updateSize() { if (viewport.value) { fitWidth.value = viewport.value.clientWidth; fitHeight.value = viewport.value.clientHeight } }
function persist() { try { localStorage.setItem(prefKey, JSON.stringify(previewState.savePrefs())) } catch { /* Preview preferences are optional. */ } }
function setMode(mode: 'fit' | 'manual', value?: number) { previewState.setMode(mode, value); zoomStateVersion.value += 1; persist() }
function zoom(direction: number) { setMode('manual', previewState.nextZoomScale(direction, scale.value, zoomOptions)) }
function resetZoom() { setMode('fit') }
function clearEdit() {
  if (drag) setOffset(drag.target, drag.transform, 0, 0)
  editor?.layer.remove()
  bindings.forEach(([doc, name, listener]) => doc.removeEventListener(name, listener, true))
  bindings = []; selectionBox?.remove(); selectionBox = undefined
  svgRoot?.removeAttribute('data-direct-edit-ready')
  svgRoot?.removeAttribute('data-direct-edit-last-dbl')
  svgRoot?.removeAttribute('data-direct-edit-editor-open')
  svgRoot?.querySelectorAll('[data-edit-id]').forEach((node) => { node.removeAttribute('data-edit-id'); node.removeAttribute('data-direct-editable'); (node as SVGElement).style.cursor = '' })
  elements.clear(); editDocument = undefined; svgRoot = undefined; drag = undefined; editor = undefined
  hash = ''; editSetupKey = ''; editPendingKey = ''
  selected.value = null; dragging.value = false; editingText.value = false
}
function loadFrame() {
  const element = frame.value
  const slide = props.slide
  if (!element || !slide || !shouldRequestPreview(props.project, slide.slide_id, slide)) {
    clearEdit()
    fallback.clear(); loaded.value = false; loadFailed.value = false
    if (element) element.removeAttribute('src')
    return
  }
  const identity = { project: element.dataset.project, slide: element.dataset.slide, src: element.getAttribute('src') || undefined }
  if (shouldReloadPreview(identity, props.project, slide.slide_id, expectedUrl.value)) {
    clearEdit()
    loaded.value = false; loadFailed.value = false
    element.dataset.project = props.project
    element.dataset.slide = String(slide.slide_id)
    element.setAttribute('src', expectedUrl.value)
    fallback.start()
    return
  }
  if (editMode.value === 'editable') {
    const key = `${props.project}:${slide.slide_id}:${expectedUrl.value}`
    if (loaded.value && editSetupKey !== key && editPendingKey !== key) void enableEditing(element)
  } else clearEdit()
}
function onFrameLoad(event: Event) {
  const slide = props.slide
  const element = event.currentTarget as HTMLIFrameElement
  if (element !== frame.value) return
  if (!slide || !element || element.dataset.project !== props.project || element.dataset.slide !== String(slide.slide_id) || element.getAttribute('src') !== expectedUrl.value) return
  fallback.clear(); loaded.value = true; loadFailed.value = false
  if (editMode.value === 'editable') void enableEditing(element)
}

function annotate(node: Element, id: string) {
  node.setAttribute('data-edit-id', id)
  const info = elements.get(id)
  if (info?.editable) (node as SVGElement).style.cursor = info.kind === 'text' ? 'text' : 'grab'
  Array.from(node.children).forEach((child, index) => annotate(child, id === 'root' ? `e${index}` : `${id}-${index}`))
}

function getTarget(event: Event) {
  let target = event.target as Element | null
  if (target?.nodeType !== 1) target = target?.parentElement || null
  return target?.closest?.('[data-edit-id]') as SVGElement | null
}

function showSelection(target: Element) {
  selectionBox?.remove()
  if (!svgRoot || !editDocument) return
  const vb = svgRoot.viewBox.baseVal
  const canvas = svgRoot.getBoundingClientRect()
  const rect = target.getBoundingClientRect()
  if (!vb.width || !vb.height || !canvas.width || !canvas.height || !rect.width || !rect.height) return
  const box = editDocument.createElementNS('http://www.w3.org/2000/svg', 'rect')
  box.setAttribute('x', String((rect.left - canvas.left) * vb.width / canvas.width))
  box.setAttribute('y', String((rect.top - canvas.top) * vb.height / canvas.height))
  box.setAttribute('width', String(rect.width * vb.width / canvas.width))
  box.setAttribute('height', String(rect.height * vb.height / canvas.height))
  box.setAttribute('fill', 'none'); box.setAttribute('stroke', '#4f73ff')
  box.setAttribute('stroke-width', String(1.5 * vb.width / canvas.width))
  box.setAttribute('stroke-dasharray', `${4 * vb.width / canvas.width} ${3 * vb.width / canvas.width}`)
  box.setAttribute('vector-effect', 'non-scaling-stroke'); box.setAttribute('pointer-events', 'none')
  svgRoot.appendChild(box); selectionBox = box
}

function offset(transform: string) {
  const match = transform.match(/^\s*translate\(\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+))(?:[\s,]+([+-]?(?:\d+(?:\.\d*)?|\.\d+)))?\s*\)\s*$/i)
  return match ? [Number(match[1]), Number(match[2] || 0)] : [0, 0]
}

function setOffset(target: Element, transform: string, dx: number, dy: number) {
  const [x, y] = offset(transform)
  if (!dx && !dy && !transform) target.removeAttribute('transform')
  else target.setAttribute('transform', `translate(${Number((x + dx).toFixed(4))},${Number((y + dy).toFixed(4))})`)
}

async function save(operations: SvgEditOperation[]) {
  if (!props.slide || !hash) return
  try {
    const result = await patchSlideSvgElements(props.project, props.slide.slide_id, hash, operations)
    hash = result.data?.base_hash || hash
    editHint.value = '已保存'
    emit('edited')
    setTimeout(() => { if (editHint.value === '已保存') editHint.value = '' }, 1800)
  } catch (error) {
    editHint.value = svgEditError(error)
    if (typeof error === 'object' && error !== null && 'status' in error && error.status === 409) emit('conflict')
    throw error
  }
}

async function enableEditing(frameElement: HTMLIFrameElement) {
  if (!props.slide || !frameElement.contentDocument) return
  const key = `${props.project}:${props.slide.slide_id}:${expectedUrl.value}`
  if (editSetupKey === key || editPendingKey === key) return
  editPendingKey = key
  try {
    const response = await getSlideSvgEditState(props.project, props.slide.slide_id)
    if (frameElement !== frame.value || editMode.value !== 'editable') { if (editPendingKey === key) editPendingKey = ''; return }
    hash = response.data?.base_hash || ''
    elements = new Map((response.data?.elements || []).map((item) => [item.target_id, item]))
    editDocument = frameElement.contentDocument
    svgRoot = editDocument.querySelector('svg') || undefined
    if (!svgRoot || !hash) { editPendingKey = ''; return }
    annotate(svgRoot, 'root')
    const bind = (name: string, listener: EventListener) => {
      editDocument!.addEventListener(name, listener, true)
      bindings.push([editDocument!, name, listener])
    }
    bind('pointerdown', ((raw: Event) => {
      const event = raw as PointerEvent
      const target = getTarget(event)
      const info = elements.get(target?.getAttribute('data-edit-id') || '')
      if (!target || !info || event.button !== 0 || editor) return
      if (!info.editable) { editHint.value = '该元素暂不支持直接编辑，可用底部一句话让 AI 调整。'; return }
      event.preventDefault()
      selected.value = info
      showSelection(target)
      drag = { target, id: info.target_id, x: event.clientX, y: event.clientY, dx: 0, dy: 0, transform: target.getAttribute('transform') || '' }
      try { target.setPointerCapture(event.pointerId) } catch { /* Pointer capture may be unavailable on nested SVG nodes. */ }
    }) as EventListener)
    bind('pointermove', ((raw: Event) => {
      const event = raw as PointerEvent
      if (!drag || !svgRoot) return
      const rect = svgRoot.getBoundingClientRect()
      const vb = svgRoot.viewBox.baseVal
      if (!rect.width || !rect.height) return
      drag.dx = (event.clientX - drag.x) * vb.width / rect.width
      drag.dy = (event.clientY - drag.y) * vb.height / rect.height
      if (Math.abs(drag.dx) + Math.abs(drag.dy) < 0.5) return
      dragging.value = true
      setOffset(drag.target, drag.transform, drag.dx, drag.dy)
      showSelection(drag.target)
    }) as EventListener)
    bind('pointerup', (() => {
      const pending = drag
      if (!pending) return
      drag = undefined; dragging.value = false
      if (Math.abs(pending.dx) + Math.abs(pending.dy) < 0.5) return
      void save([{ type: 'translate', target_id: pending.id, dx: pending.dx, dy: pending.dy }]).catch(() => {
        setOffset(pending.target, pending.transform, 0, 0)
        showSelection(pending.target)
      })
    }) as EventListener)
    bind('pointercancel', (() => {
      if (drag) setOffset(drag.target, drag.transform, 0, 0)
      drag = undefined; dragging.value = false
    }) as EventListener)
    bind('pointerover', ((event: Event) => {
      const target = getTarget(event)
      const info = elements.get(target?.getAttribute('data-edit-id') || '')
      if (target && info?.editable && !drag) showSelection(target)
    }) as EventListener)
    bind('click', ((event: Event) => {
      const target = getTarget(event)
      const info = elements.get(target?.getAttribute('data-edit-id') || '')
      if (target && info && !info.editable) editHint.value = '该元素暂不支持直接编辑，可用底部一句话让 AI 调整。'
      else if (!target || !info) { selected.value = null; selectionBox?.remove(); selectionBox = undefined }
    }) as EventListener)
    bind('dblclick', ((raw: Event) => {
      const event = raw as MouseEvent
      const target = getTarget(event)
      const info = elements.get(target?.getAttribute('data-edit-id') || '')
      if (!target || !info?.editable || info.kind !== 'text' || !svgRoot || !editDocument) return
      event.preventDefault()
      const vb = svgRoot.viewBox.baseVal
      const rect = target.getBoundingClientRect()
      const canvas = svgRoot.getBoundingClientRect()
      if (!vb.width || !vb.height || !canvas.width || !canvas.height) return
      const layer = editDocument.createElementNS('http://www.w3.org/2000/svg', 'foreignObject')
      layer.setAttribute('x', String((rect.left - canvas.left) * vb.width / canvas.width))
      layer.setAttribute('y', String((rect.top - canvas.top) * vb.height / canvas.height))
      layer.setAttribute('width', String(Math.max(100, rect.width * vb.width / canvas.width)))
      layer.setAttribute('height', String(Math.max(38, rect.height * vb.height / canvas.height + 8)))
      const input = editDocument.createElement('input')
      input.type = 'text'; input.value = target.textContent || ''; input.setAttribute('aria-label', '编辑文字')
      input.style.cssText = 'width:100%;height:100%;box-sizing:border-box;border:2px solid #4f73ff;border-radius:3px;padding:3px 5px;font:18px Arial,sans-serif'
      layer.appendChild(input); svgRoot.appendChild(layer)
      editor = { input, layer, target, id: info.target_id }; selected.value = info
      input.addEventListener('keydown', (keyEvent) => {
        if (keyEvent.key === 'Escape') { keyEvent.preventDefault(); layer.remove(); editor = undefined; editingText.value = false }
        if (keyEvent.key === 'Enter') { keyEvent.preventDefault(); void commitText() }
      })
      input.addEventListener('blur', () => { if (editor?.input === input) void commitText() }, { once: true })
      editingText.value = true
      input.focus(); input.select()
    }) as EventListener)
    editSetupKey = key
    editPendingKey = ''
  } catch (error) { if (editPendingKey === key) editPendingKey = ''; editHint.value = svgEditError(error) }
}

async function commitText() {
  const current = editor
  if (!current) return
  editor = undefined; current.layer.remove(); editingText.value = false
  if (current.input.value === (current.target.textContent || '')) return
  try { await save([{ type: 'update_text', target_id: current.id, text: current.input.value }]) }
  catch { /* The iframe keeps its untouched source SVG when a save fails. */ }
}

function cancelChange() {
  if (editor) { editor.layer.remove(); editor = undefined; editingText.value = false }
  if (drag) { setOffset(drag.target, drag.transform, 0, 0); drag = undefined; dragging.value = false }
  selected.value = null; selectionBox?.remove(); selectionBox = undefined
}
function retry() {
  fallback.clear(); loaded.value = false; loadFailed.value = false
  frame.value?.removeAttribute('src')
  void nextTick(loadFrame)
}
function fullscreen() { void viewport.value?.requestFullscreen?.() }

watch(() => [props.project, props.slide?.slide_id, props.slide?.has_svg, props.version, props.busy, props.candidatePreview, props.slide?.candidate?.available] as const, loadFrame, { flush: 'post' })
watch(() => props.slide?.has_svg, (hasSvg) => previewState.setHasContent(hasSvg))
onMounted(() => {
  updateSize()
  resizeObserver = new ResizeObserver(updateSize)
  if (viewport.value) resizeObserver.observe(viewport.value)
  loadFrame()
})
onBeforeUnmount(() => { fallback.clear(); resizeObserver?.disconnect(); clearEdit() })
</script>

<template>
  <section class="preview-panel" aria-label="幻灯片预览">
    <div v-if="slide?.candidate?.available" class="candidate-bar" data-testid="candidate-compare">
      <div class="compare-tabs" role="group" aria-label="候选版本对比">
        <button type="button" :aria-pressed="!candidatePreview" @click="emit('toggleCandidate', false)">原版</button>
        <button type="button" :aria-pressed="candidatePreview" @click="emit('toggleCandidate', true)">候选版</button>
      </div>
      <span v-if="candidateConflict || slide.candidate.stale" class="candidate-conflict" role="status">页面已更新，请放弃候选版后基于最新版重试。</span>
      <div class="candidate-actions"><button type="button" :disabled="busy" @click="emit('acceptCandidate')">采用此版</button><button type="button" :disabled="busy" @click="emit('rejectCandidate')">放弃</button></div>
    </div>
    <header class="preview-toolbar"><div><strong>{{ slide ? `第 ${slide.slide_no} 页` : '选择页面' }}</strong><span>{{ slide?.title || '16:9 画布预览' }}</span><em :data-state="generationState.key">{{ generationState.label }}</em></div><div class="tools"><button type="button" title="缩小" aria-label="缩小预览" @click="zoom(-1)"><Minus /></button><span>{{ Math.round(scale * 100) }}%</span><button type="button" title="放大" aria-label="放大预览" @click="zoom(1)"><Plus /></button><button type="button" title="适应窗口" aria-label="适应窗口" @click="resetZoom">适应</button><button type="button" title="全屏" aria-label="全屏预览" @click="fullscreen"><Expand /></button><button type="button" :disabled="!slide?.has_svg" title="幻灯片放映" aria-label="幻灯片放映" @click="emit('slideshow')"><Play /></button></div></header>
    <div ref="viewport" class="preview-viewport">
      <div v-if="editMode === 'editable' && loaded" class="direct-edit-bar" role="status">
        <span v-if="editingText">正在修改文字，按 Enter 保存或 Esc 取消。</span>
        <span v-else-if="selected">{{ dragging ? '正在移动' : selected.kind === 'text' ? '双击文字修改 · 拖动微调位置' : '拖动微调位置' }}</span>
        <span v-else>点击文字或图形可直接调整；不支持的内容会保持原样。</span>
        <button v-if="editingText" type="button" @pointerdown.prevent @click="cancelChange">取消本次改动</button>
      </div>
      <p v-if="editHint" class="direct-edit-hint" role="status">{{ editHint }}</p>
      <div v-if="!slide" class="preview-empty">从左侧选择一页查看预览。</div>
      <div v-else-if="!slide.has_svg" class="preview-empty" :data-failed="generationState.key === 'failed'"><strong>{{ error ? '本次生成失败' : generationState.key === 'generating' || generationState.key === 'waiting' ? generationState.label : '等待页面生成' }}</strong><span>{{ error || slide.last_error || '页面内容保存后，生成结果会显示在 16:9 画布中。' }}</span></div>
      <div v-else class="frame-holder" :style="{ width: frameWidth, height: frameHeight }">
        <iframe :key="`${project}:${slide.slide_id}:${version}`" ref="frame" class="slide-frame" title="当前幻灯片预览" sandbox="allow-same-origin" :style="{ transform: `scale(${scale})` }" @load="onFrameLoad" />
        <div v-if="!loaded" class="frame-message" :data-error="loadFailed"><strong>{{ loadFailed ? '预览加载超时' : '正在加载预览…' }}</strong><span v-if="loadFailed">确认服务可用后重试。</span><button v-if="loadFailed" type="button" @click="retry"><RotateCw />重试</button></div>
      </div>
      <p v-if="stale" class="preview-note stale-note">服务器仍报告生成中，但本页已没有本地生成请求。<button type="button" @click="emit('retry')">恢复生成</button></p>
    </div>
  </section>
</template>

<style scoped>
.candidate-bar{display:flex;align-items:center;gap:12px;min-height:48px;padding:7px 18px;border-bottom:1px solid var(--border-subtle);background:var(--surface-panel)}.compare-tabs{display:flex;padding:3px;border:1px solid var(--border-subtle);border-radius:8px;background:var(--surface-subtle)}.compare-tabs button,.candidate-actions button{min-height:29px;border:0;border-radius:6px;padding:0 10px;background:transparent;color:var(--text-secondary);font-size:10px}.compare-tabs button[aria-pressed=true]{background:#fff;color:var(--text-primary);box-shadow:var(--shadow-card)}.candidate-conflict{flex:1;color:var(--state-warning);font-size:10px}.candidate-actions{display:flex;gap:5px}.candidate-actions button:first-child{background:var(--action-primary-bg);color:var(--action-primary-text)}.candidate-actions button:disabled{opacity:.45;cursor:not-allowed}
.preview-panel{display:flex;min-width:0;min-height:0;flex:1;flex-direction:column;background:var(--surface-canvas)}.preview-toolbar{display:flex;min-height:52px;align-items:center;justify-content:space-between;gap:12px;border-bottom:1px solid var(--border-subtle);padding:0 18px;background:var(--surface-panel)}.preview-toolbar>div:first-child{display:flex;min-width:0;align-items:center;gap:9px}.preview-toolbar strong{font-size:11px}.preview-toolbar span{overflow:hidden;color:var(--text-muted);font-size:10px;text-overflow:ellipsis;white-space:nowrap}.preview-toolbar em{border:1px solid var(--border-subtle);border-radius:99px;padding:4px 7px;color:var(--text-secondary);font-size:9px;font-style:normal;white-space:nowrap}.preview-toolbar em[data-state=failed]{border-color:var(--state-danger-border);color:var(--state-danger)}.preview-toolbar em[data-state=generating],.preview-toolbar em[data-state=waiting]{border-color:var(--state-warning-border);color:var(--state-warning)}.tools{display:flex;align-items:center;gap:4px}.tools>button:not(:last-child){display:grid;min-width:29px;height:29px;place-items:center;border:0;border-radius:6px;background:transparent;color:var(--text-secondary);font-size:9px}.tools svg{width:14px;height:14px}.tools>button:hover:not(:disabled){background:var(--surface-hover)}.tools>span{min-width:34px;text-align:center}.tools :deep(button:last-child){height:31px}.tools :deep(button svg){width:13px;height:13px}.preview-viewport{position:relative;display:grid;min-height:240px;flex:1;place-items:center;overflow:auto;padding:20px}.frame-holder{position:relative;flex:0 0 auto;background:#fff;box-shadow:var(--shadow-slide)}.slide-frame{position:absolute;top:0;left:0;width:1280px;height:720px;border:0;background:#fff;transform-origin:top left}.frame-message{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;flex-direction:column;gap:8px;background:rgba(255,255,255,.92);color:var(--text-secondary);font-size:11px}.frame-message[data-error=true]{color:var(--state-danger)}.frame-message span{color:var(--text-muted);font-size:10px}.frame-message button{display:flex;align-items:center;gap:5px;border:1px solid var(--border-default);border-radius:7px;padding:6px 9px;background:white;color:var(--text-primary);font-size:10px}.frame-message svg{width:13px;height:13px}.preview-empty{display:grid;max-width:360px;gap:8px;padding:20px;text-align:center}.preview-empty strong{font-size:13px}.preview-empty span{color:var(--text-muted);font-size:10px;line-height:1.6}.preview-empty[data-failed=true]{color:var(--state-danger)}.preview-note{position:absolute;bottom:12px;left:50%;transform:translateX(-50%);border:1px solid var(--state-warning-border);border-radius:7px;padding:6px 10px;background:var(--state-warning-bg);color:var(--state-warning);font-size:9px;white-space:nowrap}.stale-note{bottom:46px;display:flex;align-items:center;gap:8px}.stale-note button{border:0;background:transparent;color:var(--text-primary);font-weight:600;text-decoration:underline}@media(max-width:720px){.preview-toolbar{align-items:flex-start;flex-direction:column;padding:10px}.tools{width:100%;justify-content:flex-end}.preview-viewport{padding:10px}}
.direct-edit-bar{position:absolute;z-index:2;top:10px;left:50%;display:flex;max-width:calc(100% - 28px);align-items:center;gap:12px;transform:translateX(-50%);border:1px solid var(--border-default);border-radius:8px;padding:7px 10px;background:rgba(255,255,255,.96);box-shadow:var(--shadow-card);color:var(--text-secondary);font-size:10px;white-space:nowrap}.direct-edit-bar button{border:0;background:transparent;color:var(--text-primary);font-size:10px;text-decoration:underline}.direct-edit-hint{position:absolute;z-index:3;bottom:14px;left:50%;max-width:calc(100% - 28px);transform:translateX(-50%);border:1px solid var(--state-warning-border);border-radius:8px;padding:8px 12px;background:var(--state-warning-bg);color:var(--state-warning);font-size:10px;text-align:center}
</style>
