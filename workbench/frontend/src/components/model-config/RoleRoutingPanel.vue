<script setup lang="ts">
import { computed, onMounted } from 'vue'
import { ArrowDownRight, Check, CircleAlert, Route } from 'lucide-vue-next'
import type { GenerationRole } from '@/api/models'
import { useToastStore } from '@/stores/toast'
import { useModelConfigStore } from '@/stores/modelConfig'
import { ModelCombobox } from '@/components/ui/combobox'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'

const store = useModelConfigStore()
const toast = useToastStore()
const roleItems: { id: GenerationRole; title: string; description: string }[] = [
  { id: 'content_planning', title: '内容规划', description: '生成页面结构与内容大纲' },
  { id: 'svg_generation', title: 'SVG 页面生成', description: '将页面方案绘制为 SVG' },
  { id: 'page_regeneration', title: '页面重新生成', description: '基于反馈局部重绘页面' },
]
const enabledConnections = computed(() => store.connections.filter((connection) => connection.enabled))

function modelsFor(role: GenerationRole) {
  const id = store.roleDraft[role].connection_id
  if (!id) return []
  const connection = enabledConnections.value.find((item) => item.id === id)
  return [...new Set([...(connection?.models ?? []), ...(store.modelCatalogs[id]?.models ?? [])])]
}
function modelOptions(role: GenerationRole) {
  return modelsFor(role).map((model) => ({ value: model, label: model }))
}
function effectiveState(role: GenerationRole) {
  const state = store.effectiveRoles[role]
  if (state.error) return { tone: 'error', text: state.error }
  if (state.api_key_configured === false) return { tone: 'warning', text: '实际生效连接尚未配置可用密钥。' }
  if (!state.model) return { tone: 'warning', text: '暂未解析到实际模型，请检查连接与模型选择。' }
  return { tone: 'success', text: `实际生效：${state.provider ?? '默认服务商'} · ${state.model}` }
}
async function changeConnection(role: GenerationRole, id: string) {
  store.changeRoleConnection(role, id)
  if (!id) return
  try { await store.loadModelsForConnection(id) }
  catch (error) { toast.show(error instanceof Error ? error.message : '读取模型列表失败。', 'error') }
}
function changeModel(role: GenerationRole, model: string) { store.changeRoleModel(role, model) }
function save() { void store.saveRoles().catch(() => undefined) }

onMounted(() => {
  for (const role of roleItems) {
    const id = store.roleDraft[role.id].connection_id
    if (id && enabledConnections.value.some((connection) => connection.id === id)) {
      void store.loadModelsForConnection(id).catch((error: unknown) => toast.show(error instanceof Error ? error.message : '读取模型列表失败。', 'error'))
    }
  }
})
</script>

<template>
  <section class="roles-panel" aria-label="角色路由设置">
    <header class="panel-heading">
      <div><div class="heading-icon"><Route class="size-4" aria-hidden="true" /></div><div><p class="section-kicker">MODEL ROUTING</p><h2>按生成角色分配模型</h2><p>留空连接使用默认配置；模型留空时使用连接模型池中的首个模型。</p></div></div>
      <Badge variant="outline" class="available-badge">{{ enabledConnections.length }} 个可用连接</Badge>
    </header>

    <div v-if="!enabledConnections.length" class="no-connections" role="status"><CircleAlert class="size-4" aria-hidden="true" />尚无启用连接。角色会继续使用旧的默认生成配置。</div>

    <div class="role-grid">
      <article v-for="role in roleItems" :key="role.id" class="role-card">
        <header class="role-header"><div><span class="role-index">0{{ roleItems.indexOf(role) + 1 }}</span><h3>{{ role.title }}</h3></div><span class="role-desc">{{ role.description }}</span></header>
        <div class="effective-state" :data-tone="effectiveState(role.id).tone">
          <Check v-if="effectiveState(role.id).tone === 'success'" class="size-3.5" aria-hidden="true" />
          <CircleAlert v-else class="size-3.5" aria-hidden="true" />
          <span>{{ effectiveState(role.id).text }}</span>
        </div>
        <div class="route-steps">
          <label class="field"><span><b>01</b>连接</span>
            <select :aria-label="`角色连接-${role.id}`" :value="store.roleDraft[role.id].connection_id" @change="changeConnection(role.id, ($event.target as HTMLSelectElement).value)">
              <option value="">{{ role.id === 'page_regeneration' ? '继承 SVG 页面生成' : '使用默认连接' }}</option>
              <option v-if="store.roleDraft[role.id].connection_id && !enabledConnections.some((item) => item.id === store.roleDraft[role.id].connection_id)" :value="store.roleDraft[role.id].connection_id" disabled>当前连接不可用</option>
              <option v-for="connection in enabledConnections" :key="connection.id" :value="connection.id">{{ connection.name }}</option>
            </select>
          </label>
          <ArrowDownRight class="step-arrow size-4" aria-hidden="true" />
          <label class="field"><span><b>02</b>模型 ID</span>
            <ModelCombobox
              :model-value="store.roleDraft[role.id].model_id"
              :options="modelOptions(role.id)"
              :placeholder="role.id === 'page_regeneration' && !store.roleDraft[role.id].connection_id ? '继承 SVG 页面生成' : '连接默认首个模型'"
              :disabled="!store.roleDraft[role.id].connection_id"
              :aria-label="`角色模型-${role.id}`"
              @update:model-value="changeModel(role.id, $event)"
            />
            <small v-if="!store.roleDraft[role.id].connection_id">{{ role.id === 'page_regeneration' ? '连接和模型均继承 SVG 页面生成。' : '使用默认生成配置。' }}</small>
            <small v-else>可从连接模型池选择，也可输入自定义模型 ID。</small>
          </label>
        </div>
      </article>
    </div>

    <footer class="roles-footer"><p>变更会影响后续新任务，不会重写已创建的任务。</p><Button :disabled="store.isSavingRoles" @click="save">{{ store.isSavingRoles ? '保存中…' : '保存角色路由' }}</Button></footer>
  </section>
</template>

<style scoped>
.roles-panel { display: grid; gap: 18px; }
.panel-heading { display: flex; align-items: center; justify-content: space-between; gap: 16px; border: 1px solid var(--border-subtle); border-radius: var(--radius-panel); padding: 18px 20px; background: var(--surface-panel); }
.panel-heading > div { display: flex; align-items: center; gap: 12px; }
:deep(.available-badge) { border-color: var(--border-subtle); background: var(--surface-rail); color: var(--text-secondary); font-size: 9px; }
.heading-icon { display: grid; width: 38px; height: 38px; place-items: center; border-radius: 10px; background: var(--surface-rail); color: var(--text-secondary); }
.section-kicker { margin: 0 0 4px; color: var(--text-muted); font-size: 9px; font-weight: var(--fw-semibold); letter-spacing: .08em; }
.panel-heading h2 { margin: 0; font-size: 14px; font-weight: var(--fw-semibold); }
.panel-heading p:last-child { margin: 5px 0 0; color: var(--text-muted); font-size: 10px; }
.no-connections { display: flex; align-items: center; gap: 8px; border: 1px solid var(--state-warning-border); border-radius: 8px; padding: 10px 12px; background: var(--state-warning-soft); color: var(--state-warning); font-size: 11px; }
.role-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; }
.role-card { display: grid; align-content: start; gap: 15px; min-width: 0; border: 1px solid var(--border-subtle); border-radius: var(--radius-panel); padding: 16px; background: var(--surface-panel); box-shadow: var(--shadow-card); }
.role-header { display: grid; gap: 6px; }
.role-header > div { display: flex; align-items: center; gap: 8px; }
.role-index { color: var(--text-muted); font-size: 10px; font-variant-numeric: tabular-nums; }
.role-header h3 { margin: 0; font-size: 13px; font-weight: var(--fw-semibold); }
.role-desc { padding-left: 28px; color: var(--text-muted); font-size: 10px; }
.effective-state { display: flex; align-items: flex-start; gap: 6px; min-height: 37px; border-radius: 7px; padding: 8px; background: var(--state-success-soft); color: var(--state-success); font-size: 10px; line-height: 1.45; }
.effective-state[data-tone="warning"] { background: var(--state-warning-soft); color: var(--state-warning); }
.effective-state[data-tone="error"] { background: var(--state-danger-soft); color: var(--state-danger); }
.effective-state svg { flex: 0 0 auto; margin-top: 1px; }
.route-steps { display: grid; gap: 8px; }
.field { display: grid; gap: 6px; color: var(--text-secondary); font-size: 10px; font-weight: var(--fw-medium); }
.field > span { display: flex; align-items: center; gap: 6px; }
.field b { color: var(--text-muted); font-size: 9px; }
.field select { width: 100%; height: 37px; border: 1px solid var(--border-default); border-radius: 7px; padding: 0 9px; background: var(--surface-panel); color: var(--text-primary); font-size: 11px; }
.field small { color: var(--text-muted); font-size: 9px; line-height: 1.4; }
.step-arrow { justify-self: center; color: var(--text-muted); }
.roles-footer { display: flex; align-items: center; justify-content: space-between; gap: 14px; border-top: 1px solid var(--border-subtle); padding-top: 14px; }
.roles-footer p { margin: 0; color: var(--text-muted); font-size: 10px; }
@media (max-width: 1000px) { .role-grid { grid-template-columns: 1fr; } .role-card { grid-template-columns: 1fr 1fr; } .role-header { grid-column: 1 / -1; } .effective-state { align-self: start; } }
@media (max-width: 620px) { .panel-heading { align-items: flex-start; flex-direction: column; } .role-card { grid-template-columns: 1fr; } .roles-footer { align-items: flex-start; flex-direction: column; } }
</style>
