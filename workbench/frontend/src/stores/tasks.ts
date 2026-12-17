import { defineStore } from 'pinia'
import { ref } from 'vue'
import { activateTask, archiveTask, createTask, deleteTaskRecoverably, listTasks, purgeTask, type CreateTaskPayload, type WorkbenchTask } from '@/api/tasks'
import { useRecentTasksStore } from './recentTasks'

export const useTasksStore = defineStore('tasks', () => {
  const tasks = ref<WorkbenchTask[]>([])
  const loading = ref(false)

  async function refresh() {
    loading.value = true
    try {
      tasks.value = await listTasks()
      useRecentTasksStore().sync(tasks.value)
      return tasks.value
    } finally { loading.value = false }
  }
  async function activate(id: string) { return activateTask(id) }
  async function archive(id: string) { const result = await archiveTask(id); await refresh(); return result }
  async function remove(id: string) { const result = await deleteTaskRecoverably(id); await refresh(); return result }
  async function purge(id: string) { const result = await purgeTask(id); await refresh(); return result }
  async function create(payload: CreateTaskPayload) { return createTask(payload) }

  return { tasks, loading, refresh, activate, archive, remove, purge, create }
})
