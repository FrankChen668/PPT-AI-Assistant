<script setup lang="ts">
import { cn } from '@/lib/utils'

const props = defineProps<{ class?: string; modelValue?: string }>()
const emit = defineEmits<{ 'update:modelValue': [value: string] }>()
function updateValue(event: Event) { emit('update:modelValue', (event.target as HTMLTextAreaElement).value) }
</script>

<template>
  <textarea
    v-bind="$attrs"
    :value="props.modelValue"
    :class="cn('flex min-h-24 w-full rounded-md border border-input bg-card px-3 py-2 text-sm text-foreground shadow-card placeholder:text-muted-foreground focus-visible:ring-2 focus-visible:ring-ring disabled:cursor-not-allowed disabled:opacity-50', props.class)"
    @input="updateValue"
  />
</template>
