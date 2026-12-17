<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ArrowRight, FileImage, FilePlus2 } from 'lucide-vue-next'
import { getProjectStatus, getVisualModel, startVisualReplica, uploadVisualSource, type VisualModelInfo, type VisualUpload } from '@/api/tasks'
import { reconstructVisualSlide, saveSlideDraft, type SlideState } from '@/api/slides'
import { useCreationStore } from '@/stores/creation'
import { useRecentTasksStore } from '@/stores/recentTasks'
import { useTasksStore } from '@/stores/tasks'
import { useToastStore } from '@/stores/toast'

const router = useRouter()
const creation = useCreationStore()
const tasks = useTasksStore()
const recentTasks = useRecentTasksStore()
const toast = useToastStore()
const title = ref('')
const pageType = ref('content')
const contentHandling = ref('preserve')
const busy = ref(false)
const replicaBusy = ref(false)
const uploading = ref(false)
const replicaFileInput = ref<HTMLInputElement | null>(null)
const selectedReplicaFile = ref<File | null>(null)
const stagedReplica = ref<VisualUpload | null>(null)
const visualModel = ref<VisualModelInfo | null>(null)
const replicaMode = ref<'auto' | 'editable_first' | 'fidelity_first'>('auto')

onMounted(() => {
  creation.restoreDraft()
  void getVisualModel().then((result) => { visualModel.value = result.data ?? null }).catch(() => { visualModel.value = { available: false, provider: 'Gemini', model: '' } })
})
watch(() => creation.form, creation.saveDraft, { deep: true })

function saveForLater() {
  creation.saveDraft()
  toast.show('内容已保存在本机。')
}

async function startPage() {
  const prompt = creation.form.prompt.trim()
  if (!prompt) { toast.show('先写下本页主题或内容。', 'error'); return }
  busy.value = true
  try {
    const response = await tasks.create({ ...creation.buildPayload(), deck_type: 'single', page_count: 1, workflow_mode: 'prompt_deck', source_inputs: [], prompt })
    const taskId = response.data?.task_id
    const project = response.data?.project
    if (!taskId) throw new Error('作品创建失败，请稍后重试。')
    recentTasks.visit(taskId)
    recentTasks.remember(taskId, { title: title.value.trim() || prompt.split(/\r?\n/)[0].slice(0, 48) })
    void tasks.refresh().catch(() => undefined)
    if (project) {
      try {
        const status = await getProjectStatus(project)
        const slides = (status.data as (typeof status.data & { slides?: SlideState[] }) | undefined)?.slides || []
        const firstSlide = slides.find((slide) => Number(slide.slide_no) === 1) || slides[0]
        if (firstSlide) await saveSlideDraft(project, firstSlide.slide_id, {
          page_type: pageType.value,
          content_handling: contentHandling.value,
          page_style: firstSlide.page_style || 'business_simple',
          title: title.value.trim() || prompt.split(/\r?\n/)[0].slice(0, 48),
          prompt,
        })
      } catch { /* The text remains in the creation draft if initial page metadata cannot be saved. */ }
    }
    await router.push({ name: 'task-detail', params: { id: taskId } })
    toast.show('本页已创建，可在画布中生成。')
  } catch (error) {
    toast.show(error instanceof Error ? error.message : '作品创建失败，请稍后重试。', 'error')
  } finally { busy.value = false }
}

function openAdvanced() {
  creation.saveDraft()
  void router.push('/new/advanced')
}

function bytesToBase64(bytes: Uint8Array) {
  let binary = ''
  for (let offset = 0; offset < bytes.length; offset += 0x8000) binary += String.fromCharCode(...bytes.subarray(offset, Math.min(offset + 0x8000, bytes.length)))
  return btoa(binary)
}

async function uploadReplicaFile() {
  const file = selectedReplicaFile.value
  if (!file || uploading.value) return
  const suffix = file.name.split('.').pop()?.toLowerCase() || ''
  if (!['png', 'jpg', 'jpeg', 'webp', 'pdf'].includes(suffix)) { toast.show('请选择 PNG、JPEG、WebP 或 PDF 文件。', 'error'); return }
  if (file.size > 20 * 1024 * 1024) { toast.show('单个文件最大 20 MiB。', 'error'); return }
  uploading.value = true
  stagedReplica.value = null
  try {
    const response = await uploadVisualSource(file.name, bytesToBase64(new Uint8Array(await file.arrayBuffer())))
    if (!response.data) throw new Error('服务端没有返回分页预览。')
    stagedReplica.value = response.data
    toast.show(`已读取 ${response.data.page_count} 页，可以开始复刻。`)
  } catch (error) {
    toast.show(error instanceof Error ? error.message : '素材上传失败；已保留文件，可重新上传。', 'error')
  } finally {
    uploading.value = false
    if (replicaFileInput.value) replicaFileInput.value.value = ''
  }
}

function onReplicaFileSelected(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  selectedReplicaFile.value = file
  stagedReplica.value = null
  void uploadReplicaFile()
}

function dropReplicaFile(event: DragEvent) {
  event.preventDefault()
  const file = event.dataTransfer?.files?.[0]
  if (!file) return
  selectedReplicaFile.value = file
  stagedReplica.value = null
  void uploadReplicaFile()
}

async function startReplica() {
  if (replicaBusy.value) return
  if (!stagedReplica.value) {
    await uploadReplicaFile()
    if (!stagedReplica.value) return
  }
  replicaBusy.value = true
  try {
    const created = await startVisualReplica(stagedReplica.value.upload_id, replicaMode.value)
    const taskId = created.data?.task_id
    const project = created.data?.project
    if (!taskId || !project) throw new Error('复刻任务创建失败。')
    recentTasks.visit(taskId)
    recentTasks.remember(taskId, { title: selectedReplicaFile.value?.name || '图片复刻' })
    void tasks.refresh().catch(() => undefined)
    await router.push({ name: 'task-detail', params: { id: taskId } })
    for (let pageNo = 1; pageNo <= (created.data?.page_count || 0); pageNo += 1) {
      try { await reconstructVisualSlide(project, pageNo, replicaMode.value) }
      catch (error) {
        toast.show(`第 ${pageNo} 页复刻未完成；原图已保留，可在该页重试：${error instanceof Error ? error.message : '请求失败'}`, 'error')
        return
      }
    }
    toast.show('逐页复刻已完成，可继续编辑并对照原图。')
  } catch (error) {
    toast.show(error instanceof Error ? error.message : '复刻任务创建失败。', 'error')
  } finally { replicaBusy.value = false }
}
</script>

<template>
  <section class="workspace-home" aria-labelledby="home-title">
    <header class="home-heading">
      <div><p class="home-greeting">从一页开始</p><h1 id="home-title">你想先做什么？</h1><p>写下内容，或从图片与 PDF 复刻一页。</p></div>
    </header>

    <div class="entry-grid">
      <section class="entry-card creation-card" aria-labelledby="page-entry-title">
        <div class="entry-heading"><span class="entry-icon"><FilePlus2 aria-hidden="true" /></span><div><h2 id="page-entry-title">逐页创作</h2><p>输入本页主题或粘贴原文，接着在画布里编辑。</p></div></div>
        <form class="page-form" @submit.prevent="startPage">
          <label>页面标题<input v-model="title" aria-label="页面标题" placeholder="例如：储能项目阶段进展" /></label>
          <label>本页内容<textarea v-model="creation.form.prompt" rows="6" placeholder="写下这一页要表达的结论、事实或要点…" /></label>
          <div class="quick-options">
            <label>页面类型<select v-model="pageType"><option value="content">内容页</option><option value="cover">封面</option><option value="toc">目录</option><option value="section">章节页</option></select></label>
            <label>视觉风格<select v-model="creation.form.styleProfile"><option value="consulting_blue">咨询商务</option><option value="consulting_classic">深红灰白</option><option value="tech_dark">科技深色</option><option value="minimal_white">极简白底</option></select></label>
            <label>原文处理<select v-model="contentHandling"><option value="preserve">忠实保留</option><option value="flexible">允许精简</option></select></label>
          </div>
          <div class="form-actions"><button type="button" class="save-button" @click="saveForLater">保存内容</button><button type="submit" class="start-button" :disabled="busy">{{ busy ? '正在创建…' : '进入画布' }}<ArrowRight aria-hidden="true" /></button></div>
        </form>
        <button type="button" class="advanced-link" @click="openAdvanced">需要整套多页大纲？打开更多创建选项 <ArrowRight aria-hidden="true" /></button>
      </section>

      <section class="entry-card replica-card" aria-labelledby="replica-entry-title">
        <span class="entry-icon replica-icon"><FileImage aria-hidden="true" /></span>
        <div class="replica-copy"><h2 id="replica-entry-title">图片 / PDF 深度复刻</h2><p>上传参考图片或 PDF，按原页生成可编辑幻灯片。</p></div>
        <div class="replica-dropzone" @dragover.prevent @drop="dropReplicaFile">
          <input ref="replicaFileInput" type="file" accept="image/png,image/jpeg,image/webp,application/pdf,.png,.jpg,.jpeg,.webp,.pdf" class="visually-hidden" @change="onReplicaFileSelected" />
          <button type="button" class="replica-select" :disabled="uploading || replicaBusy" @click="replicaFileInput?.click()">{{ uploading ? '正在读取素材…' : selectedReplicaFile ? '更换图片或 PDF' : '选择图片或 PDF' }}</button>
          <span>也可将文件拖到这里 · 单个文件最大 20 MiB</span>
        </div>
        <div v-if="selectedReplicaFile" class="replica-file-row"><span>{{ selectedReplicaFile.name }}</span><button v-if="!stagedReplica" type="button" :disabled="uploading" @click="uploadReplicaFile">{{ uploading ? '读取中…' : '重新上传' }}</button></div>
        <div v-if="stagedReplica" class="replica-preview" aria-label="原图分页预览">
          <div v-for="page in stagedReplica.pages" :key="page.page_no" class="replica-thumb"><img :src="page.preview_url" :alt="`原图第 ${page.page_no} 页`" /><span>第 {{ page.page_no }} 页</span></div>
        </div>
        <div class="replica-options">
          <label>复刻侧重<select v-model="replicaMode"><option value="auto">自动</option><option value="editable_first">编辑优先</option><option value="fidelity_first">还原优先</option></select></label>
          <span class="replica-status"><span class="status-dot" :class="{ ready: stagedReplica }" />{{ stagedReplica ? `已读取 ${stagedReplica.page_count} 页` : '等待选择素材' }}</span>
        </div>
        <p class="replica-note">{{ visualModel?.available ? `素材将发送至 ${visualModel.provider} ${visualModel.model} 进行解析。` : visualModel?.message || '正在检查视觉模型连接…' }}</p>
        <button class="replica-start" type="button" :disabled="replicaBusy || uploading || !stagedReplica || !visualModel?.available" @click="startReplica">{{ replicaBusy ? '正在启动逐页复刻…' : '开始复刻' }}</button>
      </section>
    </div>
  </section>
</template>

<style scoped>
.workspace-home{max-width:1240px;min-height:100vh;margin:0 auto;padding:76px 54px 48px}.home-heading{margin-bottom:34px}.home-greeting{margin:0 0 10px;color:var(--text-muted);font-size:12px}.home-heading h1{margin:0;font-size:29px;font-weight:600;letter-spacing:-.035em}.home-heading>div>p:last-child{margin:11px 0 0;color:var(--text-secondary);font-size:14px}.entry-grid{display:grid;grid-template-columns:minmax(0,1fr) minmax(300px,1fr);align-items:stretch;gap:18px}.entry-card{min-width:0;border:1px solid var(--border-subtle);border-radius:16px;background:var(--surface-panel);box-shadow:var(--shadow-card)}.creation-card{padding:24px}.entry-heading{display:flex;align-items:center;gap:13px;margin-bottom:22px}.entry-icon{display:grid;width:42px;height:42px;flex:0 0 auto;place-items:center;border-radius:12px;background:#f1f2f5;color:#343a46}.entry-icon svg{width:20px;height:20px}.entry-heading h2,.replica-copy h2{margin:0;font-size:16px;font-weight:600}.entry-heading p,.replica-copy p{margin:6px 0 0;color:var(--text-muted);font-size:12px;line-height:1.5}.page-form{display:grid;gap:14px}.page-form>label,.quick-options label{display:grid;gap:7px;color:var(--text-secondary);font-size:11px;font-weight:500}.page-form input,.page-form textarea,.page-form select{width:100%;box-sizing:border-box;border:1px solid var(--border-default);border-radius:8px;padding:10px 11px;background:#fff;color:var(--text-primary);font:inherit;font-size:12px}.page-form input,.quick-options select{height:38px}.page-form textarea{min-height:124px;resize:vertical;line-height:1.6}.quick-options{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px}.quick-options select{padding:0 8px}.form-actions{display:flex;justify-content:flex-end;gap:9px;margin-top:2px}.form-actions button,.replica-card>button{display:inline-flex;min-height:38px;align-items:center;justify-content:center;gap:8px;border-radius:8px;padding:0 14px;font-size:11px}.save-button{border:1px solid var(--border-default);background:white;color:var(--text-secondary)}.start-button{border:1px solid #17181b;background:#17181b;color:#fff}.start-button svg{width:14px;height:14px}.start-button:disabled{opacity:.6;cursor:wait}.advanced-link{display:flex;align-items:center;gap:5px;margin:17px 0 0;border:0;background:transparent;color:var(--text-muted);font-size:10px}.advanced-link:hover{color:var(--text-primary)}.advanced-link svg{width:12px;height:12px}.replica-card{display:flex;min-height:100%;flex-direction:column;align-items:flex-start;padding:25px;background:linear-gradient(160deg,#fff 0%,#fbfbfc 100%)}.replica-icon{background:#f4f0e9;color:#665334}.replica-copy{margin-top:18px}.replica-copy p{max-width:270px}.replica-status{display:flex;align-items:center;gap:8px;margin-top:31px;border:1px solid #e5e7eb;border-radius:999px;padding:7px 11px;color:var(--text-secondary);font-size:10px}.status-dot{width:7px;height:7px;border-radius:50%;background:#a6a8ae}.replica-note{max-width:270px;margin:15px 0 22px;color:var(--text-muted);font-size:11px;line-height:1.65}.replica-card>button{width:100%;margin-top:auto;border:1px solid var(--border-subtle);background:#f5f5f6;color:var(--text-muted);cursor:not-allowed}@media(max-width:900px){.workspace-home{padding:46px 28px}.entry-grid{grid-template-columns:1fr}.replica-card{min-height:260px}.replica-status{margin-top:22px}}@media(max-width:620px){.workspace-home{padding:28px 16px}.home-heading h1{font-size:24px}.creation-card,.replica-card{padding:18px}.quick-options{grid-template-columns:1fr}.form-actions{justify-content:stretch}.form-actions button{flex:1}}
.replica-dropzone{display:flex;width:100%;box-sizing:border-box;min-height:62px;align-items:center;justify-content:center;gap:12px;margin-top:18px;border:1px dashed #c6c9d0;border-radius:10px;background:#fafbfc;padding:10px}.visually-hidden{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;clip-path:inset(50%)}.replica-select,.replica-start{display:inline-flex;min-height:38px;align-items:center;justify-content:center;border-radius:8px;padding:0 14px;font-size:11px}.replica-select{border:1px solid var(--border-default);background:#fff;color:var(--text-primary)}.replica-dropzone>span{color:var(--text-muted);font-size:10px}.replica-file-row{display:flex;width:100%;box-sizing:border-box;align-items:center;justify-content:space-between;gap:8px;margin-top:8px;color:var(--text-secondary);font-size:10px}.replica-file-row>span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.replica-file-row button{flex:0 0 auto;border:0;background:transparent;color:#6b5427;font-size:10px}.replica-preview{display:flex;max-width:100%;gap:8px;overflow-x:auto;margin-top:12px;padding:2px}.replica-thumb{flex:0 0 108px;overflow:hidden;border:1px solid var(--border-subtle);border-radius:7px;background:#f5f6f8}.replica-thumb img{display:block;width:100%;height:62px;object-fit:contain;background:#f1f2f3}.replica-thumb span{display:block;padding:5px 7px;color:var(--text-muted);font-size:9px}.replica-options{display:flex;width:100%;align-items:end;justify-content:space-between;gap:10px;margin-top:12px}.replica-options label{display:grid;gap:6px;color:var(--text-secondary);font-size:10px}.replica-options select{min-width:120px;height:34px;border:1px solid var(--border-default);border-radius:7px;background:white;padding:0 8px;color:var(--text-primary);font-size:11px}.replica-card .replica-status{display:flex;align-items:center;gap:7px;border:1px solid #e5e7eb;border-radius:999px;padding:7px 9px;color:var(--text-secondary);font-size:9px}.replica-card .status-dot{width:7px;height:7px;border-radius:50%;background:#a6a8ae}.replica-card .status-dot.ready{background:#258b60}.replica-note{margin:12px 0 14px;color:var(--text-muted);font-size:10px;line-height:1.5}.replica-start{width:100%;margin-top:auto;border:1px solid #17181b;background:#17181b;color:white}.replica-start:disabled,.replica-select:disabled{opacity:.45;cursor:wait}@media(max-width:620px){.replica-dropzone{align-items:flex-start;flex-direction:column}.replica-options{align-items:flex-start;flex-direction:column}}
</style>
