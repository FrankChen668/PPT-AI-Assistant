<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { ChevronDown, Save, WandSparkles } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import type { SlideState, SlideDraft } from '@/api/slides'

const props = defineProps<{ project: string; slide: SlideState | null; busy?: boolean; canMutate: boolean }>()
const emit = defineEmits<{ generate: [request: { draft: SlideDraft; iterationNote: string; candidate: boolean }]; saveDraft: [draft: SlideDraft] }>()
const note = ref('')
const editMode = ref<'local' | 'polish'>('local')
const draft = reactive<SlideDraft>({ page_type: 'content', content_handling: 'preserve', page_style: 'business_simple', title: '', prompt: '' })
const storageKey = computed(() => props.slide ? `workbench.slideDraft.v1:${encodeURIComponent(props.project)}:${String(props.slide.slide_id)}` : '')

function hydrate() {
  Object.assign(draft, {
    page_type: props.slide?.page_type || 'content',
    content_handling: props.slide?.content_handling || 'preserve',
    page_style: props.slide?.page_style || 'business_simple',
    title: props.slide?.title || '',
    prompt: props.slide?.prompt || '',
  })
  note.value = ''
  editMode.value = 'local'
  try {
    const saved = storageKey.value ? JSON.parse(localStorage.getItem(storageKey.value) || 'null') as Record<string, unknown> | null : null
    if (saved) {
      for (const key of ['page_type', 'content_handling', 'page_style', 'title', 'prompt'] as const) {
        if (typeof saved[key] === 'string') draft[key] = saved[key] as string
      }
      note.value = typeof saved.note === 'string' ? saved.note : ''
      editMode.value = saved.editMode === 'polish' ? 'polish' : 'local'
    }
  } catch { /* A bad local draft must not block page editing. */ }
}

function persist() {
  if (!storageKey.value) return
  try { localStorage.setItem(storageKey.value, JSON.stringify({ ...draft, note: note.value, editMode: editMode.value })) } catch { /* Local drafts are optional. */ }
}

watch(storageKey, hydrate, { immediate: true })
watch([draft, note, editMode], persist, { deep: true })

function generate() {
  const instruction = editMode.value === 'polish'
    ? ['请统一美化整页，保持原意和事实不变。', note.value.trim()].filter(Boolean).join('\n')
    : note.value.trim()
  emit('generate', { draft: { ...draft }, iterationNote: instruction, candidate: Boolean(props.slide?.has_svg) })
}
</script>

<template>
  <section v-if="slide && !slide.has_svg" class="blank-card" aria-label="本页内容" data-testid="blank-slide-direct">
    <header><div><span>本页内容</span><p>写下这一页的标题和要点，确认后直接生成。</p></div><Button :disabled="!canMutate || busy || !draft.prompt.trim()" @click="generate"><WandSparkles />{{ busy ? '正在生成…' : '生成本页' }}</Button></header>
    <div class="blank-fields">
      <label>页面标题<input v-model="draft.title" :disabled="!canMutate || busy" placeholder="一句话概括本页" /></label>
      <label>标题或要点<textarea v-model="draft.prompt" :disabled="!canMutate || busy" rows="4" placeholder="输入本页主题，或粘贴要呈现的原文" /></label>
    </div>
    <details class="page-settings"><summary><ChevronDown />页面设置</summary><div class="settings-grid">
      <label>页面类型<select v-model="draft.page_type"><option value="content">内容页</option><option value="cover">封面</option><option value="toc">目录页</option><option value="section">章节页</option></select></label>
      <label>内容处理<select v-model="draft.content_handling"><option value="preserve">忠实保留</option><option value="polish">简洁润色</option><option value="expand">适度展开</option></select></label>
      <label>视觉风格<select v-model="draft.page_style"><option value="business_simple">商务简洁</option><option value="software_consulting">软件咨询</option><option value="">沿用作品风格</option></select></label>
    </div></details>
  </section>

  <section v-else-if="slide" class="edit-bar" aria-label="页面修改">
    <div class="iteration-row">
      <label for="iteration-note">一句话改稿</label>
      <textarea id="iteration-note" v-model="note" :disabled="!canMutate || busy" rows="2" placeholder="例如：突出交付风险，保留现有数据和结构。" />
      <select v-model="editMode" :disabled="!canMutate || busy" aria-label="改稿方式"><option value="local">局部修改</option><option value="polish">整页美化</option></select>
      <Button :disabled="!canMutate || busy || !note.trim()" @click="generate"><WandSparkles />{{ busy ? '正在生成…' : '生成候选版' }}</Button>
    </div>
    <details class="page-settings"><summary><ChevronDown />本页设置</summary><div class="settings-grid">
      <label>页面类型<select v-model="draft.page_type"><option value="content">内容页</option><option value="cover">封面</option><option value="toc">目录页</option><option value="section">章节页</option></select></label>
      <label>内容处理<select v-model="draft.content_handling"><option value="preserve">忠实保留</option><option value="polish">简洁润色</option><option value="expand">适度展开</option></select></label>
      <label>视觉风格<select v-model="draft.page_style"><option value="business_simple">商务简洁</option><option value="software_consulting">软件咨询</option><option value="">沿用作品风格</option></select></label>
      <label>页面标题<input v-model="draft.title" /></label>
      <label class="wide">本页提示<textarea v-model="draft.prompt" rows="3" /></label>
      <div class="save-draft"><Button variant="outline" size="sm" :disabled="!canMutate || busy" @click="emit('saveDraft', { ...draft })"><Save />保存本页设置</Button></div>
    </div></details>
  </section>
</template>

<style scoped>
.blank-card,.edit-bar{display:grid;gap:12px;border-top:1px solid var(--border-subtle);padding:14px 18px;background:var(--surface-panel)}.edit-bar{min-width:0;container-type:inline-size}
.blank-card{max-width:920px;width:calc(100% - 40px);margin:20px auto;border:1px solid var(--border-subtle);border-radius:14px;box-shadow:var(--shadow-card)}
.blank-card>header{display:flex;align-items:center;justify-content:space-between;gap:16px}.blank-card>header span{font-size:15px;font-weight:650}.blank-card p{margin:4px 0 0;color:var(--text-muted);font-size:12px}
.blank-fields,.settings-grid{display:grid;grid-template-columns:1fr 1fr;gap:12px}.blank-fields label,.settings-grid label{display:grid;gap:6px;color:var(--text-secondary);font-size:11px}.blank-fields input,.blank-fields textarea,.settings-grid input,.settings-grid textarea,.settings-grid select,.iteration-row>select{width:100%;border:1px solid var(--border-default);border-radius:8px;padding:9px 10px;background:var(--surface-page);color:var(--text-primary);font:inherit;resize:vertical}.blank-fields label:nth-child(2),.settings-grid .wide{grid-column:1/-1}
.iteration-row{display:grid;grid-template-columns:110px minmax(180px,1fr) 128px auto;align-items:center;gap:9px}.iteration-row>label{font-size:11px;font-weight:600;color:var(--text-secondary)}.iteration-row>textarea{min-width:0;border:1px solid var(--border-default);border-radius:8px;padding:8px 10px;background:var(--surface-page);color:var(--text-primary);font:inherit;resize:vertical}.iteration-row :deep(button),.blank-card :deep(button){height:36px;font-size:11px}.iteration-row svg,.blank-card svg,.save-draft svg{width:14px;height:14px}
.page-settings{border-top:1px solid var(--border-subtle);padding-top:9px}.page-settings summary{display:flex;align-items:center;gap:5px;width:max-content;color:var(--text-muted);font-size:10px;cursor:pointer;list-style:none}.page-settings summary::-webkit-details-marker{display:none}.page-settings summary svg{width:13px;height:13px;transition:transform .15s}.page-settings[open] summary svg{transform:rotate(180deg)}.settings-grid{padding-top:10px}.save-draft{grid-column:1/-1;display:flex;justify-content:flex-end}
@container (max-width:620px){.iteration-row{grid-template-columns:minmax(0,1fr) 128px}.iteration-row>label,.iteration-row :deep(button){grid-column:1/-1}.iteration-row :deep(button){width:100%;justify-content:center}}
@media(max-width:760px){.iteration-row{grid-template-columns:1fr}.blank-fields,.settings-grid{grid-template-columns:1fr}.blank-fields label:nth-child(2),.settings-grid .wide,.save-draft{grid-column:auto}.blank-card{width:calc(100% - 24px);margin:12px auto}.blank-card>header{align-items:flex-start;flex-direction:column}}
</style>
