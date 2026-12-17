<script setup lang="ts">
import { TabsContent } from 'reka-ui'
import { cn } from '@/lib/utils'
const props = defineProps<{ value: string | number; class?: string }>()
</script>

<template><TabsContent v-bind="$attrs" :value="props.value" :class="cn('mt-2 focus-visible:ring-2 focus-visible:ring-ring', props.class)"><slot /></TabsContent></template>
