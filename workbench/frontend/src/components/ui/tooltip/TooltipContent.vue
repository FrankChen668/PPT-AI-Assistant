<script setup lang="ts">
import { TooltipContent, TooltipPortal } from 'reka-ui'
import { cn } from '@/lib/utils'

const props = defineProps<{ class?: string }>()
</script>

<template>
  <TooltipPortal to=".next-app">
    <TooltipContent v-bind="$attrs" :class="cn('z-50 overflow-hidden rounded-md bg-primary px-3 py-1.5 text-xs text-primary-foreground shadow-pop', props.class)">
      <slot />
    </TooltipContent>
  </TooltipPortal>
</template>
