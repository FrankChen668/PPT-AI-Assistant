<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useTasksStore } from '@/stores/tasks'
import { useToastStore } from '@/stores/toast'
import type { WorkbenchTask } from '@/api/tasks'

const tasksStore = useTasksStore()
const toast = useToastStore()
const router = useRouter()
const query = ref('')
const status = ref('all')
const selected = ref<string[]>([])
const rowErrors = ref<Record<string, string>>({})
const visibleTasks = computed(() => tasksStore.tasks.filter((task) => {
  const text = `${task.title || task.task_title || ''} ${task.project_name || ''} ${task.user_prompt || ''} ${task.id}`.toLowerCase()
  const matchesQuery = !query.value.trim() || text.includes(query.value.trim().toLowerCase())
  const taskStatus = task.status || 'unknown'
  const matchesStatus = status.value === 'all' || taskStatus === status.value || (status.value === 'active' && taskStatus === 'running')
  return matchesQuery && matchesStatus
}))
const allVisibleSelected = computed(() => visibleTasks.value.length > 0 && visibleTasks.value.every((task) => selected.value.includes(task.id)))
const isMissing = (task: WorkbenchTask) => task.status === 'missing_project' || task.project_status === 'missing'
const title = (task: WorkbenchTask) => task.title || task.task_title || task.project_name || '未命名任务'
const statusText = (task: WorkbenchTask) => ({ missing_project: '项目缺失', active: '进行中', running: '进行中', ready: '可生成', blocked: '需处理', completed: '已完成', archived: '已归档' }[task.status || ''] || task.status || '状态未知')
function updatedLabel(value?: string) {
  const date = value ? new Date(value) : null
  if (!date || Number.isNaN(date.getTime())) return '—'
  const pad = (part: number) => String(part).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

function errorText(error: unknown) {
  const err = error as { status?: number; message?: string }
  return err.status === 409
    ? '任务仍在生成、质检或导出中，暂时无法物理清理。请等待任务结束后重试。'
    : err.message || '操作失败，请稍后重试。'
}

async function load() {
  try { await tasksStore.refresh() } catch (error) { toast.show(errorText(error), 'error') }
}
async function openTask(task: WorkbenchTask) {
  if (isMissing(task)) return
  try {
    await tasksStore.activate(task.id)
    await router.push({ name: 'task-detail', params: { id: task.id } })
  } catch (error) { toast.show(errorText(error), 'error') }
}
function toggleVisibleSelection() {
  const visibleIds = visibleTasks.value.map((task) => task.id)
  selected.value = allVisibleSelected.value ? selected.value.filter((id) => !visibleIds.includes(id)) : [...new Set([...selected.value, ...visibleIds])]
}
async function recoverableDelete(ids: string[]) {
  if (!ids.length || !window.confirm(`将 ${ids.length} 个任务执行可恢复删除？项目文件会移入本机删除归档。`)) return
  const failures: string[] = []
  for (const id of ids) {
    try { await tasksStore.remove(id); delete rowErrors.value[id] }
    catch (error) { const message = errorText(error); failures.push(message); rowErrors.value[id] = message }
  }
  selected.value = selected.value.filter((id) => !ids.includes(id))
  if (failures.length) toast.show(failures[0], 'error')
  else toast.show(`已将 ${ids.length} 个任务移入删除归档。`)
}
async function physicalPurge(task: WorkbenchTask) {
  if (!window.confirm(`永久清理「${title(task)}」？这会删除本机项目文件且无法恢复。`)) return
  try {
    await tasksStore.purge(task.id)
    delete rowErrors.value[task.id]
    selected.value = selected.value.filter((id) => id !== task.id)
    toast.show('任务与项目文件已永久清理。')
  } catch (error) {
    const message = errorText(error)
    rowErrors.value[task.id] = message
    toast.show(message, 'error')
  }
}
onMounted(load)
</script>

<template>
  <section class="view-content tasks-view" aria-labelledby="tasks-title">
    <header class="page-heading">
      <div><p class="eyebrow">工作区 / 任务</p><h1 id="tasks-title">全部任务</h1><p class="view-description">集中查看、继续处理或清理本机创建的演示文稿任务。</p></div>
      <RouterLink class="primary-link" to="/new">＋ 新建任务</RouterLink>
    </header>

    <div class="list-toolbar">
      <input v-model="query" type="search" aria-label="搜索任务" placeholder="搜索标题、项目名或提示词" />
      <select v-model="status" aria-label="按状态筛选">
        <option value="all">全部状态</option><option value="active">进行中</option><option value="ready">可生成</option><option value="blocked">需处理</option><option value="completed">已完成</option><option value="missing_project">项目缺失</option>
      </select>
      <button class="quiet-button danger-quiet" :disabled="!selected.length" @click="recoverableDelete(selected)">批量可恢复删除（{{ selected.length }}）</button>
      <button class="quiet-button" :disabled="tasksStore.loading" @click="load">重新加载</button>
    </div>

    <div class="task-table-wrap">
      <table class="task-table">
        <thead><tr><th><input type="checkbox" aria-label="全选可见任务" :checked="allVisibleSelected" @change="toggleVisibleSelection" /></th><th>任务</th><th>状态</th><th>页数</th><th>最近更新</th><th><span class="sr-only">操作</span></th></tr></thead>
        <tbody>
          <tr v-for="task in visibleTasks" :key="task.id" :class="{ 'task-missing': isMissing(task) }">
            <td><input v-model="selected" type="checkbox" :value="task.id" :aria-label="`选择${title(task)}`" /></td>
            <td class="task-name"><strong>{{ title(task) }}</strong><span>{{ task.project_name || task.user_prompt || task.id }}</span><small v-if="isMissing(task)" class="missing-note">项目文件缺失；打开和编辑已禁用，可清理任务记录。</small></td>
            <td class="task-status-cell"><span class="status-pill" :data-status="task.status">{{ statusText(task) }}</span></td>
            <td>{{ task.slide_count ?? '—' }}</td>
            <td class="task-updated" :title="task.updated_at || ''">{{ updatedLabel(task.updated_at) }}</td>
            <td class="task-actions">
              <button class="open-button" :disabled="isMissing(task)" @click="openTask(task)">打开</button>
              <button class="quiet-button danger-quiet" @click="recoverableDelete([task.id])">可恢复删除</button>
              <button class="quiet-button danger-quiet" @click="physicalPurge(task)">物理清理</button>
              <p v-if="rowErrors[task.id]" class="row-error" role="alert">{{ rowErrors[task.id] }}</p>
            </td>
          </tr>
          <tr v-if="!visibleTasks.length"><td colspan="6" class="empty-state">{{ tasksStore.loading ? '正在读取任务…' : '没有符合条件的任务。' }}</td></tr>
        </tbody>
      </table>
    </div>
  </section>
</template>

<style scoped>
.tasks-view { max-width: 1280px; }
.page-heading { display: flex; align-items: flex-end; justify-content: space-between; gap: 24px; }
.primary-link,.open-button { display: inline-flex; align-items: center; justify-content: center; min-height: 36px; border: 0; border-radius: 8px; padding: 0 14px; background: var(--action-primary-bg); color: var(--action-primary-text); font-size: 13px; font-weight: 600; text-decoration: none; }
.primary-link:hover,.open-button:hover { background: var(--action-primary-hover); }
.open-button:disabled { cursor: not-allowed; opacity: .4; }
.list-toolbar { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin: 28px 0 12px; }
.list-toolbar input[type=search],.list-toolbar select { min-height: 38px; border: 1px solid var(--border-default); border-radius: 8px; padding: 0 12px; background: var(--surface-panel); color: var(--text-primary); font-size: 13px; }
.list-toolbar input[type=search] { min-width: min(360px,100%); flex: 1; }
.quiet-button { min-height: 34px; border: 1px solid var(--border-subtle); border-radius: 7px; padding: 0 10px; background: transparent; color: var(--text-secondary); font-size: 12px; }
.quiet-button:hover:not(:disabled) { background: var(--surface-hover); color: var(--text-primary); }
.quiet-button:disabled { opacity: .4; cursor: not-allowed; }
.danger-quiet { color: #8e4a4a; }
.task-table-wrap { overflow-x: auto; border: 1px solid var(--border-subtle); border-radius: 12px; background: var(--surface-panel); }
.task-table { width: 100%; border-collapse: collapse; font-size: 13px; }
.task-table th,.task-table td { border-bottom: 1px solid var(--border-subtle); padding: 13px 12px; text-align: left; vertical-align: middle; }
.task-table th { color: var(--text-muted); font-size: 11px; font-weight: 600; }
.task-table tr:last-child td { border-bottom: 0; }
.task-name { min-width: 250px; max-width: 480px; }
.task-name strong,.task-name span { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.task-name span { max-width: 420px; margin-top: 4px; color: var(--text-muted); font-size: 11px; }
.task-status-cell { min-width: 84px; white-space: nowrap; }
.task-updated { min-width: 148px; white-space: nowrap; font-size: 12px; }
.missing-note,.row-error { display: block; margin-top: 5px; color: #9a4b39; font-size: 11px; }
.status-pill { display: inline-block; border-radius: 999px; padding: 4px 8px; background: var(--surface-subtle); color: var(--text-secondary); font-size: 11px; }
.status-pill[data-status=completed] { background: var(--state-success-soft); color: var(--state-success); }
.status-pill[data-status=blocked],.status-pill[data-status=missing_project] { background: var(--state-warning-soft); color: var(--state-warning); }
.task-actions { min-width: 250px; white-space: nowrap; }
.task-actions .quiet-button { margin-left: 4px; }
.empty-state { height: 120px; color: var(--text-muted); text-align: center !important; }
@media(max-width:800px){.page-heading{align-items:flex-start;flex-direction:column}.task-actions{min-width:220px}.view-content{padding:28px 20px}}
</style>
