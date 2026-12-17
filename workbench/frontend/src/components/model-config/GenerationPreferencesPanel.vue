<script setup lang="ts">
import { Sparkles } from 'lucide-vue-next'
import { Switch } from '@/components/ui/switch'
import { useModelConfigStore } from '@/stores/modelConfig'

const store = useModelConfigStore()
function update(value: boolean) { void store.setProgressiveVisualization(value).catch(() => undefined) }
</script>

<template>
  <section class="preferences-panel" aria-label="生成偏好">
    <header><div class="preference-mark"><Sparkles class="size-5" aria-hidden="true" /></div><div><h2>生成体验</h2><p>控制页面生成时的呈现方式。</p></div></header>
    <article class="preference-row">
      <div class="preference-copy"><div><h3>渐进可视化生成</h3><span class="preference-state" :data-enabled="!!store.generationSettings?.progressive_visualization_enabled">{{ store.generationSettings?.progressive_visualization_enabled ? '已开启' : '已关闭' }}</span></div><p>生成过程中逐步呈现页面进度，便于及时查看任务状态。</p></div>
      <Switch
        :checked="!!store.generationSettings?.progressive_visualization_enabled"
        aria-label="渐进可视化生成"
        :disabled="store.isSavingPreference || !store.generationSettings?.provider"
        @update:checked="update"
      />
    </article>
    <p v-if="!store.generationSettings?.provider" class="preference-note" role="status">当前没有可用的默认生成配置，暂时无法保存此偏好。</p>
    <p v-else class="preference-note">修改后会立即保存，并保留当前默认服务商、模型与 Base URL。</p>
  </section>
</template>

<style scoped>
.preferences-panel { max-width: 780px; overflow: hidden; border: 1px solid var(--border-subtle); border-radius: var(--radius-panel); background: var(--surface-panel); box-shadow: var(--shadow-card); }
header { display: flex; align-items: center; gap: 12px; border-bottom: 1px solid var(--border-subtle); padding: 20px; }
.preference-mark { display: grid; width: 42px; height: 42px; place-items: center; border-radius: 12px; background: var(--surface-rail); color: var(--text-secondary); }
.section-kicker { margin: 0 0 4px; color: var(--text-muted); font-size: 9px; font-weight: var(--fw-semibold); letter-spacing: .08em; }
header h2 { margin: 0; font-size: 15px; font-weight: var(--fw-semibold); }
header p:last-child { margin: 5px 0 0; color: var(--text-muted); font-size: 11px; }
.preference-row { display: flex; align-items: center; justify-content: space-between; gap: 24px; padding: 22px 20px; }
.preference-copy > div { display: flex; align-items: center; gap: 9px; }
.preference-copy h3 { margin: 0; font-size: 13px; font-weight: var(--fw-medium); }
.preference-copy p { margin: 7px 0 0; color: var(--text-muted); font-size: 11px; line-height: 1.5; }
.preference-state { border-radius: 999px; padding: 3px 7px; background: var(--surface-rail); color: var(--text-muted); font-size: 9px; }
.preference-state[data-enabled="true"] { background: var(--state-success-soft); color: var(--state-success); }
.preference-note { margin: 0; border-top: 1px solid var(--border-subtle); padding: 13px 20px; color: var(--text-muted); font-size: 10px; }
@media (max-width: 540px) { .preference-row { align-items: flex-start; } }
</style>
