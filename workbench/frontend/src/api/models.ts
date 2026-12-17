import { apiRequest } from '@/api/client'

export type ConnectionProvider = 'google' | 'deepseek' | 'siliconflow' | 'xiaomi' | 'openai_compatible'
export type ModelSource = 'remote' | 'fallback'
export type GenerationRole = 'content_planning' | 'svg_generation' | 'page_regeneration'

export interface ProviderPreset {
  provider: ConnectionProvider
  display_name: string
  base_url: string
  requires_base_url: boolean
  recommended_models: string[]
}

export interface Connection {
  id: string
  name: string
  provider: ConnectionProvider
  base_url: string
  models: string[]
  api_key_env: string
  api_key_configured: boolean
  api_key_hint: string
  enabled: boolean
  created_at?: string
  updated_at?: string
}

export interface ConnectionPayload {
  name: string
  provider?: ConnectionProvider
  base_url: string
  models: string[]
  api_key_env: string
  api_key?: string
  enabled?: boolean
}

export interface ProbeConnectionPayload {
  provider: ConnectionProvider
  base_url: string
  model?: string
  models?: string[]
  api_key?: string
  api_key_env?: string
}

export interface ProbeResult {
  ok: boolean
  status_code: number
  message: string
  checked_at: string
}

export interface RoleRouteEntry {
  connection_id: string
  model_id: string
}

export type RoleRouting = Record<GenerationRole, RoleRouteEntry>

export interface EffectiveRole {
  provider?: string
  model?: string
  api_key_configured?: boolean
  error?: string
}

export type EffectiveRoles = Record<GenerationRole, EffectiveRole>

export interface GenerationSettings {
  provider: string
  model: string
  base_url: string
  progressive_visualization_enabled: boolean
  provider_config_valid: boolean
  config_error?: string
}

export interface ConnectionDraft {
  id?: string
  name: string
  provider: ConnectionProvider
  base_url: string
  models: string[]
  api_key_env: string
  api_key: string
  api_key_hint: string
  api_key_configured: boolean
  enabled: boolean
}

export interface ConnectionModelList {
  models: string[]
  source: ModelSource
}

export const FALLBACK_PROVIDER_PRESETS: ProviderPreset[] = [
  {
    provider: 'deepseek', display_name: 'DeepSeek', base_url: 'https://api.deepseek.com/v1', requires_base_url: false,
    recommended_models: ['deepseek-v4-flash', 'deepseek-v4-pro', 'deepseek-chat'],
  },
  {
    provider: 'google', display_name: 'Google Gemini', base_url: '', requires_base_url: false,
    recommended_models: ['gemini-3.5-flash', 'gemini-3.5-pro', 'gemini-2.5-pro', 'gemini-2.5-flash'],
  },
  {
    provider: 'siliconflow', display_name: '硅基流动', base_url: 'https://api.siliconflow.cn/v1', requires_base_url: false,
    recommended_models: ['deepseek-ai/DeepSeek-V4-Flash'],
  },
  {
    provider: 'xiaomi', display_name: '小米 MiMo', base_url: 'https://token-plan-cn.xiaomimimo.com/v1', requires_base_url: false,
    recommended_models: ['mimo-v2.5-pro'],
  },
  {
    provider: 'openai_compatible', display_name: '自定义 OpenAI 兼容', base_url: '', requires_base_url: true,
    recommended_models: [],
  },
]

export async function listConnections() {
  const response = await apiRequest<{ connections: Connection[] }>('/api/workbench/connections')
  return response.data?.connections ?? []
}

export async function listProviderPresets() {
  try {
    const response = await apiRequest<{ providers: ProviderPreset[] }>('/api/workbench/connection-presets')
    const providers = response.data?.providers
    return Array.isArray(providers) && providers.length ? providers : FALLBACK_PROVIDER_PRESETS
  } catch {
    return FALLBACK_PROVIDER_PRESETS
  }
}

export async function createConnection(payload: ConnectionPayload & { provider: ConnectionProvider }) {
  const response = await apiRequest<{ connection: Connection }>('/api/workbench/connections', {
    method: 'POST', body: JSON.stringify(payload),
  })
  return response.data!.connection
}

export async function updateConnection(id: string, payload: Partial<ConnectionPayload>) {
  const response = await apiRequest<{ connection: Connection }>(`/api/workbench/connections/${encodeURIComponent(id)}`, {
    method: 'PATCH', body: JSON.stringify(payload),
  })
  return response.data!.connection
}

export async function deleteConnection(id: string) {
  const response = await apiRequest<{ connection: Connection }>(`/api/workbench/connections/${encodeURIComponent(id)}`, { method: 'DELETE' })
  return response.data!.connection
}

export async function probeConnection(payload: ProbeConnectionPayload) {
  const response = await apiRequest<{ result: ProbeResult }>('/api/workbench/connections/probe', {
    method: 'POST', body: JSON.stringify(payload),
  })
  return response.data!.result
}

export async function testSavedConnection(id: string) {
  const response = await apiRequest<{ result: ProbeResult }>(`/api/workbench/connections/${encodeURIComponent(id)}/test`, { method: 'POST' })
  return response.data!.result
}

export async function listConnectionModels(id: string) {
  const response = await apiRequest<ConnectionModelList>(`/api/workbench/connections/${encodeURIComponent(id)}/models`)
  return response.data ?? { models: [], source: 'fallback' }
}

export async function getRoleRouting() {
  const response = await apiRequest<{ roles: RoleRouting; effective_roles: EffectiveRoles }>('/api/workbench/role-routing')
  return response.data!
}

export async function saveRoleRouting(roles: RoleRouting) {
  const response = await apiRequest<{ roles: RoleRouting }>('/api/workbench/role-routing', {
    method: 'PATCH', body: JSON.stringify({ roles }),
  })
  return response.data!.roles
}

export async function getGenerationSettings() {
  const response = await apiRequest<{ settings: GenerationSettings }>('/api/workbench/generation-settings')
  return response.data!.settings
}

export async function saveGenerationSettings(settings: Pick<GenerationSettings, 'provider' | 'model' | 'base_url' | 'progressive_visualization_enabled'>) {
  const response = await apiRequest<{ settings: GenerationSettings }>('/api/workbench/generation-settings', {
    method: 'PATCH', body: JSON.stringify(settings),
  })
  return response.data!.settings
}
