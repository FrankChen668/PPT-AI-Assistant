import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { ApiError } from '@/api/client'
import {
  FALLBACK_PROVIDER_PRESETS,
  createConnection,
  deleteConnection,
  getGenerationSettings,
  getRoleRouting,
  listConnectionModels,
  listConnections,
  listProviderPresets,
  probeConnection,
  saveGenerationSettings,
  saveRoleRouting,
  testSavedConnection,
  updateConnection,
} from '@/api/models'
import type {
  Connection,
  ConnectionDraft,
  ConnectionModelList,
  ConnectionPayload,
  EffectiveRoles,
  GenerationRole,
  GenerationSettings,
  ProbeResult,
  ProviderPreset,
  RoleRouting,
} from '@/api/models'
import { useToastStore } from '@/stores/toast'

const emptyRoles = (): RoleRouting => ({
  content_planning: { connection_id: '', model_id: '' },
  svg_generation: { connection_id: '', model_id: '' },
  page_regeneration: { connection_id: '', model_id: '' },
})

function cloneRoles(roles: RoleRouting): RoleRouting {
  return {
    content_planning: { ...roles.content_planning },
    svg_generation: { ...roles.svg_generation },
    page_regeneration: { ...roles.page_regeneration },
  }
}

function errorMessage(error: unknown, secret = '') {
  const message = error instanceof Error ? error.message : '操作失败，请稍后重试。'
  return secret ? message.split(secret).join('••••••') : message
}

function draftFromConnection(connection: Connection): ConnectionDraft {
  return {
    id: connection.id,
    name: connection.name,
    provider: connection.provider,
    base_url: connection.base_url,
    models: [...connection.models],
    api_key_env: connection.api_key_env,
    api_key: '',
    api_key_hint: connection.api_key_hint,
    api_key_configured: connection.api_key_configured,
    enabled: connection.enabled,
  }
}

export const useModelConfigStore = defineStore('modelConfig', () => {
  const toast = useToastStore()
  const connections = ref<Connection[]>([])
  const providerPresets = ref<ProviderPreset[]>(FALLBACK_PROVIDER_PRESETS)
  const activeConnectionId = ref<string | null>(null)
  const draft = ref<ConnectionDraft | null>(null)
  const modelCatalogs = ref<Record<string, ConnectionModelList>>({})
  const roles = ref<RoleRouting>(emptyRoles())
  const roleDraft = ref<RoleRouting>(emptyRoles())
  const effectiveRoles = ref<EffectiveRoles>({
    content_planning: {}, svg_generation: {}, page_regeneration: {},
  })
  const generationSettings = ref<GenerationSettings | null>(null)
  const isLoading = ref(false)
  const isSaving = ref(false)
  const isTesting = ref(false)
  const isLoadingModels = ref(false)
  const isSavingRoles = ref(false)
  const isSavingPreference = ref(false)
  const probeResult = ref<ProbeResult | null>(null)
  const loadError = ref('')

  const activeConnection = computed(() => connections.value.find((item) => item.id === activeConnectionId.value) ?? null)
  const activePreset = computed(() => providerPresets.value.find((item) => item.provider === draft.value?.provider) ?? null)

  async function load() {
    isLoading.value = true
    loadError.value = ''
    const [connectionResult, presetsResult, routingResult, settingsResult] = await Promise.allSettled([
      listConnections(), listProviderPresets(), getRoleRouting(), getGenerationSettings(),
    ])
    if (connectionResult.status === 'fulfilled') {
      connections.value = connectionResult.value
      if (!connections.value.some((item) => item.id === activeConnectionId.value)) activeConnectionId.value = connections.value[0]?.id ?? null
      if (activeConnectionId.value) selectConnection(activeConnectionId.value)
    } else {
      loadError.value = errorMessage(connectionResult.reason)
    }
    if (presetsResult.status === 'fulfilled') providerPresets.value = presetsResult.value
    if (routingResult.status === 'fulfilled') {
      roles.value = routingResult.value.roles
      roleDraft.value = cloneRoles(routingResult.value.roles)
      effectiveRoles.value = routingResult.value.effective_roles
    }
    if (settingsResult.status === 'fulfilled') generationSettings.value = settingsResult.value
    isLoading.value = false
    if (loadError.value) toast.show(`读取模型连接失败：${loadError.value}`, 'error')
  }

  function beginNewConnection(provider?: ProviderPreset['provider']) {
    if (!provider) {
      draft.value = null
      activeConnectionId.value = null
      probeResult.value = null
      return
    }
    const preset = providerPresets.value.find((item) => item.provider === provider) ?? FALLBACK_PROVIDER_PRESETS.find((item) => item.provider === provider)!
    draft.value = {
      name: preset.display_name,
      provider: preset.provider,
      base_url: preset.base_url,
      models: [...preset.recommended_models],
      api_key_env: '',
      api_key: '',
      api_key_hint: '',
      api_key_configured: false,
      enabled: true,
    }
    activeConnectionId.value = null
    probeResult.value = null
  }

  function changeDraftProvider(provider: ProviderPreset['provider']) {
    if (!draft.value || draft.value.id) return
    const oldPreset = activePreset.value
    const preset = providerPresets.value.find((item) => item.provider === provider) ?? FALLBACK_PROVIDER_PRESETS.find((item) => item.provider === provider)!
    if (draft.value.name === oldPreset?.display_name) draft.value.name = preset.display_name
    draft.value.provider = preset.provider
    draft.value.base_url = preset.base_url
    draft.value.models = [...preset.recommended_models]
    probeResult.value = null
  }

  function selectConnection(id: string) {
    const connection = connections.value.find((item) => item.id === id)
    if (!connection) return
    activeConnectionId.value = id
    draft.value = draftFromConnection(connection)
    probeResult.value = null
  }

  function copyConnection(connection: Connection) {
    draft.value = {
      name: `${connection.name} 副本`,
      provider: connection.provider,
      base_url: connection.base_url,
      models: [...connection.models],
      api_key_env: connection.api_key_env,
      api_key: '',
      api_key_hint: '',
      api_key_configured: false,
      enabled: true,
    }
    activeConnectionId.value = null
    probeResult.value = null
  }

  function toggleDraftModel(model: string) {
    if (!draft.value) return
    draft.value.models = draft.value.models.includes(model)
      ? draft.value.models.filter((item) => item !== model)
      : [...draft.value.models, model]
  }

  function addDraftModel(model: string) {
    const clean = model.trim()
    if (!draft.value || !clean || draft.value.models.includes(clean)) return false
    draft.value.models = [...draft.value.models, clean]
    return true
  }

  function removeDraftModel(model: string) {
    if (draft.value) draft.value.models = draft.value.models.filter((item) => item !== model)
  }

  async function saveDraft() {
    if (!draft.value) return null
    isSaving.value = true
    const current = draft.value
    const payload: ConnectionPayload = {
      name: current.name.trim(),
      ...(current.id ? {} : { provider: current.provider }),
      base_url: current.base_url.trim(),
      models: [...current.models],
      api_key_env: current.api_key_env.trim(),
      enabled: current.enabled,
    }
    if (current.api_key.trim()) payload.api_key = current.api_key.trim()
    try {
      const saved = current.id ? await updateConnection(current.id, payload) : await createConnection({ ...payload, provider: current.provider })
      const index = connections.value.findIndex((item) => item.id === saved.id)
      if (index < 0) connections.value = [saved, ...connections.value]
      else connections.value[index] = saved
      activeConnectionId.value = saved.id
      draft.value = draftFromConnection(saved)
      probeResult.value = null
      toast.show('连接已保存。')
      return saved
    } catch (error) {
      toast.show(errorMessage(error, current.api_key), 'error')
      throw error
    } finally {
      isSaving.value = false
    }
  }

  async function setConnectionEnabled(connection: Connection, enabled: boolean) {
    try {
      const saved = await updateConnection(connection.id, { enabled })
      const index = connections.value.findIndex((item) => item.id === saved.id)
      if (index >= 0) connections.value[index] = saved
      if (draft.value?.id === saved.id) draft.value = draftFromConnection(saved)
      toast.show(enabled ? '连接已启用。' : '连接已停用。')
      return saved
    } catch (error) {
      toast.show(errorMessage(error), 'error')
      throw error
    }
  }

  async function testDraft() {
    if (!draft.value) return null
    isTesting.value = true
    const current = draft.value
    try {
      const result = current.id
        ? await testSavedConnection(current.id)
        : await probeConnection({
            provider: current.provider,
            base_url: current.base_url,
            model: current.models[0] ?? '',
            models: [...current.models],
            ...(current.api_key.trim() ? { api_key: current.api_key.trim() } : {}),
          })
      const safeResult = { ...result, message: errorMessage(new Error(result.message), current.api_key) }
      probeResult.value = safeResult
      if (safeResult.ok) toast.show(safeResult.message)
      else toast.show(safeResult.message, 'error')
      return safeResult
    } catch (error) {
      probeResult.value = { ok: false, status_code: error instanceof ApiError ? error.status : 0, message: errorMessage(error, current.api_key), checked_at: '' }
      toast.show(errorMessage(error, current.api_key), 'error')
      throw error
    } finally {
      isTesting.value = false
    }
  }

  async function loadModels() {
    if (!draft.value) return { models: [], source: 'fallback' as const }
    isLoadingModels.value = true
    try {
      if (draft.value.id) {
        const result = await listConnectionModels(draft.value.id)
        modelCatalogs.value[draft.value.id] = result
        return result
      }
      const result = { models: [...(activePreset.value?.recommended_models ?? [])], source: 'fallback' as const }
      modelCatalogs.value.new = result
      return result
    } catch (error) {
      const id = draft.value.id
      const localModels = id
        ? connections.value.find((item) => item.id === id)?.models ?? []
        : activePreset.value?.recommended_models ?? []
      const result = { models: [...localModels], source: 'fallback' as const }
      modelCatalogs.value[id ?? 'new'] = result
      toast.show(`拉取模型列表失败，已保留本地模型：${errorMessage(error)}`, 'error')
      return result
    } finally {
      isLoadingModels.value = false
    }
  }

  async function loadModelsForConnection(id: string) {
    if (modelCatalogs.value[id]) return modelCatalogs.value[id]
    const result = await listConnectionModels(id)
    modelCatalogs.value[id] = result
    return result
  }

  async function removeConnection(id: string) {
    try {
      await deleteConnection(id)
      connections.value = connections.value.filter((item) => item.id !== id)
      delete modelCatalogs.value[id]
      if (activeConnectionId.value === id) {
        draft.value = null
        activeConnectionId.value = connections.value[0]?.id ?? null
        if (activeConnectionId.value) selectConnection(activeConnectionId.value)
      }
      toast.show('连接已删除。')
    } catch (error) {
      toast.show(errorMessage(error), 'error')
      throw error
    }
  }

  function changeRoleConnection(role: GenerationRole, connectionId: string) {
    roleDraft.value[role] = { connection_id: connectionId, model_id: '' }
  }

  function changeRoleModel(role: GenerationRole, modelId: string) {
    roleDraft.value[role] = { ...roleDraft.value[role], model_id: modelId }
  }

  async function saveRoles() {
    isSavingRoles.value = true
    try {
      const saved = await saveRoleRouting(cloneRoles(roleDraft.value))
      roles.value = cloneRoles(saved)
      roleDraft.value = cloneRoles(saved)
      const current = await getRoleRouting()
      effectiveRoles.value = current.effective_roles
      toast.show('角色路由已保存。')
    } catch (error) {
      toast.show(errorMessage(error), 'error')
      throw error
    } finally {
      isSavingRoles.value = false
    }
  }

  async function setProgressiveVisualization(enabled: boolean) {
    const current = generationSettings.value
    if (!current || !current.provider_config_valid || !current.provider) {
      throw new Error('当前生成配置无效，无法保存生成偏好。')
    }
    const previous = current.progressive_visualization_enabled
    current.progressive_visualization_enabled = enabled
    isSavingPreference.value = true
    try {
      generationSettings.value = await saveGenerationSettings({
        provider: current.provider,
        model: current.model,
        base_url: current.base_url,
        progressive_visualization_enabled: enabled,
      })
      toast.show('生成偏好已保存。')
    } catch (error) {
      current.progressive_visualization_enabled = previous
      toast.show(errorMessage(error), 'error')
      throw error
    } finally {
      isSavingPreference.value = false
    }
  }

  return {
    connections, providerPresets, activeConnectionId, draft, modelCatalogs, roles, roleDraft, effectiveRoles,
    generationSettings, isLoading, isSaving, isTesting, isLoadingModels, isSavingRoles, isSavingPreference,
    probeResult, loadError, activeConnection, activePreset,
    load, beginNewConnection, changeDraftProvider, selectConnection, copyConnection, toggleDraftModel,
    addDraftModel, removeDraftModel, saveDraft, setConnectionEnabled, testDraft, loadModels, loadModelsForConnection,
    removeConnection, changeRoleConnection, changeRoleModel, saveRoles, setProgressiveVisualization,
  }
})
