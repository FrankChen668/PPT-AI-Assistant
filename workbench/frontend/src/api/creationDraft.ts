export const LEGACY_CREATION_DRAFT_KEY = 'workbench.creationDraft.v1'

export function readLegacyCreationDraft(storage?: Pick<Storage, 'getItem'>): unknown | null {
  try {
    const target = storage ?? (typeof window !== 'undefined' ? window.localStorage : undefined)
    if (!target) return null
    const value = target.getItem(LEGACY_CREATION_DRAFT_KEY)
    return value ? JSON.parse(value) as unknown : null
  } catch {
    return null
  }
}
