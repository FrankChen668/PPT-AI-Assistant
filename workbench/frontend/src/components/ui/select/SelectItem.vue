<script setup lang="ts">
import { SelectItem, SelectItemIndicator, SelectItemText } from 'reka-ui'
import { Check } from 'lucide-vue-next'
import { cn } from '@/lib/utils'

const props = defineProps<{ value: string | number; class?: string }>()
</script>

<template>
  <SelectItem v-bind="$attrs" :value="props.value" :class="cn('relative flex cursor-default select-none items-center rounded-sm py-1.5 pl-8 pr-2 text-sm outline-none focus:bg-accent focus:text-accent-foreground data-[disabled]:pointer-events-none data-[disabled]:opacity-50', props.class)">
    <span class="absolute left-2 flex size-4 items-center justify-center"><SelectItemIndicator><Check class="size-4" /></SelectItemIndicator></span>
    <SelectItemText><slot /></SelectItemText>
  </SelectItem>
</template>
