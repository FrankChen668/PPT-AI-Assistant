<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import { RouterLink, RouterView, useRoute } from 'vue-router'
import { PanelLeftClose, PanelLeftOpen, Plus, Settings2, Presentation } from 'lucide-vue-next'
import { useRecentTasksStore } from '@/stores/recentTasks'
import { useTasksStore } from '@/stores/tasks'
import ToastHost from '@/layouts/ToastHost.vue'

const route = useRoute()
const recentTasks = useRecentTasksStore()
const tasks = useTasksStore()
const isCollapsed = ref(false)

onMounted(() => { void tasks.refresh().catch(() => undefined) })

watch(() => route.params.id, (id) => {
  if (typeof id === 'string' && id) recentTasks.visit(id)
}, { immediate: true })
</script>

<template>
  <div class="next-app">
    <div class="app-shell" :class="{ 'is-collapsed': isCollapsed }">
      <aside class="app-sidebar" :data-collapsed="isCollapsed" aria-label="工作台侧边栏">
        <div class="sidebar-header">
          <div class="brand-mark">
            <span class="brand-icon"><Presentation class="size-4" aria-hidden="true" /></span>
            <span v-if="!isCollapsed" class="brand-name">工作区</span>
          </div>
          <button
            type="button"
            class="rounded-md p-2 text-muted-foreground hover:bg-surface-hover hover:text-text-primary"
            :aria-label="isCollapsed ? '展开导航栏' : '折叠导航栏'"
            :aria-expanded="!isCollapsed"
            @click="isCollapsed = !isCollapsed"
          >
            <PanelLeftOpen v-if="isCollapsed" class="size-4" aria-hidden="true" />
            <PanelLeftClose v-else class="size-4" aria-hidden="true" />
          </button>
        </div>

        <nav class="sidebar-body" aria-label="主导航">
          <div class="nav-group">
            <RouterLink to="/" class="nav-link new-link" title="新建" active-class="" exact-active-class="nav-link-active">
              <Plus aria-hidden="true" /><span class="nav-label">新建</span>
            </RouterLink>
          </div>

          <div class="nav-group">
            <span class="nav-heading">最近作品</span>
            <RouterLink v-for="id in recentTasks.taskIds" :key="id" :to="`/tasks/${encodeURIComponent(id)}`" class="nav-link recent-task-link" :title="recentTasks.label(id)">
              <Presentation aria-hidden="true" /><span class="nav-label min-w-0 flex-1 truncate">{{ recentTasks.label(id) }}</span>
            </RouterLink>
            <p v-if="recentTasks.taskIds.length === 0 && !isCollapsed" class="px-2 text-xs text-muted-foreground">暂无最近任务</p>
          </div>
        </nav>
        <div class="sidebar-footer">
          <RouterLink to="/settings/models" class="nav-link" title="模型设置">
            <Settings2 aria-hidden="true" /><span class="nav-label">模型设置</span>
          </RouterLink>
        </div>
      </aside>

      <main class="app-main" id="main-content">
        <RouterView />
      </main>
      <ToastHost />
    </div>
  </div>
</template>
