import { defineStore } from 'pinia'
import { ref } from 'vue'

export interface ToastMessage {
  id: number
  message: string
  type: 'success' | 'error'
}

export const useToastStore = defineStore('toast', () => {
  const messages = ref<ToastMessage[]>([])
  let nextId = 1

  function remove(id: number) {
    messages.value = messages.value.filter((item) => item.id !== id)
  }

  function show(message: string, type: ToastMessage['type'] = 'success') {
    const id = nextId++
    messages.value.push({ id, message, type })
    setTimeout(() => remove(id), 4500)
  }

  return { messages, show, remove }
})
