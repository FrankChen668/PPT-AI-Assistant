<script setup lang="ts">
import { ScrollAreaRoot, ScrollAreaViewport } from 'reka-ui'
import { cn } from '@/lib/utils'
import ScrollBar from './ScrollBar.vue'

const props = defineProps<{ class?: string; viewportClass?: string }>()
</script>

<template>
  <ScrollAreaRoot v-bind="$attrs" :class="cn('relative overflow-hidden', props.class)">
    <ScrollAreaViewport :class="cn('h-full w-full rounded-[inherit]', props.viewportClass)"><slot /></ScrollAreaViewport>
    <ScrollBar />
  </ScrollAreaRoot>
</template>
