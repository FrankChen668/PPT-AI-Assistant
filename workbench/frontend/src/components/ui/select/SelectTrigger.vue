<script setup lang="ts">
import { SelectTrigger } from 'reka-ui'
import { ChevronDown } from 'lucide-vue-next'
import { cn } from '@/lib/utils'

const props = defineProps<{ class?: string }>()
</script>

<template>
  <SelectTrigger v-bind="$attrs" :class="cn('flex h-10 w-full items-center justify-between rounded-md border border-input bg-card px-3 py-2 text-sm text-foreground shadow-card focus-visible:ring-2 focus-visible:ring-ring disabled:cursor-not-allowed disabled:opacity-50', props.class)">
    <slot />
    <ChevronDown class="size-4 opacity-60" aria-hidden="true" />
  </SelectTrigger>
</template>
