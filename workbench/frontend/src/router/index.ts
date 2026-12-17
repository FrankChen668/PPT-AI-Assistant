import { createRouter, createWebHistory, type RouterHistory } from 'vue-router'
import TasksView from '@/views/TasksView.vue'
import WorkspaceHomeView from '@/views/WorkspaceHomeView.vue'
import CreateTaskView from '@/views/CreateTaskView.vue'
import TaskDetailView from '@/views/TaskDetailView.vue'
import ModelConfigView from '@/views/ModelConfigView.vue'

export function createAppRouter(history: RouterHistory = createWebHistory(import.meta.env.BASE_URL)) {
  const router = createRouter({
    history,
    routes: [
      { path: '/', name: 'home', component: WorkspaceHomeView },
      { path: '/tasks', name: 'tasks', component: TasksView },
      { path: '/new', redirect: '/' },
      { path: '/new/advanced', name: 'new-task-advanced', component: CreateTaskView },
      { path: '/tasks/:id', name: 'task-detail', component: TaskDetailView, props: true },
      { path: '/settings/models', name: 'model-settings', component: ModelConfigView },
      { path: '/:pathMatch(.*)*', redirect: '/' },
    ],
  })

  router.beforeEach((to) => {
    const project = to.query.project
    const projectId = Array.isArray(project) ? project[0] : project
    if (typeof projectId !== 'string' || !projectId.trim()) return true

    const { project: _legacyProject, ...query } = to.query
    return { name: 'task-detail', params: { id: projectId }, query, replace: true }
  })

  return router
}
