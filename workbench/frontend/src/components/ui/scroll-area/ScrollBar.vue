<script setup lang="ts">
import { ScrollAreaScrollbar, ScrollAreaThumb } from 'reka-ui'
import { cn } from '@/lib/utils'

const props = withDefaults(defineProps<{ class?: string; orientation?: 'horizontal' | 'vertical' }>(), { orientation: 'vertical' })
</script>

<template>
  <ScrollAreaScrollbar :orientation="props.orientation" :class="cn('flex touch-none select-none p-0.5 transition-colors', props.orientation === 'vertical' ? 'h-full w-2.5 border-l border-l-transparent' : 'h-2.5 flex-col border-t border-t-transparent', props.class)">
    <ScrollAreaThumb class="relative flex-1 rounded-full bg-border" />
  </ScrollAreaScrollbar>
</template>
