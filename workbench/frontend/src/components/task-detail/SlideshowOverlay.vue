<script setup lang="ts">
import { computed, onBeforeUnmount, watch } from 'vue'
import { ChevronLeft, ChevronRight, X } from 'lucide-vue-next'
import type { SlideState } from '@/api/slides'
import { makeSlidePreviewUrl } from '@/lib/previewState'

const props = defineProps<{ open: boolean; project: string; slides: SlideState[]; selectedId: number | string | null; versionFor: (slide: SlideState) => string }>()
const emit = defineEmits<{ close: []; select: [id: number | string] }>()
const ordered = computed(() => [...props.slides].sort((a, b) => a.slide_no - b.slide_no))
const currentIndex = computed(() => ordered.value.findIndex((slide) => String(slide.slide_id) === String(props.selectedId)))
const current = computed(() => ordered.value[currentIndex.value] ?? null)
function move(delta: number) { const next = ordered.value[currentIndex.value + delta]; if (next) emit('select', next.slide_id) }
function keydown(event: KeyboardEvent) { if (event.key === 'Escape') emit('close'); if (event.key === 'ArrowRight' || event.key === ' ') { event.preventDefault(); move(1) }; if (event.key === 'ArrowLeft') { event.preventDefault(); move(-1) } }
watch(() => props.open, (open) => {
  if (open) window.addEventListener('keydown', keydown)
  else window.removeEventListener('keydown', keydown)
}, { immediate: true })
onBeforeUnmount(() => window.removeEventListener('keydown', keydown))
</script>

<template>
  <div v-if="open" class="slideshow" role="dialog" aria-modal="true" aria-label="幻灯片放映">
    <header><span>{{ current ? `${current.slide_no} / ${slides.length}` : '幻灯片放映' }}</span><button type="button" aria-label="结束放映" @click="emit('close')"><X /></button></header>
    <button type="button" aria-label="上一页" :disabled="currentIndex <= 0" @click="move(-1)"><ChevronLeft /></button>
    <div class="slide-stage"><iframe v-if="current?.has_svg" :key="`${project}:${current.slide_id}:${versionFor(current)}`" :title="`第 ${current.slide_no} 页放映`" :src="makeSlidePreviewUrl(project, current.slide_id, versionFor(current))" /><div v-else class="empty">{{ current?.last_error || '本页尚无可展示的 SVG。' }}</div></div>
    <button type="button" aria-label="下一页" :disabled="currentIndex < 0 || currentIndex >= ordered.length - 1" @click="move(1)"><ChevronRight /></button>
    <footer>使用 ← / → 翻页，Esc 退出</footer>
  </div>
</template>

<style scoped>
.slideshow{position:fixed;z-index:80;inset:0;display:grid;grid-template-columns:60px minmax(0,1fr) 60px;grid-template-rows:48px minmax(0,1fr) 32px;align-items:center;gap:12px;padding:12px 20px;background:#101113;color:#fff}.slideshow header{grid-column:1/-1;display:flex;align-items:center;justify-content:space-between;font-size:12px}.slideshow header button,.slideshow>button{display:grid;width:38px;height:38px;place-items:center;border:1px solid #ffffff2b;border-radius:9px;background:#ffffff12;color:#fff}.slideshow svg{width:18px;height:18px}.slideshow>button{justify-self:center}.slideshow>button:disabled{opacity:.3}.slide-stage{display:grid;width:100%;max-height:calc(100vh - 120px);aspect-ratio:16/9;place-items:center;overflow:hidden;background:#fff}.slide-stage iframe{width:1280px;height:720px;transform:scale(min(calc((100vw - 180px)/1280),calc((100vh - 120px)/720)));transform-origin:center;border:0}.empty{color:#555;font-size:14px}.slideshow footer{grid-column:1/-1;text-align:center;color:#a4a4a4;font-size:10px}
.slide-stage iframe{width:100%;height:100%;transform:none}
</style>
