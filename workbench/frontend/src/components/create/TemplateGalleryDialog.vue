<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { DialogRoot, DialogPortal, DialogOverlay, DialogContent, DialogTitle, DialogDescription, DialogClose } from 'reka-ui'
import { listTemplates, templateCategoryLabel, templateDisplay, templateSceneLabel, type TemplateCategory, type TemplateRecord } from '@/api/templates'

const props = defineProps<{ open: boolean; selectedId: string }>()
const emit = defineEmits<{ 'update:open': [value: boolean]; select: [template: TemplateRecord] }>()
const categories = ref<TemplateCategory[]>([])
const templates = ref<TemplateRecord[]>([])
const scenes = ref<Record<string, string[]>>({})
const category = ref('all')
const scene = ref('all')
const loadError = ref('')
const visible = computed(() => templates.value.filter((template) => {
  const inCategory = category.value === 'all' || template.category === category.value
  const inScene = scene.value === 'all' || (scenes.value[scene.value] || []).includes(template.id)
  return inCategory && inScene
}))

watch(() => props.open, async (open) => {
  if (!open || templates.value.length) return
  try {
    const response = await listTemplates()
    templates.value = response.data?.templates || []
    categories.value = response.data?.categories || []
    scenes.value = response.data?.quick_lookup || {}
  } catch (error) { loadError.value = (error as Error).message || '模板列表读取失败。' }
})

function display(template: TemplateRecord) { return templateDisplay(template) }
function choose(template: TemplateRecord) { emit('select', template); emit('update:open', false) }
</script>

<template>
  <DialogRoot :open="open" @update:open="emit('update:open', $event)">
    <DialogPortal :disabled="true">
      <DialogOverlay class="gallery-overlay" />
      <DialogContent class="gallery-dialog" aria-describedby="gallery-description">
        <header class="gallery-header"><div><DialogTitle class="gallery-title">选择演示文稿模板</DialogTitle><DialogDescription id="gallery-description">按模板类别或适用场景筛选。品牌名称保留原名。</DialogDescription></div><DialogClose class="gallery-close" aria-label="关闭">×</DialogClose></header>
        <div class="gallery-filters">
          <label>模板类别<select v-model="category"><option value="all">全部类别</option><option v-for="item in categories" :key="item.id" :value="item.id">{{ templateCategoryLabel(item) }}</option></select></label>
          <label>适用场景<select v-model="scene"><option value="all">全部场景</option><option v-for="key in Object.keys(scenes)" :key="key" :value="key">{{ templateSceneLabel(key) }}</option></select></label>
        </div>
        <p v-if="loadError" class="gallery-error" role="alert">{{ loadError }}</p>
        <div v-else-if="!templates.length" class="gallery-empty">{{ open ? '正在读取模板…' : '' }}</div>
        <div v-else-if="!visible.length" class="gallery-empty">当前筛选没有匹配的模板。</div>
        <div v-else class="gallery-grid">
          <button v-for="template in visible" :key="template.id" type="button" class="template-card" :class="{ selected: selectedId === template.id }" :aria-pressed="selectedId === template.id" @click="choose(template)">
            <span class="template-preview" :data-category="template.category"><span>{{ display(template).label.slice(0, 1) }}</span></span>
            <span class="template-card-copy"><strong>{{ display(template).label }}</strong><small>{{ display(template).summary }}</small><em>{{ display(template).tone }}</em></span>
            <span v-if="selectedId === template.id" class="selected-mark">已选</span>
          </button>
        </div>
      </DialogContent>
    </DialogPortal>
  </DialogRoot>
</template>

<style scoped>
.gallery-overlay { position: fixed; z-index: 50; inset: 0; background: var(--surface-backdrop); }
.gallery-dialog { position: fixed; z-index: 51; top: 50%; left: 50%; display: flex; width: min(900px, calc(100vw - 32px)); max-height: min(84vh, 760px); flex-direction: column; transform: translate(-50%,-50%); overflow: hidden; border: 1px solid var(--border-default); border-radius: 16px; background: var(--surface-panel); padding: 22px; box-shadow: var(--shadow-pop); color: var(--text-primary); }
.gallery-header { display:flex; justify-content:space-between; align-items:flex-start; gap:20px; }
.gallery-title { margin:0; font-size:18px; font-weight:650; }
.gallery-header :deep([data-slot=dialog-description]) { display:block; margin-top:6px; color:var(--text-muted); font-size:12px; }
.gallery-close { width:30px; height:30px; border:0; border-radius:7px; background:transparent; color:var(--text-muted); font-size:22px; }
.gallery-filters { display:flex; gap:10px; margin:18px 0 14px; }
.gallery-filters label { display:grid; gap:5px; color:var(--text-muted); font-size:11px; }
.gallery-filters select { min-width:170px; min-height:34px; border:1px solid var(--border-default); border-radius:7px; padding:0 9px; background:var(--surface-panel); color:var(--text-primary); font-size:12px; }
.gallery-grid { display:grid; grid-template-columns:repeat(auto-fill,minmax(250px,1fr)); gap:10px; overflow:auto; padding:1px 3px 4px 1px; }
.template-card { position:relative; display:flex; min-height:114px; gap:11px; border:1px solid var(--border-subtle); border-radius:11px; background:var(--surface-panel); padding:10px; color:var(--text-primary); text-align:left; }
.template-card:hover,.template-card.selected { border-color:var(--border-strong); box-shadow:var(--shadow-card); }
.template-card.selected { outline:2px solid var(--action-primary-bg); outline-offset:-2px; }
.template-preview { display:grid; width:80px; flex:0 0 80px; min-height:92px; place-items:center; border-radius:7px; background:linear-gradient(145deg,#eceef2,#fafafa 48%,#d9dce2); color:#35383e; font-size:28px; font-weight:700; }
.template-preview[data-category=government] { background:linear-gradient(145deg,#dfe5ec,#fafafa 48%,#cbd3df); }
.template-preview[data-category=brand] { background:linear-gradient(145deg,#f1e9e9,#fff 48%,#e4d2d1); }
.template-card-copy { display:grid; align-content:start; gap:5px; min-width:0; padding:3px 0; }
.template-card-copy strong { font-size:13px; }
.template-card-copy small,.template-card-copy em { color:var(--text-muted); font-size:10px; line-height:1.45; }
.template-card-copy em { font-style:normal; }
.selected-mark { position:absolute; top:7px; right:8px; border-radius:20px; background:var(--action-primary-bg); padding:3px 7px; color:white; font-size:9px; }
.gallery-empty,.gallery-error { padding:30px 8px; color:var(--text-muted); font-size:13px; text-align:center; }
.gallery-error { color:var(--state-danger); }
@media(max-width:600px){.gallery-dialog{padding:16px}.gallery-filters{flex-direction:column}.gallery-filters select{width:100%}.gallery-grid{grid-template-columns:1fr}}
</style>
