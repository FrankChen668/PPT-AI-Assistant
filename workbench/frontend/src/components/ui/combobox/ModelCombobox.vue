<script setup lang="ts">
import { computed, ref, useId, watch } from 'vue'
import { Input } from '@/components/ui/input'

export interface ComboboxOption {
  value: string
  label: string
}

const props = withDefaults(defineProps<{
  modelValue?: string
  options: ComboboxOption[]
  placeholder?: string
  emptyText?: string
  disabled?: boolean
  class?: string
}>(), { modelValue: '', placeholder: '选择模型', emptyText: '没有匹配的模型', disabled: false })
const emit = defineEmits<{ 'update:modelValue': [value: string] }>()
const query = ref(props.modelValue)
const open = ref(false)
const activeIndex = ref(0)
const listId = useId()
watch(() => props.modelValue, (value) => { query.value = value })
watch(query, () => { activeIndex.value = 0 })
const filtered = computed(() => {
  const term = query.value.trim().toLocaleLowerCase()
  return props.options.filter((option) => !term || option.label.toLocaleLowerCase().includes(term) || option.value.toLocaleLowerCase().includes(term))
})
function select(value: string) {
  query.value = value
  emit('update:modelValue', value)
  open.value = false
}
function onKeydown(event: KeyboardEvent) {
  if (event.key === 'ArrowDown') {
    event.preventDefault()
    open.value = true
    activeIndex.value = (activeIndex.value + 1) % Math.max(filtered.value.length, 1)
  } else if (event.key === 'ArrowUp') {
    event.preventDefault()
    open.value = true
    activeIndex.value = (activeIndex.value - 1 + Math.max(filtered.value.length, 1)) % Math.max(filtered.value.length, 1)
  } else if (event.key === 'Enter') {
    event.preventDefault()
    const option = filtered.value[activeIndex.value]
    select(option?.value ?? query.value.trim())
  } else if (event.key === 'Escape') open.value = false
}
</script>

<template>
  <div class="model-combobox" :class="props.class">
    <Input
      v-bind="$attrs"
      v-model="query"
      role="combobox"
      :aria-expanded="open"
      :aria-controls="listId"
      :placeholder="props.placeholder"
      :disabled="props.disabled"
      autocomplete="off"
      @focus="open = true"
      @update:model-value="emit('update:modelValue', $event)"
      @keydown="onKeydown"
    />
    <ul v-if="open" :id="listId" class="model-combobox-options" role="listbox" :aria-label="props.emptyText">
      <li v-for="(option, index) in filtered" :key="option.value" role="option" :aria-selected="option.value === props.modelValue">
        <button type="button" :class="{ active: index === activeIndex }" @mousedown.prevent @click="select(option.value)">{{ option.label }}</button>
      </li>
      <li v-if="!filtered.length" class="model-combobox-empty">{{ props.emptyText }}；按 Enter 使用自定义 ID</li>
    </ul>
  </div>
</template>

<style scoped>
.model-combobox { position: relative; }
.model-combobox-options { position: absolute; z-index: 30; top: calc(100% + 4px); left: 0; width: 100%; max-height: 240px; overflow: auto; margin: 0; padding: 4px; border: 1px solid var(--border-default); border-radius: var(--radius-control); background: var(--surface-panel); box-shadow: var(--shadow-pop); list-style: none; }
.model-combobox-options button { width: 100%; border: 0; border-radius: 5px; padding: 8px 10px; background: transparent; color: var(--text-primary); text-align: left; }
.model-combobox-options button:hover, .model-combobox-options button.active { background: var(--surface-hover); }
.model-combobox-empty { padding: 8px 10px; color: var(--text-muted); font-size: 12px; }
</style>
