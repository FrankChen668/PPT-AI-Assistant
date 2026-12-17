<script setup lang="ts">
import { PopoverContent, PopoverPortal } from 'reka-ui'
import { cn } from '@/lib/utils'

const props = defineProps<{ class?: string }>()
</script>

<template>
  <PopoverPortal to=".next-app">
    <PopoverContent v-bind="$attrs" :class="cn('z-50 w-72 rounded-md border border-border bg-popover p-4 text-popover-foreground shadow-pop outline-none', props.class)">
      <slot />
    </PopoverContent>
  </PopoverPortal>
</template>
