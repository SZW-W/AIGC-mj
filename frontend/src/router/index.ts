import { createRouter, createWebHistory } from 'vue-router'

const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes: [
    {
      // Keep the singular URL used by older bookmarks while the canonical route stays plural.
      path: '/project/:id/storyboard',
      redirect: (to) => ({
        path: `/projects/${to.params.id}/storyboard`,
        query: to.query,
        hash: to.hash,
      }),
    },
    { path: '/', redirect: '/projects' },
    {
      path: '/login',
      name: 'login',
      component: () => import('@/views/LoginView.vue'),
      meta: { public: true },
    },
    {
      path: '/',
      component: () => import('@/layouts/MainLayout.vue'),
      children: [
        { path: 'projects', name: 'projects', component: () => import('@/views/ProjectsView.vue') },
        { path: 'projects/new', name: 'project-new', component: () => import('@/views/NewProjectView.vue') },
        { path: 'projects/trash', name: 'trash', component: () => import('@/views/TrashView.vue') },
        { path: 'settings/models', name: 'models', component: () => import('@/views/ModelsView.vue') },
        {
          path: 'projects/:id',
          component: () => import('@/layouts/ProjectLayout.vue'),
          children: [
            { path: '', redirect: (to: any) => `/projects/${to.params.id}/pipeline` },
            { path: 'pipeline', name: 'pipeline', component: () => import('@/views/PipelineView.vue') },
            { path: 'script', name: 'script', component: () => import('@/views/ScriptView.vue') },
            { path: 'assets', name: 'assets', component: () => import('@/views/AssetsView.vue') },
            { path: 'storyboard', name: 'storyboard', component: () => import('@/views/StoryboardView.vue') },
            { path: 'video-generation', name: 'video-generation', component: () => import('@/views/VideoGenerationView.vue') },
            { path: 'tasks', name: 'tasks', component: () => import('@/views/TasksView.vue') },
            { path: 'canvas', name: 'canvas', component: () => import('@/views/CanvasView.vue') },
            { path: 'editor', name: 'editor', component: () => import('@/views/EditorView.vue') },
            { path: 'export', name: 'export', component: () => import('@/views/ExportView.vue') },
            { path: 'usage', name: 'usage', component: () => import('@/views/UsageView.vue') },
            { path: 'style', name: 'project-style', component: () => import('@/views/StyleSettingsView.vue') },
            { path: 'members', name: 'members', component: () => import('@/views/MembersView.vue') },
          ],
        },
      ],
    },
  ],
})

router.beforeEach((to) => {
  const token = localStorage.getItem('aigc_token')
  if (!to.meta.public && !token) {
    return { path: '/login', query: { redirect: to.fullPath } }
  }
  if (to.path === '/login' && token) {
    return { path: '/projects' }
  }
  return true
})

export default router
