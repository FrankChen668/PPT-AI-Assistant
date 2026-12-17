import { defineStore } from 'pinia'
import { ref } from 'vue'
import type { WorkbenchTask } from '@/api/tasks'

const RECENT_TASKS_KEY = 'workbench.next.recentTasks.v1'
const MAX_RECENT_TASKS = 5

function readRecentTasks(): string[] {
  if (typeof window === 'undefined') return []
  try {
    const value: unknown = JSON.parse(window.localStorage.getItem(RECENT_TASKS_KEY) || '[]')
    return Array.isArray(value) ? value.filter((item): item is string => typeof item === 'string').slice(0, MAX_RECENT_TASKS) : []
  } catch {
    return []
  }
}

export const useRecentTasksStore = defineStore('recentTasks', () => {
  const taskIds = ref(readRecentTasks())
  const labels = ref<Record<string, string>>({})

  function visit(id: string) {
    taskIds.value = [id, ...taskIds.value.filter((item) => item !== id)].slice(0, MAX_RECENT_TASKS)
    try {
      window.localStorage.setItem(RECENT_TASKS_KEY, JSON.stringify(taskIds.value))
    } catch {
      // Private browsing or storage limits must not block navigation.
    }
  }

  function sync(tasks: WorkbenchTask[]) {
    labels.value = Object.fromEntries(tasks.map((task) => [task.id, task.title || task.topic || task.task_title || task.project_name || '未命名作品']))
    const available = new Set(tasks.map((task) => task.id))
    taskIds.value = taskIds.value.filter((id) => available.has(id))
    try { window.localStorage.setItem(RECENT_TASKS_KEY, JSON.stringify(taskIds.value)) } catch { /* Recent navigation is optional. */ }
  }

  function remember(id: string, task: Partial<WorkbenchTask>) {
    labels.value[id] = task.title || task.topic || task.task_title || task.project_name || '未命名作品'
  }

  function label(id: string) { return labels.value[id] || '未命名作品' }

  return { taskIds, labels, visit, sync, remember, label }
})
