<script setup lang="ts">
import { ref, watch } from 'vue'
import { Clock3, RotateCcw, X } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import type { ProjectStatus, Revision, SlideState } from '@/api/slides'

const props = defineProps<{ open: boolean; slide: SlideState | null; revisions: Revision[]; status: ProjectStatus | null; canMutate: boolean }>()
const emit = defineEmits<{ close: []; loadRevisions: []; restore: [revision: Revision]; review: [payload: Record<string, unknown>] }>()
const tab = ref<'history' | 'delivery'>('history')
const score = ref<number | null>(null)
const notes = ref('')
watch(() => props.slide, (slide) => { score.value = Number(slide?.review_score) || null; notes.value = String(slide?.review_notes || '') }, { immediate: true })
watch(() => [props.open, props.slide?.slide_id] as const, ([open]) => { if (open) emit('loadRevisions') })
function restore(revision: Revision) {
  const label = String(revision.modified_at || revision.name || revision.revision_id || revision.id || '此版本')
  if (window.confirm(`恢复到 ${label}？当前页会生成一个新的版本记录。`)) emit('restore', revision)
}
</script>

<template>
  <aside v-if="open" class="inspector" aria-label="页面信息">
    <header><div><strong>{{ slide?.title || `第 ${slide?.slide_no ?? '—'} 页` }}</strong></div><button type="button" aria-label="关闭页面信息" @click="emit('close')"><X /></button></header>
    <nav class="tabs" aria-label="页面信息分区"><button :aria-selected="tab === 'history'" @click="tab = 'history'">版本历史</button><button :aria-selected="tab === 'delivery'" @click="tab = 'delivery'">页面信息</button></nav>
    <section v-if="tab === 'history'" class="inspector-body">
      <div class="section-head"><h3>页面版本</h3><button type="button" @click="emit('loadRevisions')">更新列表</button></div>
      <p v-if="!revisions.length" class="empty">暂无可恢复版本。</p>
      <article v-for="(revision, index) in revisions" :key="String(revision.name || revision.revision_id || revision.id || index)" class="revision-card"><div class="revision-mark"><Clock3 /></div><div class="revision-copy"><strong>{{ revision.title || revision.version || `版本 ${revisions.length - index}` }}</strong><small>{{ revision.modified_at || revision.name || revision.revision_id || revision.id || '历史快照' }}</small><p>{{ revision.prompt || '此版本包含页面草稿与生成结果。' }}</p></div><Button size="sm" variant="outline" :disabled="!canMutate" @click="restore(revision)"><RotateCcw />恢复</Button></article>
    </section>
    <section v-else class="inspector-body">
      <div class="info-card"><h3>页面内容</h3><dl><dt>页序</dt><dd>第 {{ slide?.slide_no ?? '—' }} 页</dd><dt>类型</dt><dd>{{ slide?.page_type || '内容页' }}</dd><dt>页面状态</dt><dd>{{ slide?.has_svg ? '已生成' : '待生成' }}</dd><dt>人工复核</dt><dd>{{ slide?.review_score ? `${slide.review_score}/5` : '未复核' }}</dd><dt>允许继续改稿</dt><dd>{{ slide?.review_usable_for_next_edit == null ? '未确认' : slide.review_usable_for_next_edit ? '是' : '否' }}</dd></dl></div>
      <div class="info-card"><h3>PPTX 导出</h3><p class="empty">{{ status?.delivery_approved ? '当前作品可导出。' : status?.delivery_blocked ? '当前内容尚不能导出；点击顶部按钮查看原因。' : '导出时会自动检查。' }}</p></div>
      <div class="info-card review-form"><h3>人工复核记录</h3><label>评分<input v-model.number="score" type="number" min="1" max="5" /></label><label>备注<textarea v-model="notes" rows="3" /></label><Button size="sm" variant="outline" :disabled="!slide || !canMutate" @click="emit('review', { score, notes, usable_for_next_edit: slide?.review_usable_for_next_edit ?? null, pptx_editable: slide?.review_pptx_editable ?? null, issue_tags: slide?.review_issue_tags || [] })">保存复核</Button></div>
    </section>
  </aside>
</template>

<style scoped>
.inspector{position:absolute;z-index:8;top:0;right:0;bottom:0;display:flex;width:min(390px,90vw);flex-direction:column;border-left:1px solid var(--border-subtle);background:var(--surface-panel);box-shadow:var(--shadow-pop)}.inspector header{display:flex;align-items:center;justify-content:space-between;gap:12px;border-bottom:1px solid var(--border-subtle);padding:15px 17px}.inspector header p{margin:0 0 4px;color:var(--text-muted);font-size:8px;letter-spacing:.1em}.inspector header strong{font-size:13px}.inspector header button{display:grid;width:30px;height:30px;place-items:center;border:0;border-radius:7px;background:transparent;color:var(--text-muted)}.inspector header svg{width:16px;height:16px}.tabs{display:flex;gap:4px;border-bottom:1px solid var(--border-subtle);padding:7px 12px}.tabs button{border:0;border-radius:6px;padding:8px 10px;background:transparent;color:var(--text-muted);font-size:10px}.tabs button[aria-selected=true]{background:var(--surface-active);color:var(--text-primary)}.inspector-body{display:grid;align-content:start;gap:12px;overflow:auto;padding:15px}.section-head{display:flex;align-items:center;justify-content:space-between}.section-head h3,.info-card h3{margin:0;font-size:11px}.section-head button{border:0;background:transparent;color:var(--text-muted);font-size:10px}.empty{margin:0;color:var(--text-muted);font-size:10px}.revision-card{display:flex;align-items:flex-start;gap:9px;border:1px solid var(--border-subtle);border-radius:9px;padding:10px}.revision-mark{display:grid;width:27px;height:27px;flex:0 0 auto;place-items:center;border-radius:7px;background:var(--surface-rail);color:var(--text-secondary)}.revision-mark svg{width:14px;height:14px}.revision-copy{min-width:0;flex:1}.revision-copy strong{display:block;font-size:10px}.revision-copy small,.revision-copy p{display:block;margin:4px 0 0;color:var(--text-muted);font-size:9px}.revision-copy p{line-height:1.4}.revision-card button{height:28px}.revision-card button :deep(svg){width:13px;height:13px}.info-card{display:grid;gap:10px;border:1px solid var(--border-subtle);border-radius:9px;padding:12px}.info-card dl{display:grid;grid-template-columns:1fr auto;gap:9px;margin:0;font-size:10px}.info-card dt{color:var(--text-muted)}.info-card dd{margin:0;color:var(--text-primary);text-align:right}.info-card ul{display:grid;gap:8px;margin:0;padding:0;list-style:none}.info-card li{display:flex;justify-content:space-between;gap:12px;font-size:9px}.info-card li span{color:var(--text-muted)}.info-card li strong{max-width:130px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.review-form label{display:grid;gap:5px;color:var(--text-muted);font-size:9px}.review-form input,.review-form textarea{border:1px solid var(--border-default);border-radius:7px;padding:7px;color:var(--text-primary);font:inherit;font-size:10px}.review-form input{width:65px}
</style>
