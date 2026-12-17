import { defineStore } from 'pinia'
import { reactive, ref } from 'vue'
import { readLegacyCreationDraft } from '@/api/creationDraft'
import type { CreateTaskPayload } from '@/api/tasks'

export const CREATION_DRAFT_KEY = 'workbench.next.creationDraft.v1'

export interface CreationDraft {
  workflowMode: 'prompt_deck' | 'document_deck'
  legacyWorkflowMode: string
  prompt: string
  scene: string
  targetPageCount: string
  styleProfile: string
  paletteId: string
  polishEffort: 'fast' | 'balanced'
  templateMode: string
  selectedTemplateId: string
  documentInput: string
  uploads: { filename: string; size_bytes: number; source_path: string; relative_path?: string }[]
}

const defaults = (): CreationDraft => ({ workflowMode: 'prompt_deck', legacyWorkflowMode: '', prompt: '', scene: 'proposal', targetPageCount: 'auto', styleProfile: 'consulting_blue', paletteId: 'consulting_classic', polishEffort: 'balanced', templateMode: 'free', selectedTemplateId: '', documentInput: '', uploads: [] })
const first = (value: unknown, fallback: string) => typeof value === 'string' ? value : fallback

export const useCreationStore = defineStore('creation', () => {
  const form = reactive(defaults())
  const restored = ref(false)

  function restoreDraft() {
    if (restored.value) return
    let saved: Record<string, unknown> | null = null
    try {
      const raw = window.localStorage.getItem(CREATION_DRAFT_KEY)
      if (raw) saved = JSON.parse(raw) as Record<string, unknown>
    } catch { saved = null }
    if (!saved) {
      const legacy = readLegacyCreationDraft()
      if (legacy && typeof legacy === 'object') saved = legacy as Record<string, unknown>
    }
    if (saved) {
      const oldMode = first(saved.workflowMode ?? saved.workflow_mode, '')
      form.workflowMode = oldMode === 'document_deck' ? 'document_deck' : 'prompt_deck'
      form.legacyWorkflowMode = oldMode && !['prompt_deck', 'document_deck', 'single_page'].includes(oldMode) ? oldMode : ''
      form.prompt = first(saved.prompt, '')
      form.scene = first(saved.scene, form.scene)
      form.targetPageCount = first(saved.targetPageCount ?? saved.target_page_count ?? saved.pageCount, form.targetPageCount)
      form.styleProfile = first(saved.styleProfile ?? saved.style_profile, form.styleProfile)
      form.paletteId = first(saved.paletteId ?? saved.palette_id, form.paletteId)
      const polish = first(saved.polishEffort ?? saved.polish_effort, form.polishEffort)
      form.polishEffort = polish === 'fast' ? 'fast' : 'balanced'
      form.templateMode = first(saved.templateMode ?? saved.template_mode, form.templateMode)
      form.selectedTemplateId = first(saved.selectedTemplateId ?? saved.selected_template_id, '')
      form.documentInput = first(saved.documentInput ?? saved.sourceInput ?? saved.document_input, '')
      if (Array.isArray(saved.uploads)) form.uploads = saved.uploads.filter((item): item is CreationDraft['uploads'][number] => !!item && typeof item === 'object' && typeof (item as { source_path?: unknown }).source_path === 'string')
    }
    restored.value = true
  }

  function saveDraft() {
    try { window.localStorage.setItem(CREATION_DRAFT_KEY, JSON.stringify(form)) } catch { /* Storage failure must not block creation. */ }
  }

  function buildPayload(): CreateTaskPayload {
    const count = form.targetPageCount === 'auto' ? 1 : Math.max(1, Number(form.targetPageCount) || 1)
    const sourceInputs = form.workflowMode === 'document_deck'
      ? [...form.documentInput.split(/\r?\n/).map((item) => item.trim()).filter(Boolean), ...form.uploads.map((item) => item.source_path).filter(Boolean)]
      : []
    return {
      prompt: form.prompt,
      deck_type: count > 1 ? 'multi' : 'single',
      page_count: count,
      scene: form.scene,
      style_profile: form.styleProfile,
      palette_id: form.paletteId,
      polish_effort: form.polishEffort,
      template_mode: form.templateMode,
      selected_template_id: form.selectedTemplateId,
      workflow_mode: form.workflowMode,
      source_inputs: [...new Set(sourceInputs)],
    }
  }

  function setWorkflowMode(mode: CreationDraft['workflowMode']) { form.workflowMode = mode; form.legacyWorkflowMode = '' }

  return { form, restored, restoreDraft, saveDraft, buildPayload, setWorkflowMode }
})
