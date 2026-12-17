<script setup lang="ts">
import { computed } from 'vue'
import { newOutlineSlide, outlineBoundaryNoticeText, outlineReviewEntries, invalidateOutlineEvidenceForEdit, type GeneratedOutline, type OutlineSlide } from '@/api/outline'

const props = defineProps<{ outline: GeneratedOutline; busy?: boolean }>()
const emit = defineEmits<{ confirm: [value: { deck_thesis: string; slides: OutlineSlide[] }]; cancel: [] }>()
const hasEmptyTitle = computed(() => props.outline.slides.some((slide) => !slide.title.trim()))

function update(index: number, field: string, value: string) {
  const slide = props.outline.slides[index]
  if (field === 'claims:0') slide.claims = [value, ...slide.claims.slice(1)]
  else if (field.startsWith('claims:')) slide.claims[Number(field.slice(7))] = value
  else if (field === 'body') slide.body = value
  else if (field === 'title') slide.title = value
  invalidateOutlineEvidenceForEdit(slide, field)
}
function addPoint(slide: OutlineSlide) { slide.claims.push(''); invalidateOutlineEvidenceForEdit(slide, `claims:${slide.claims.length - 1}`) }
function removePoint(slide: OutlineSlide, index: number) { slide.claims.splice(index, 1); if (!slide.claims.length) slide.claims.push(''); slide.source_refs = [] }
function addSlide() { props.outline.slides.push(newOutlineSlide(props.outline.slides.length + 1)) }
function move(index: number, delta: number) {
  const target = index + delta
  if (target < 0 || target >= props.outline.slides.length) return
  const slides = props.outline.slides
  ;[slides[index], slides[target]] = [slides[target], slides[index]]
}
function removeSlide(index: number) { props.outline.slides.splice(index, 1) }
function confirm() {
  if (!props.outline.slides.length || hasEmptyTitle.value) return
  emit('confirm', { deck_thesis: props.outline.deck_thesis, slides: props.outline.slides.map((slide) => ({ ...slide, claims: [...slide.claims], source_refs: [...slide.source_refs] })) })
}
</script>

<template>
  <section class="outline-panel" aria-labelledby="outline-title">
    <header class="outline-heading"><div><p class="eyebrow">内容确认</p><h2 id="outline-title">编辑大纲</h2><p>检查每页结论和依据，再确认创建任务。</p></div><button type="button" class="quiet-button" @click="emit('cancel')">返回修改输入</button></header>
    <p v-if="outlineBoundaryNoticeText(outline.claim_boundary_defaulted_count)" class="boundary-notice" role="note">{{ outlineBoundaryNoticeText(outline.claim_boundary_defaulted_count) }}</p>
    <label class="thesis-field">整份演示文稿的核心观点<textarea v-model="outline.deck_thesis" rows="2" /></label>
    <article v-for="(slide, index) in outline.slides" :key="slide.id ?? index" class="outline-card" :aria-label="`第 ${index + 1} 页大纲`">
      <header class="outline-card-head"><span>第 {{ index + 1 }} 页</span><div><button type="button" :disabled="index === 0" aria-label="上移页面" @click="move(index, -1)">↑</button><button type="button" :disabled="index === outline.slides.length - 1" aria-label="下移页面" @click="move(index, 1)">↓</button><button type="button" class="danger-action" aria-label="删除页面" @click="removeSlide(index)">删除</button></div></header>
      <label>页面标题<input :value="slide.title" @input="update(index, 'title', ($event.target as HTMLInputElement).value)" /></label>
      <label>核心结论<textarea :value="slide.claims[0] || ''" rows="2" @input="update(index, 'claims:0', ($event.target as HTMLTextAreaElement).value)" /></label>
      <label>支撑内容<textarea :value="slide.body" rows="3" @input="update(index, 'body', ($event.target as HTMLTextAreaElement).value)" /></label>
      <div class="points-field"><span class="field-caption">要点</span><div v-for="(point, pointIndex) in slide.claims.slice(1)" :key="pointIndex" class="point-row"><input :value="point" :aria-label="`第 ${index + 1} 页要点 ${pointIndex + 1}`" @input="update(index, `claims:${pointIndex + 1}`, ($event.target as HTMLInputElement).value)" /><button type="button" aria-label="删除要点" @click="removePoint(slide, pointIndex + 1)">×</button></div><button type="button" class="add-point" @click="addPoint(slide)">＋ 添加要点</button></div>
      <dl class="review-meta"><div v-for="entry in outlineReviewEntries(slide)" :key="entry.label"><dt>{{ entry.label }}</dt><dd>{{ entry.value }}</dd></div><div><dt>来源缺口</dt><dd>{{ slide.source_refs.length ? '已有标注来源；编辑结论或要点后会清除旧引用。' : '暂无可追溯来源标注。' }}</dd></div></dl>
    </article>
    <footer class="outline-actions"><button type="button" class="quiet-button" @click="addSlide">＋ 添加页面</button><span v-if="hasEmptyTitle" class="validation-note">请填写每页标题。</span><button type="button" class="confirm-button" :disabled="busy || hasEmptyTitle || !outline.slides.length" @click="confirm">{{ busy ? '正在创建…' : '确认大纲并创建任务' }}</button></footer>
  </section>
</template>

<style scoped>
.outline-panel { margin-top:28px; border-top:1px solid var(--border-default); padding-top:25px; }
.outline-heading,.outline-card-head,.outline-actions { display:flex; align-items:center; justify-content:space-between; gap:16px; }
.outline-heading h2 { margin:0; font-size:19px; }
.outline-heading p:last-child { margin:6px 0 0; color:var(--text-muted); font-size:12px; }
.quiet-button,.outline-card-head button,.point-row button,.add-point { min-height:31px; border:1px solid var(--border-subtle); border-radius:7px; background:transparent; padding:0 9px; color:var(--text-secondary); font-size:11px; }
.boundary-notice { margin:18px 0 0; border:1px solid var(--state-warning-border); border-radius:8px; background:var(--state-warning-soft); padding:10px 12px; color:#79511d; font-size:12px; line-height:1.5; }
.thesis-field,.outline-card label,.points-field { display:grid; gap:6px; color:var(--text-secondary); font-size:12px; }
.thesis-field { margin:18px 0; }
.thesis-field textarea,.outline-card input,.outline-card textarea,.point-row input { width:100%; border:1px solid var(--border-default); border-radius:7px; background:var(--surface-panel); padding:9px 10px; color:var(--text-primary); font-size:13px; resize:vertical; }
.outline-card { display:grid; gap:13px; margin-top:12px; border:1px solid var(--border-subtle); border-radius:12px; background:var(--surface-panel); padding:16px; box-shadow:var(--shadow-card); }
.outline-card-head { margin-bottom:2px; color:var(--text-muted); font-size:12px; }
.outline-card-head div { display:flex; gap:5px; }
.outline-card-head button { min-width:30px; }
.outline-card-head button:disabled { opacity:.35; }
.outline-card-head .danger-action,.point-row button { color:#8e4a4a; }
.field-caption { color:var(--text-secondary); }
.point-row { display:flex; gap:6px; }
.point-row button { flex:0 0 32px; font-size:17px; }
.add-point { justify-self:start; }
.review-meta { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:9px; margin:0; border-top:1px solid var(--border-subtle); padding-top:12px; }
.review-meta div { min-width:0; }
.review-meta dt { color:var(--text-muted); font-size:10px; }
.review-meta dd { margin:3px 0 0; color:var(--text-secondary); font-size:11px; line-height:1.45; overflow-wrap:anywhere; }
.outline-actions { margin-top:17px; }
.confirm-button { min-height:38px; border:0; border-radius:8px; background:var(--action-primary-bg); padding:0 14px; color:white; font-size:12px; font-weight:600; }
.confirm-button:disabled { opacity:.45; cursor:not-allowed; }
.validation-note { margin-left:auto; color:var(--state-danger); font-size:11px; }
@media(max-width:620px){.review-meta{grid-template-columns:1fr}.outline-heading{align-items:flex-start;flex-direction:column}.outline-actions{align-items:flex-start;flex-wrap:wrap}.validation-note{margin-left:0}}
</style>
