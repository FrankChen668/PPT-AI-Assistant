<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { useCreationStore } from '@/stores/creation'
import { useTasksStore } from '@/stores/tasks'
import { useToastStore } from '@/stores/toast'
import { autoGenerateProject, getProjectStatus, reviewGeneratedSlide, uploadDocument } from '@/api/tasks'
import { generateOutline, confirmOutline, type GeneratedOutline, type OutlineSlide } from '@/api/outline'
import { templateDisplay, type TemplateRecord } from '@/api/templates'
import TemplateGalleryDialog from '@/components/create/TemplateGalleryDialog.vue'
import OutlineEditorPanel from '@/components/create/OutlineEditorPanel.vue'

const creation = useCreationStore()
const tasks = useTasksStore()
const toast = useToastStore()
const router = useRouter()
const busy = ref(false)
const fileInput = ref<HTMLInputElement | null>(null)
const galleryOpen = ref(false)
const outline = ref<GeneratedOutline | null>(null)
const selectedTemplate = ref<{ id: string; label: string; summary: string } | null>(null)
const isDocument = computed(() => creation.form.workflowMode === 'document_deck')
const canGenerateOutline = computed(() => creation.form.targetPageCount !== 'auto' && Number(creation.form.targetPageCount) > 1)
const allowedExtensions = ['pdf', 'doc', 'docx', 'md', 'markdown', 'txt', 'rtf']

watch(() => creation.form, () => creation.saveDraft(), { deep: true })
onMounted(() => {
  creation.restoreDraft()
  if (creation.form.selectedTemplateId) selectedTemplate.value = { id: creation.form.selectedTemplateId, label: creation.form.selectedTemplateId, summary: '已从草稿恢复；模板详情将在打开画廊后读取。' }
})

function message(error: unknown) { return (error as { message?: string }).message || '请求失败，请稍后重试。' }
function payload() { return creation.buildPayload() }
async function finishTask(taskId?: string, project?: string) {
  await tasks.refresh()
  if (taskId) await router.push({ name: 'task-detail', params: { id: taskId } })
  else await router.push('/tasks')
  toast.show(project ? '任务已创建，正在启动页面生成。' : '任务已创建。')
  if (project) void runGeneration(project)
}
async function runGeneration(project: string) {
  try {
    const status = await getProjectStatus(project)
    if (status.data?.generation?.api_key_configured === false) throw new Error('当前服务未读取到自动生成 API Key；任务已创建，请配置密钥后再启动生成。')
    const generated = await autoGenerateProject(project)
    const slides = generated.data?.generated_slides || []
    for (const slideId of slides) await reviewGeneratedSlide(project, slideId)
    toast.show(slides.length ? `已完成 ${slides.length} 页生成与自动检查。` : '任务已创建；当前没有新的页面生成。')
  } catch (error) { toast.show(`任务已创建，但页面生成未完成：${message(error)}`, 'error') }
}
async function submitTask() {
  if (!creation.form.prompt.trim()) { toast.show('请先填写创作要求。', 'error'); return }
  if (isDocument.value && !payload().source_inputs.length) { toast.show('文档输入模式请粘贴来源或上传至少一个文件。', 'error'); return }
  busy.value = true
  try {
    const response = await tasks.create(payload())
    await finishTask(response.data?.task_id, response.data?.project)
  } catch (error) { toast.show(message(error), 'error') } finally { busy.value = false }
}
async function makeOutline() {
  if (!creation.form.prompt.trim()) { toast.show('请先填写创作要求。', 'error'); return }
  if (isDocument.value && !payload().source_inputs.length) { toast.show('文档输入模式请先提供材料来源。', 'error'); return }
  busy.value = true
  try {
    const response = await generateOutline(payload())
    outline.value = response.data || null
    if (!outline.value) throw new Error('服务端没有返回大纲内容。')
  } catch (error) { toast.show(message(error), 'error') } finally { busy.value = false }
}
async function confirmEditedOutline(value: { deck_thesis: string; slides: OutlineSlide[] }) {
  if (!creation.form.prompt.trim()) { toast.show('创作要求不能为空。', 'error'); return }
  busy.value = true
  try {
    const request = { ...payload(), raw_prompt: creation.form.prompt, deck_thesis: value.deck_thesis, slides: value.slides }
    const response = await confirmOutline(request)
    outline.value = null
    await finishTask(response.data?.task_id, response.data?.project)
  } catch (error) { toast.show(message(error), 'error') } finally { busy.value = false }
}
function templateChosen(template: TemplateRecord) {
  const view = templateDisplay(template)
  selectedTemplate.value = { id: template.id, label: view.label, summary: view.summary }
  creation.form.selectedTemplateId = template.id
  if (creation.form.templateMode === 'free') creation.form.templateMode = 'reference'
}
function bytesToBase64(bytes: Uint8Array) {
  let binary = ''
  const chunk = 0x8000
  for (let offset = 0; offset < bytes.length; offset += chunk) binary += String.fromCharCode(...bytes.subarray(offset, Math.min(offset + chunk, bytes.length)))
  return btoa(binary)
}
async function addFiles(files: FileList | File[]) {
  for (const file of Array.from(files)) {
    const ext = file.name.split('.').pop()?.toLowerCase() || ''
    if (!allowedExtensions.includes(ext)) { toast.show(`${file.name}：仅支持 PDF、DOCX、MD、TXT、RTF。`, 'error'); continue }
    if (file.size > 20 * 1024 * 1024) { toast.show(`${file.name} 超过 20 MiB 上传限制。`, 'error'); continue }
    try {
      const staged = await uploadDocument(file.name, bytesToBase64(new Uint8Array(await file.arrayBuffer())))
      const source = staged.data
      if (source && !creation.form.uploads.some((item) => item.source_path === source.source_path)) creation.form.uploads.push(source)
      toast.show(`${file.name} 已暂存。`)
    } catch (error) { toast.show(`${file.name} 上传失败：${message(error)}`, 'error') }
  }
  if (fileInput.value) fileInput.value.value = ''
}
function dropFiles(event: DragEvent) { event.preventDefault(); if (event.dataTransfer?.files.length) void addFiles(event.dataTransfer.files) }
function clearSources() { creation.form.documentInput = ''; creation.form.uploads = [] }
</script>

<template>
  <section class="view-content create-view" aria-labelledby="create-title">
    <p class="eyebrow">创建 / 新任务</p><h1 id="create-title">新建任务</h1><p class="view-description">写下目标，选择表达方式，先检查大纲再开始生成。</p>
    <div class="mode-tabs" role="tablist" aria-label="任务输入方式">
      <button type="button" role="tab" :aria-selected="!isDocument" :class="{ active: !isDocument }" @click="creation.setWorkflowMode('prompt_deck')">逐页生成</button>
      <button type="button" role="tab" :aria-selected="isDocument" :class="{ active: isDocument }" @click="creation.setWorkflowMode('document_deck')">文档输入</button>
    </div>

    <div v-if="!outline" class="creation-form">
      <label class="field-block">{{ isDocument ? '创作要求' : '你想做什么演示文稿？' }}<textarea v-model="creation.form.prompt" rows="7" placeholder="描述主题、受众、关键结论和需要呈现的内容。完整提示词会自动保存。" /></label>
      <section v-if="isDocument" class="document-box" @dragover.prevent @drop="dropFiles">
        <label class="field-block">材料路径、URL 或粘贴文本<textarea v-model="creation.form.documentInput" rows="4" placeholder="每行一项：本机文件路径、可访问 URL 或原文内容" /></label>
        <div class="upload-actions"><button type="button" class="secondary-button" @click="fileInput?.click()">选择文件</button><span>或将 PDF、DOC/DOCX、MD、TXT、RTF 拖到此处；单个文件最大 20 MiB。</span><input ref="fileInput" type="file" multiple accept=".pdf,.doc,.docx,.md,.markdown,.txt,.rtf" class="sr-only" @change="($event.target as HTMLInputElement).files && addFiles(($event.target as HTMLInputElement).files!)" /></div>
        <ul v-if="creation.form.documentInput.trim() || creation.form.uploads.length" class="source-list"><li v-for="(source, index) in creation.form.documentInput.split(/\r?\n/).filter((item) => item.trim())" :key="`text-${index}`">{{ source }}</li><li v-for="source in creation.form.uploads" :key="source.source_path">{{ source.filename }} <small>{{ Math.round(source.size_bytes / 1024) }} KB</small></li></ul>
        <button v-if="creation.form.documentInput || creation.form.uploads.length" type="button" class="clear-sources" @click="clearSources">清空所有来源</button>
        <p class="source-hint">上传内容会暂存到本机工作区；生成时以来源路径交给后端读取。</p>
      </section>

      <div class="parameters-grid">
        <label>场景<select v-model="creation.form.scene"><option value="report">项目汇报</option><option value="proposal">方案 / 售前汇报</option><option value="presales">售前交流</option><option value="tender">投标方案</option><option value="product">产品介绍</option></select></label>
        <label>目标页数<select v-model="creation.form.targetPageCount"><option value="auto">自动</option><option value="1">1 页</option><option value="3">3 页</option><option value="5">5 页</option><option value="6">6 页</option><option value="8">8 页</option><option value="10">10 页</option></select></label>
        <label>视觉风格<select v-model="creation.form.styleProfile"><option value="consulting_blue">咨询商务</option><option value="consulting_classic">SIE 咨询（兼容）</option><option value="tech_dark">科技感</option><option value="minimal_white">极简</option></select></label>
        <label>独立配色<select v-model="creation.form.paletteId"><option value="consulting_classic">深红灰白</option><option value="consulting_blue">咨询蓝橙</option><option value="tech_dark">科技深色</option><option value="minimal_white">极简白底</option></select></label>
        <label>打磨档位<select v-model="creation.form.polishEffort"><option value="fast">快速</option><option value="balanced">均衡</option></select></label>
        <label>模板模式<select v-model="creation.form.templateMode"><option value="free">自由设计</option><option value="reference">参考模板</option><option value="reuse">沿用上次</option><option value="strict_template">严格模板</option></select></label>
      </div>
      <div class="template-choice"><div><strong>模板</strong><p v-if="selectedTemplate">{{ selectedTemplate.label }}<span> · {{ selectedTemplate.summary }}</span></p><p v-else>暂未选择模板</p></div><button type="button" class="secondary-button" @click="galleryOpen = true">浏览模板</button></div>

      <footer class="form-actions"><button v-if="canGenerateOutline" type="button" class="secondary-button" :disabled="busy" @click="makeOutline">{{ busy ? '正在生成大纲…' : '生成并编辑大纲' }}</button><button type="button" class="primary-button" :disabled="busy" @click="submitTask">{{ busy ? '正在创建…' : '直接创建任务' }}</button></footer>
      <p v-if="creation.form.legacyWorkflowMode" class="legacy-note">草稿中的历史入口“{{ creation.form.legacyWorkflowMode }}”已保留兼容记录；当前仅开放两种可用创建方式。</p>
    </div>
    <OutlineEditorPanel v-else :outline="outline" :busy="busy" @confirm="confirmEditedOutline" @cancel="outline = null" />
    <TemplateGalleryDialog v-model:open="galleryOpen" :selected-id="creation.form.selectedTemplateId" @select="templateChosen" />
  </section>
</template>

<style scoped>
.create-view { max-width:930px; }
.mode-tabs { display:flex; gap:3px; width:max-content; margin:24px 0 21px; border:1px solid var(--border-subtle); border-radius:9px; background:var(--surface-rail); padding:3px; }
.mode-tabs button { min-height:34px; border:0; border-radius:6px; background:transparent; padding:0 14px; color:var(--text-secondary); font-size:12px; }
.mode-tabs button.active { background:var(--surface-panel); color:var(--text-primary); box-shadow:var(--shadow-card); font-weight:600; }
.creation-form { border:1px solid var(--border-subtle); border-radius:14px; background:var(--surface-panel); padding:22px; box-shadow:var(--shadow-card); }
.field-block,.parameters-grid label { display:grid; gap:7px; color:var(--text-secondary); font-size:12px; font-weight:550; }
.field-block textarea,.parameters-grid select { width:100%; border:1px solid var(--border-default); border-radius:8px; background:var(--surface-panel); padding:10px 11px; color:var(--text-primary); font-size:13px; font-weight:400; }
.field-block textarea { resize:vertical; line-height:1.55; }
.document-box { margin-top:18px; border:1px dashed var(--border-strong); border-radius:10px; background:var(--surface-subtle); padding:14px; }
.upload-actions { display:flex; align-items:center; gap:10px; margin-top:10px; color:var(--text-muted); font-size:11px; }
.source-list { display:grid; gap:5px; margin:12px 0 0; padding:0; list-style:none; }
.source-list li { overflow:hidden; border-radius:6px; background:var(--surface-panel); padding:7px 9px; color:var(--text-secondary); font-size:11px; text-overflow:ellipsis; white-space:nowrap; }
.source-list small { color:var(--text-muted); }
.clear-sources { margin-top:8px; border:0; background:transparent; padding:0; color:#8e4a4a; font-size:11px; }
.source-hint { margin:10px 0 0; color:var(--text-muted); font-size:10px; line-height:1.45; }
.parameters-grid { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:13px; margin-top:20px; }
.parameters-grid select { min-height:38px; padding:0 9px; }
.template-choice { display:flex; align-items:center; justify-content:space-between; gap:15px; margin-top:18px; border-top:1px solid var(--border-subtle); padding-top:14px; }
.template-choice strong { font-size:12px; }
.template-choice p { margin:4px 0 0; color:var(--text-muted); font-size:11px; }
.template-choice p span { color:var(--text-secondary); }
.secondary-button,.primary-button { min-height:37px; border-radius:8px; padding:0 13px; font-size:12px; font-weight:600; }
.secondary-button { border:1px solid var(--border-default); background:var(--surface-panel); color:var(--text-primary); }
.secondary-button:hover { background:var(--surface-hover); }
.primary-button { border:0; background:var(--action-primary-bg); color:white; }
.primary-button:hover { background:var(--action-primary-hover); }
.primary-button:disabled,.secondary-button:disabled { opacity:.5; cursor:wait; }
.form-actions { display:flex; justify-content:flex-end; gap:8px; margin-top:20px; }
.legacy-note { color:var(--text-muted); font-size:10px; }
@media(max-width:700px){.parameters-grid{grid-template-columns:repeat(2,minmax(0,1fr))}.creation-form{padding:15px}}
@media(max-width:480px){.parameters-grid{grid-template-columns:1fr}.form-actions{flex-wrap:wrap}.form-actions button{flex:1}.template-choice{align-items:flex-start}}
</style>
