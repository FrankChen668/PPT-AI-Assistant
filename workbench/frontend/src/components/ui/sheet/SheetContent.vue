<script setup lang="ts">
import { computed } from 'vue'
import { DialogClose, DialogContent, DialogOverlay, DialogPortal } from 'reka-ui'
import { X } from 'lucide-vue-next'
import { cn } from '@/lib/utils'

const props = withDefaults(defineProps<{ side?: 'top' | 'right' | 'bottom' | 'left'; class?: string }>(), { side: 'right' })
const sideClasses = computed(() => ({
  top: 'inset-x-0 top-0 max-h-[85vh] border-b',
  right: 'inset-y-0 right-0 h-full w-[min(400px,90vw)] border-l',
  bottom: 'inset-x-0 bottom-0 max-h-[85vh] border-t',
  left: 'inset-y-0 left-0 h-full w-[min(400px,90vw)] border-r',
}[props.side]))
</script>

<template>
  <DialogPortal to=".next-app">
    <DialogOverlay class="fixed inset-0 z-50 bg-backdrop" />
    <DialogContent v-bind="$attrs" :class="cn('fixed z-50 overflow-y-auto bg-card p-6 text-card-foreground shadow-pop focus:outline-none', sideClasses, props.class)">
      <slot />
      <DialogClose aria-label="关闭" class="absolute right-4 top-4 rounded-sm p-1 text-muted-foreground hover:bg-muted hover:text-foreground">
        <X class="size-4" aria-hidden="true" />
      </DialogClose>
    </DialogContent>
  </DialogPortal>
</template>
