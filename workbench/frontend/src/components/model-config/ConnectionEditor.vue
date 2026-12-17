<script setup lang="ts">
import { computed, ref } from 'vue'
import { Activity, Copy, Eye, EyeOff, Plus, RefreshCw, Save, Trash2 } from 'lucide-vue-next'
import type { ConnectionProvider } from '@/api/models'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Switch } from '@/components/ui/switch'
import { useModelConfigStore } from '@/stores/modelConfig'

const store = useModelConfigStore()
const search = ref('')
const customModel = ref('')
const replaceKey = ref(false)
const showKey = ref(false)
const deleteError = ref('')
const draft = computed(() => store.draft!)
const catalog = computed(() => draft.value.id ? store.modelCatalogs[draft.value.id] : store.modelCatalogs.new)
const isLoadingModels = computed(() => store.isLoadingModels)
const isTesting = computed(() => store.isTesting)
const isSaving = computed(() => store.isSaving)
const probeResult = computed(() => store.probeResult)
const baseUrlKeyWarning = computed(() => {
  const saved = store.connections.find((item) => item.id === draft.value.id)
  return Boolean(saved?.api_key_configured && saved.base_url !== draft.value.base_url && !draft.value.api_key.trim())
})
const listedModels = computed(() => [...new Set([...(catalog.value?.models ?? []), ...draft.value.models])])
const filteredModels = computed(() => {
  const term = search.value.trim().toLocaleLowerCase()
  return listedModels.value.filter((model) => !term || model.toLocaleLowerCase().includes(term))
})
const isGoogle = computed(() => draft.value.provider === 'google')

function providerChanged(event: Event) {
  store.changeDraftProvider((event.target as HTMLSelectElement).value as ConnectionProvider)
  search.value = ''
}
function addModel() {
  if (store.addDraftModel(customModel.value)) customModel.value = ''
}
function toggleModel(model: string) { store.toggleDraftModel(model) }
function loadModels() { return store.loadModels() }
async function save() {
  deleteError.value = ''
  try { await store.saveDraft() } catch { /* Store already reports the sanitized API error. */ }
}
async function test() {
  try { await store.testDraft() } catch { /* Store already reports the sanitized API error. */ }
}
async function remove() {
  if (!draft.value.id) return
  deleteError.value = ''
  try { await store.removeConnection(draft.value.id) }
  catch (error) { deleteError.value = error instanceof Error ? error.message : '删除失败，请稍后重试。' }
}
function copy() {
  const connection = store.activeConnection
  if (connection) store.copyConnection(connection)
}
</script>

<template>
  <section class="connection-editor" aria-label="连接配置详情">
    <div v-if="deleteError" class="conflict-banner" role="alert"><strong>无法删除该连接</strong><span>{{ deleteError }}</span></div>
    <header class="editor-header">
      <div class="editor-title">
        <div class="title-mark"><Activity class="size-4" aria-hidden="true" /></div>
        <div><h2>{{ draft.id ? draft.name : '新增模型连接' }}</h2></div>
      </div>
      <div class="editor-actions">
        <Button v-if="draft.id" variant="ghost" size="sm" aria-label="复制连接" @click="copy"><Copy class="size-3.5" aria-hidden="true" />复制</Button>
        <Button v-if="draft.id" variant="ghost" size="sm" aria-label="删除连接" class="delete-button" @click="remove"><Trash2 class="size-3.5" aria-hidden="true" />删除</Button>
      </div>
    </header>

    <div class="editor-content">
      <div class="field-grid">
        <label class="field"><span>连接名称</span><Input v-model="draft.name" aria-label="连接名称" placeholder="例如：团队 DeepSeek" /></label>
        <label class="field"><span>服务商</span>
          <select aria-label="厂商" :value="draft.provider" :disabled="!!draft.id" @change="providerChanged">
            <option v-for="preset in store.providerPresets" :key="preset.provider" :value="preset.provider">{{ preset.display_name }}</option>
          </select>
          <small v-if="draft.id" class="field-hint">已保存连接的服务商不可更改。</small>
        </label>
      </div>

      <label class="field"><span>Base URL</span><Input v-model="draft.base_url" aria-label="Base URL" :placeholder="isGoogle ? '使用 Google Gemini 官方协议' : 'https://api.example.com/v1'" />
        <small v-if="isGoogle" class="field-hint">Google Gemini 使用官方 API 协议，无需填写 OpenAI 兼容 Base URL。</small>
      </label>

      <div class="key-section">
        <div class="key-heading"><label for="model-api-key">API Key</label><Badge variant="outline" :class="`state-badge ${draft.api_key_configured && !replaceKey ? 'badge-success' : 'badge-muted'}`">{{ draft.api_key_configured && !replaceKey ? '已配置' : '未配置' }}</Badge></div>
        <div v-if="draft.id && draft.api_key_configured && !replaceKey" class="key-hint" aria-label="脱敏密钥提示">
          <span class="key-lock" aria-hidden="true">●</span><code>{{ draft.api_key_hint || '••••••••••••' }}</code>
          <Button variant="outline" size="sm" @click="replaceKey = true">更换密钥</Button>
        </div>
        <div v-else class="key-entry">
          <Input id="model-api-key" v-model="draft.api_key" :type="showKey ? 'text' : 'password'" aria-label="API Key" autocomplete="new-password" placeholder="粘贴 API Key" />
          <button type="button" class="eye-button" :aria-label="showKey ? '隐藏密钥' : '显示密钥'" @click="showKey = !showKey"><EyeOff v-if="showKey" class="size-4" aria-hidden="true" /><Eye v-else class="size-4" aria-hidden="true" /></button>
          <Button v-if="draft.id && draft.api_key_configured" size="sm" variant="ghost" @click="replaceKey = false; draft.api_key = ''">取消</Button>
        </div>
        <label class="field env-field"><span>环境变量名 <small>可选</small></span><Input v-model="draft.api_key_env" aria-label="环境变量名" placeholder="DEEPSEEK_API_KEY" /></label>
        <p class="security-note">密钥保存在本机 Windows 凭据管理器（重启不丢失）或由环境变量提供。编辑连接时不会回显已保存密钥。</p>
      </div>

      <section class="models-section" aria-labelledby="model-pool-title">
        <div class="models-heading">
          <div><div class="model-title-line"><h3 id="model-pool-title">可用模型</h3><Badge variant="outline" class="state-badge badge-muted">{{ draft.models.length }} 已选</Badge></div><p>勾选模型作为连接模型池，角色路由可直接使用。</p></div>
          <Button variant="outline" size="sm" :disabled="isLoadingModels" @click="loadModels"><RefreshCw class="size-3.5" :class="{ spinning: isLoadingModels }" aria-hidden="true" />{{ isLoadingModels ? '拉取中' : '拉取模型' }}</Button>
        </div>
        <div class="model-tools"><Input v-model="search" aria-label="搜索模型" placeholder="搜索模型 ID" /><Badge variant="outline" :class="`state-badge whitespace-nowrap shrink-0 ${catalog?.source === 'remote' ? 'badge-success' : 'badge-muted'}`">{{ catalog?.source === 'remote' ? '远端列表' : '推荐列表' }}</Badge></div>
        <div v-if="filteredModels.length" class="model-chips" aria-label="模型池">
          <button v-for="model in filteredModels" :key="model" type="button" class="model-chip" role="checkbox" :aria-checked="draft.models.includes(model)" @click="toggleModel(model)"><span class="check-mark">{{ draft.models.includes(model) ? '✓' : '+' }}</span><code>{{ model }}</code></button>
        </div>
        <p v-else class="no-models">{{ search ? '没有匹配的模型。' : '暂无模型，请先拉取或手动添加。' }}</p>
        <form class="custom-model-form" @submit.prevent="addModel">
          <Input v-model="customModel" aria-label="添加自定义模型 ID" placeholder="输入自定义 Model ID" />
          <Button type="button" variant="secondary" size="sm" :disabled="!customModel.trim()" @click="addModel"><Plus class="size-3.5" aria-hidden="true" />添加</Button>
        </form>
      </section>

      <div class="advanced-row">
        <div><strong>连接状态</strong><small>{{ draft.enabled ? '连接可参与角色路由' : '停用后不会参与路由选择' }}</small></div>
        <Switch :checked="draft.enabled" aria-label="启用连接" @update:checked="draft.enabled = $event" />
      </div>

      <div v-if="probeResult" class="probe-result" :data-ok="probeResult.ok" role="status">
        <span class="result-icon">{{ probeResult.ok ? '✓' : '!' }}</span><div><strong>{{ probeResult.ok ? '连接测试通过' : '连接测试未通过' }}</strong><p>{{ probeResult.message }}</p></div>
      </div>

      <footer class="save-footer">
        <p>{{ draft.id ? '保存后将更新此连接配置。' : '保存后可在角色路由中选择此连接。' }}</p>
        <div><small v-if="baseUrlKeyWarning" class="base-url-key-warning">修改 Base URL 需重新输入 API Key</small><Button variant="outline" :disabled="isTesting" @click="test"><Activity class="size-4" aria-hidden="true" />{{ isTesting ? '测试中…' : '测试连接' }}</Button><Button :disabled="isSaving || !draft.name.trim()" @click="save"><Save class="size-4" aria-hidden="true" />{{ isSaving ? '保存中…' : '保存连接' }}</Button></div>
      </footer>
    </div>
  </section>
</template>

<style scoped>
.connection-editor { min-width: 0; background: var(--surface-panel); }
.editor-header { display: flex; align-items: center; justify-content: space-between; gap: 16px; border-bottom: 1px solid var(--border-subtle); padding: 18px 24px; }
.editor-title { display: flex; align-items: center; gap: 11px; min-width: 0; }
.title-mark { display: grid; width: 36px; height: 36px; flex: 0 0 auto; place-items: center; border-radius: 10px; background: var(--surface-rail); color: var(--text-secondary); }
.editor-title h2 { overflow: hidden; max-width: 480px; margin: 0; font-size: 15px; font-weight: var(--fw-semibold); text-overflow: ellipsis; white-space: nowrap; }
.section-kicker { margin: 0 0 4px; color: var(--text-muted); font-size: 9px; font-weight: var(--fw-semibold); letter-spacing: .08em; }
.editor-actions { display: flex; gap: 2px; }
.delete-button { color: var(--state-danger); }
.editor-content { display: grid; gap: 19px; max-width: 850px; margin: 0 auto; padding: 23px 28px 25px; }
.field-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
.field { display: grid; gap: 7px; min-width: 0; color: var(--text-primary); font-size: 12px; font-weight: var(--fw-medium); }
.field :deep(input), .field select { width: 100%; box-sizing: border-box; }
.field select { height: 40px; border: 1px solid var(--border-default); border-radius: var(--radius-control); padding: 0 11px; background: var(--surface-panel); color: var(--text-primary); font-size: 13px; }
.field select:disabled { color: var(--text-secondary); background: var(--surface-subtle); opacity: 1; }
.field-hint, .field span small { color: var(--text-muted); font-size: 10px; font-weight: var(--fw-regular); }
.key-section { display: grid; gap: 9px; border: 1px solid var(--border-subtle); border-radius: var(--radius-control); padding: 13px; background: var(--surface-subtle); }
.key-heading { display: flex; align-items: center; gap: 8px; font-size: 12px; font-weight: var(--fw-medium); }
.state-badge { padding: 3px 7px; font-size: 9px; }
:deep(.state-badge.badge-success) { border-color: var(--state-success-border); background: var(--state-success-soft); color: var(--state-success); }
:deep(.state-badge.badge-muted) { border-color: var(--border-subtle); background: var(--surface-rail); color: var(--text-muted); }
.key-hint { display: flex; align-items: center; gap: 9px; min-height: 40px; border: 1px solid var(--border-subtle); border-radius: 7px; padding: 0 9px; background: var(--surface-panel); }
.key-hint code { flex: 1; color: var(--text-secondary); font-size: 12px; letter-spacing: .04em; }
.key-lock { color: var(--state-success); font-size: 9px; }
.key-entry { position: relative; display: flex; align-items: center; gap: 6px; }
.key-entry :deep(input) { padding-right: 40px; }
.eye-button { position: absolute; right: 88px; display: grid; width: 32px; height: 32px; place-items: center; border: 0; background: transparent; color: var(--text-muted); }
.security-note { margin: 0; color: var(--text-muted); font-size: 10px; line-height: 1.5; }
.env-field { padding-top: 2px; }
.models-section { display: grid; gap: 11px; }
.models-heading { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.model-title-line { display: flex; align-items: center; gap: 8px; }
.model-title-line h3 { margin: 0; font-size: 13px; font-weight: var(--fw-semibold); }
.models-heading p { margin: 5px 0 0; color: var(--text-muted); font-size: 10px; }
.model-tools { display: flex; align-items: center; gap: 8px; }
.model-tools :deep(input) { height: 35px; }
.model-chips { display: flex; flex-wrap: wrap; gap: 7px; max-height: 160px; overflow: auto; padding: 1px; }
.model-chip { display: inline-flex; align-items: center; gap: 7px; max-width: 100%; border: 1px solid var(--border-default); border-radius: 7px; padding: 6px 9px; background: var(--surface-panel); color: var(--text-secondary); }
.model-chip[aria-checked="true"] { border-color: var(--border-strong); background: var(--surface-active); color: var(--text-primary); }
.model-chip code { overflow: hidden; font-size: 10px; text-overflow: ellipsis; white-space: nowrap; }
.check-mark { color: var(--text-muted); font-size: 11px; }
.model-chip[aria-checked="true"] .check-mark { color: var(--text-primary); }
.no-models { margin: 0; border: 1px dashed var(--border-default); border-radius: 8px; padding: 15px; color: var(--text-muted); font-size: 11px; text-align: center; }
.custom-model-form { display: flex; gap: 8px; }
.custom-model-form :deep(input) { height: 36px; }
.advanced-row { display: flex; align-items: center; justify-content: space-between; border-top: 1px solid var(--border-subtle); border-bottom: 1px solid var(--border-subtle); padding: 13px 0; }
.advanced-row div { display: grid; gap: 4px; }
.advanced-row strong { font-size: 12px; font-weight: var(--fw-medium); }
.advanced-row small { color: var(--text-muted); font-size: 10px; }
.probe-result { display: flex; align-items: flex-start; gap: 10px; border: 1px solid var(--state-success-border); border-radius: 8px; padding: 11px 12px; background: var(--state-success-soft); color: var(--state-success); }
.probe-result[data-ok="false"] { border-color: var(--state-danger-border); background: var(--state-danger-soft); color: var(--state-danger); }
.result-icon { display: grid; width: 20px; height: 20px; flex: 0 0 auto; place-items: center; border: 1px solid currentColor; border-radius: 50%; font-size: 11px; }
.probe-result strong { font-size: 11px; }
.probe-result p { margin: 3px 0 0; font-size: 10px; line-height: 1.5; }
.conflict-banner { display: grid; gap: 4px; border-bottom: 1px solid var(--state-danger-border); padding: 12px 24px; background: var(--state-danger-soft); color: var(--state-danger); font-size: 12px; }
.conflict-banner span { line-height: 1.5; }
.save-footer { display: flex; align-items: center; justify-content: space-between; gap: 12px; border-top: 1px solid var(--border-subtle); padding-top: 15px; }
.save-footer p { margin: 0; color: var(--text-muted); font-size: 10px; }
.save-footer > div { display: flex; gap: 8px; }
.base-url-key-warning { align-self: center; color: var(--state-warning); font-size: 9px; }
.spinning { animation: model-config-spin .9s linear infinite; }
@keyframes model-config-spin { to { transform: rotate(360deg); } }
@media (max-width: 760px) { .editor-content { padding: 18px; } .field-grid { grid-template-columns: 1fr; } .save-footer { align-items: flex-start; flex-direction: column; } .save-footer > div { width: 100%; justify-content: flex-end; flex-wrap: wrap; } }
</style>
