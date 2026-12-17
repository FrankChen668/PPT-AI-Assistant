<script setup lang="ts">
import { SelectContent, SelectPortal, SelectViewport } from 'reka-ui'
import { cn } from '@/lib/utils'

const props = defineProps<{ class?: string; position?: 'popper' | 'item-aligned' }>()
</script>

<template>
  <SelectPortal to=".next-app">
    <SelectContent v-bind="$attrs" :position="props.position || 'popper'" :class="cn('z-50 max-h-80 min-w-32 overflow-hidden rounded-md border border-border bg-popover text-popover-foreground shadow-pop', props.class)">
      <SelectViewport class="p-1"><slot /></SelectViewport>
    </SelectContent>
  </SelectPortal>
</template>
