import { createRouter, createWebHistory } from 'vue-router'
import ProjectsView from './views/ProjectsView.vue'
import DocumentsView from './views/DocumentsView.vue'
import GraphExplorerView from './views/GraphExplorerView.vue'
import GraphSmokeView from './views/GraphSmokeView.vue'
import RulesView from './views/RulesView.vue'
import FindingsView from './views/FindingsView.vue'
import ChangesView from './views/ChangesView.vue'
import QualityView from './views/QualityView.vue'
import FusionView from './views/FusionView.vue'
import SearchView from './views/SearchView.vue'
import ScreeningView from './views/ScreeningView.vue'
import ReviewView from './views/ReviewView.vue'
import ReportsView from './views/ReportsView.vue'
import OperationsView from './views/OperationsView.vue'
import LoginView from './views/LoginView.vue'
import AdminView from './views/AdminView.vue'
import { authState, hasPermission, loadAuthConfig, refreshMe } from './state'

export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'projects', component: ProjectsView, meta: { title: '项目列表' } },
    { path: '/login', name: 'login', component: LoginView, meta: { title: '登录' } },
    { path: '/documents', name: 'documents', component: DocumentsView, meta: { title: '文档与条款' } },
    { path: '/search', name: 'search', component: SearchView, meta: { title: '混合检索' } },
    { path: '/screening', name: 'screening', component: ScreeningView, meta: { title: '双引擎筛查' } },
    { path: '/review', name: 'review', component: ReviewView, meta: { title: '人工复核' } },
    { path: '/reports', name: 'reports', component: ReportsView, meta: { title: '报告与导出' } },
    { path: '/operations', name: 'operations', component: OperationsView, meta: { title: '运营统计' } },
    { path: '/quality', name: 'quality', component: QualityView, meta: { title: '质量闸门' } },
    { path: '/fusion', name: 'fusion', component: FusionView, meta: { title: '融合裁决' } },
    { path: '/rules', name: 'rules', component: RulesView, meta: { title: '规则管理' } },
    { path: '/findings', name: 'findings', component: FindingsView, meta: { title: '规则筛查与疑点' } },
    { path: '/changes', name: 'changes', component: ChangesView, meta: { title: '版本对比与变更集' } },
    { path: '/graph', name: 'graph', component: GraphExplorerView, meta: { title: '图谱视图' } },
    { path: '/smoke', name: 'smoke', component: GraphSmokeView, meta: { title: '图库冒烟' } },
    {
      path: '/admin',
      name: 'admin',
      component: AdminView,
      meta: { title: '系统管理', permission: 'system.manage' },
    },
  ],
})

router.beforeEach(async (to) => {
  if (!authState.config) {
    try {
      await loadAuthConfig()
    } catch {
      // 后端不可用时保持页面可用，由页面自身提示错误
    }
  }
  if (to.path === '/login') return true
  if (authState.config?.authMode === 'token') {
    if (!authState.token) {
      return { path: '/login', query: { redirect: to.fullPath } }
    }
    if (!authState.me) {
      try {
        await refreshMe()
      } catch {
        return { path: '/login', query: { redirect: to.fullPath } }
      }
    }
  }
  const required = to.meta.permission as string | undefined
  if (required && !hasPermission(required)) return { path: '/' }
  return true
})
