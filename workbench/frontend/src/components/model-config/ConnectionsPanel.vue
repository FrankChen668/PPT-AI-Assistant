<script setup lang="ts">
import { computed, ref } from 'vue'
import { Plus, Server } from 'lucide-vue-next'
import type { ConnectionProvider } from '@/api/models'
import ConnectionEditor from '@/components/model-config/ConnectionEditor.vue'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { useModelConfigStore } from '@/stores/modelConfig'

const store = useModelConfigStore()
const showPresets = ref(false)
const search = ref('')
const providers: { id: ConnectionProvider; label: string; short: string }[] = [
  { id: 'deepseek', label: 'DeepSeek', short: 'DS' },
  { id: 'google', label: 'Gemini', short: 'G' },
  { id: 'siliconflow', label: 'SiliconFlow', short: 'SF' },
  { id: 'xiaomi', label: '小米 MiMo', short: 'Mi' },
  { id: 'openai_compatible', label: '自定义兼容', short: 'API' },
]
const filteredConnections = computed(() => {
  const term = search.value.trim().toLocaleLowerCase()
  return store.connections.filter((item) => !term || `${item.name} ${item.provider}`.toLocaleLowerCase().includes(term))
})
function begin(provider: ConnectionProvider) {
  store.beginNewConnection(provider)
  showPresets.value = false
}
</script>

<template>
  <div class="connection-workspace">
    <aside class="connection-rail" aria-label="API 连接列表">
      <div class="rail-heading">
        <div><h2>服务连接</h2></div>
        <Button size="sm" aria-label="新增连接" @click="showPresets = !showPresets"><Plus class="size-4" aria-hidden="true" />新增</Button>
      </div>

      <div v-if="showPresets" class="preset-picker" aria-label="选择连接厂商">
        <button v-for="provider in providers" :key="provider.id" type="button" @click="begin(provider.id)">
          <span class="provider-mark">{{ provider.short }}</span><span>{{ provider.label }}</span><Plus class="size-3" aria-hidden="true" />
        </button>
      </div>

      <label class="search-field"><span class="sr-only">搜索连接</span><input v-model="search" placeholder="搜索连接" /></label>

      <div v-if="store.isLoading" class="empty-rail">正在读取连接…</div>
      <div v-else-if="!filteredConnections.length" class="empty-rail">
        <Server class="size-5" aria-hidden="true" />
        <span>{{ search ? '没有匹配的连接' : '还没有 API 连接' }}</span>
        <small>从上方选择厂商开始配置</small>
      </div>
      <div v-else class="connection-list">
        <button
          v-for="connection in filteredConnections"
          :key="connection.id"
          type="button"
          class="connection-row"
          :class="{ selected: store.activeConnectionId === connection.id && store.draft?.id === connection.id }"
          :aria-current="store.activeConnectionId === connection.id && store.draft?.id === connection.id ? 'true' : undefined"
          @click="store.selectConnection(connection.id)"
        >
          <span class="provider-mark" :data-provider="connection.provider">{{ providers.find((item) => item.id === connection.provider)?.short }}</span>
          <span class="connection-copy">
            <span class="connection-name">{{ connection.name }}</span>
            <span class="connection-meta"><i :class="['key-dot', { configured: connection.api_key_configured } ]" :title="connection.api_key_configured ? '密钥已配置' : '缺少密钥'" :aria-label="connection.api_key_configured ? '密钥已配置' : '缺少密钥'" />{{ connection.models.length }} 个模型</span>
          </span>
          <Badge variant="outline" :class="`connection-state ${connection.enabled ? 'badge-success' : 'badge-muted'}`">{{ connection.enabled ? '启用' : '停用' }}</Badge>
          <Badge v-if="!connection.models.length" variant="outline" class="connection-state badge-warning">待选模型</Badge>
        </button>
      </div>

      <div v-if="store.loadError" class="rail-error" role="alert">{{ store.loadError }}</div>
    </aside>

    <ConnectionEditor v-if="store.draft" />
    <section v-else class="editor-empty" aria-label="连接配置详情">
      <div class="empty-mark"><Server class="size-6" aria-hidden="true" /></div>
      <h2>配置一个模型连接</h2>
      <p>选择服务商后添加密钥，并从模型池中勾选可用于生成的模型。</p>
      <Button variant="secondary" @click="showPresets = true"><Plus class="size-4" aria-hidden="true" />选择服务商</Button>
    </section>
  </div>
</template>

<style scoped>
.connection-workspace { display: grid; grid-template-columns: minmax(250px, 320px) minmax(0, 1fr); min-height: 590px; overflow: hidden; border: 1px solid var(--border-subtle); border-radius: var(--radius-panel); background: var(--surface-panel); box-shadow: var(--shadow-card); }
.connection-rail { display: flex; min-width: 0; flex-direction: column; border-right: 1px solid var(--border-subtle); background: var(--surface-subtle); }
.rail-heading { display: flex; align-items: center; justify-content: space-between; padding: 20px 16px 14px; }
.section-kicker { margin: 0 0 5px; color: var(--text-muted); font-size: 10px; font-weight: var(--fw-semibold); letter-spacing: .08em; }
.rail-heading h2 { margin: 0; font-size: 16px; font-weight: var(--fw-semibold); }
.preset-picker { display: grid; gap: 3px; margin: 0 12px 12px; padding: 6px; border: 1px solid var(--border-subtle); border-radius: var(--radius-control); background: var(--surface-panel); box-shadow: var(--shadow-card); }
.preset-picker button { display: flex; align-items: center; gap: 9px; border: 0; border-radius: 6px; padding: 7px 8px; background: transparent; color: var(--text-primary); font-size: 12px; text-align: left; }
.preset-picker button:hover { background: var(--surface-hover); }
.preset-picker button > svg { margin-left: auto; color: var(--text-muted); }
.provider-mark { display: grid; width: 31px; height: 31px; flex: 0 0 auto; place-items: center; border: 1px solid var(--border-subtle); border-radius: 9px; background: var(--surface-panel); color: var(--text-secondary); font-size: 10px; font-weight: var(--fw-semibold); }
.search-field { margin: 0 12px 10px; }
.search-field input { width: 100%; height: 34px; box-sizing: border-box; border: 1px solid var(--border-subtle); border-radius: 7px; padding: 0 10px; background: var(--surface-panel); color: var(--text-primary); font-size: 12px; }
.connection-list { display: grid; align-content: start; gap: 4px; padding: 0 8px 12px; }
.connection-row { display: flex; min-width: 0; align-items: center; gap: 9px; border: 1px solid transparent; border-radius: 9px; padding: 9px 8px; background: transparent; color: var(--text-primary); text-align: left; }
.connection-row:hover { background: var(--surface-hover); }
.connection-row.selected { border-color: var(--border-default); background: var(--surface-panel); box-shadow: var(--shadow-card); }
.connection-copy { display: grid; min-width: 0; flex: 1; gap: 5px; }
.connection-name { overflow: hidden; font-size: 12px; font-weight: var(--fw-medium); text-overflow: ellipsis; white-space: nowrap; }
.connection-meta { display: flex; align-items: center; gap: 5px; color: var(--text-muted); font-size: 10px; white-space: nowrap; }
.connection-state { padding: 3px 7px; font-size: 9px; }
:deep(.connection-state.badge-warning) { border-color: var(--state-warning-border); background: var(--state-warning-soft); color: var(--state-warning); }
:deep(.connection-state.badge-success) { border-color: var(--state-success-border); background: var(--state-success-soft); color: var(--state-success); }
:deep(.connection-state.badge-muted) { border-color: var(--border-subtle); background: var(--surface-rail); color: var(--text-muted); }
.key-dot { width: 6px; height: 6px; border-radius: 50%; background: var(--state-warning); }
.key-dot.configured { background: var(--state-success); }
.empty-rail { display: grid; justify-items: center; gap: 8px; padding: 46px 20px; color: var(--text-muted); font-size: 12px; text-align: center; }
.empty-rail small { color: var(--text-muted); font-size: 11px; }
.rail-error { margin: 0 12px 12px; border-radius: 7px; padding: 9px; background: var(--state-danger-soft); color: var(--state-danger); font-size: 11px; }
.rail-footer { display: flex; align-items: center; gap: 6px; margin-top: auto; border-top: 1px solid var(--border-subtle); padding: 12px 15px; color: var(--text-muted); font-size: 10px; }
.editor-empty { display: flex; align-items: center; justify-content: center; flex-direction: column; padding: 40px; text-align: center; }
.empty-mark { display: grid; width: 52px; height: 52px; place-items: center; border: 1px solid var(--border-subtle); border-radius: 16px; background: var(--surface-subtle); color: var(--text-secondary); }
.editor-empty h2 { margin: 18px 0 0; font-size: 16px; }
.editor-empty p { max-width: 330px; margin: 8px 0 18px; color: var(--text-muted); font-size: 12px; line-height: 1.6; }
@media (max-width: 860px) { .connection-workspace { grid-template-columns: 1fr; } .connection-rail { border-right: 0; border-bottom: 1px solid var(--border-subtle); } .connection-list { grid-template-columns: repeat(auto-fill, minmax(210px, 1fr)); } .rail-footer { display: none; } }
</style>
