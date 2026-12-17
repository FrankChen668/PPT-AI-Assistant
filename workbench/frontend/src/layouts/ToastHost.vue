<script setup lang="ts">
import { X } from 'lucide-vue-next'
import { useToastStore } from '@/stores/toast'

const toast = useToastStore()
</script>

<template>
  <div class="toast-host" aria-live="polite" aria-atomic="false">
    <TransitionGroup name="toast">
      <div v-for="item in toast.messages" :key="item.id" class="toast-item" :data-type="item.type" :role="item.type === 'error' ? 'alert' : 'status'">
        <span>{{ item.message }}</span>
        <button type="button" class="ml-auto rounded p-1 text-muted-foreground hover:bg-muted" aria-label="关闭提示" @click="toast.remove(item.id)">
          <X class="size-4" aria-hidden="true" />
        </button>
      </div>
    </TransitionGroup>
  </div>
</template>
