<script setup lang="ts">
import { onMounted, ref } from 'vue'
import ConnectionsPanel from '@/components/model-config/ConnectionsPanel.vue'
import GenerationPreferencesPanel from '@/components/model-config/GenerationPreferencesPanel.vue'
import RoleRoutingPanel from '@/components/model-config/RoleRoutingPanel.vue'
import { useModelConfigStore } from '@/stores/modelConfig'

const store = useModelConfigStore()
const tab = ref<'connections' | 'roles' | 'preferences'>('connections')
onMounted(() => { void store.load() })

const tabs = [
  { id: 'connections', label: 'API 连接', detail: '厂商、密钥与模型池' },
  { id: 'roles', label: '角色路由', detail: '模型按任务分工' },
  { id: 'preferences', label: '生成偏好', detail: '生成体验选项' },
] as const
</script>

<template>
  <section class="view-content model-config" aria-labelledby="model-config-title">
    <header class="page-header">
      <div>
        <h1 id="model-config-title">模型配置</h1>
        <p class="view-description">连接模型服务，为不同生成任务选择合适的模型。</p>
      </div>
      <div class="connection-count"><span class="status-dot" />{{ store.connections.filter((item) => item.enabled).length }} 个启用连接</div>
    </header>

    <div class="config-tabs" role="tablist" aria-label="模型配置分区">
      <button
        v-for="item in tabs"
        :key="item.id"
        type="button"
        role="tab"
        :id="`model-tab-${item.id}`"
        :aria-selected="tab === item.id"
        :aria-controls="`model-panel-${item.id}`"
        :tabindex="tab === item.id ? 0 : -1"
        @click="tab = item.id"
      >
        <span>{{ item.label }}</span><small>{{ item.detail }}</small>
      </button>
    </div>

    <div v-if="tab === 'connections'" id="model-panel-connections" role="tabpanel" aria-labelledby="model-tab-connections">
      <ConnectionsPanel />
    </div>
    <div v-else-if="tab === 'roles'" id="model-panel-roles" role="tabpanel" aria-labelledby="model-tab-roles">
      <RoleRoutingPanel />
    </div>
    <div v-else id="model-panel-preferences" role="tabpanel" aria-labelledby="model-tab-preferences">
      <GenerationPreferencesPanel />
    </div>
  </section>
</template>

<style scoped>
.model-config { max-width: 1280px; }
.page-header { display: flex; align-items: flex-end; justify-content: space-between; gap: 24px; margin-bottom: 28px; }
.connection-count { display: inline-flex; align-items: center; gap: 8px; padding: 8px 12px; border: 1px solid var(--border-subtle); border-radius: 999px; background: var(--surface-panel); color: var(--text-secondary); font-size: 12px; white-space: nowrap; }
.status-dot { width: 7px; height: 7px; border-radius: 999px; background: var(--state-success); }
.config-tabs { display: flex; gap: 4px; margin: 0 0 24px; border-bottom: 1px solid var(--border-default); }
.config-tabs button { position: relative; display: grid; gap: 4px; min-width: 148px; padding: 10px 14px 14px; border: 0; background: transparent; color: var(--text-secondary); text-align: left; }
.config-tabs button[aria-selected="true"] { color: var(--text-primary); }
.config-tabs button[aria-selected="true"]::after { position: absolute; right: 14px; bottom: -1px; left: 14px; height: 2px; background: var(--action-primary-bg); content: ''; }
.config-tabs button span { font-size: 13px; font-weight: var(--fw-semibold); }
.config-tabs small { color: var(--text-muted); font-size: 11px; }
@media (max-width: 700px) { .page-header { align-items: flex-start; flex-direction: column; } .config-tabs button { min-width: 0; flex: 1; padding-inline: 8px; } .config-tabs small { display: none; } }
</style>
