import { createRouter, createWebHistory } from 'vue-router'
import ProjectsView from './views/ProjectsView.vue'
import DocumentsView from './views/DocumentsView.vue'
import GraphExplorerView from './views/GraphExplorerView.vue'
import GraphSmokeView from './views/GraphSmokeView.vue'
import RulesView from './views/RulesView.vue'
import FindingsView from './views/FindingsView.vue'
import ChangesView from './views/ChangesView.vue'

export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'projects', component: ProjectsView, meta: { title: '项目列表' } },
    { path: '/documents', name: 'documents', component: DocumentsView, meta: { title: '文档与条款' } },
    { path: '/rules', name: 'rules', component: RulesView, meta: { title: '规则管理' } },
    { path: '/findings', name: 'findings', component: FindingsView, meta: { title: '规则筛查与疑点' } },
    { path: '/changes', name: 'changes', component: ChangesView, meta: { title: '版本对比与变更集' } },
    { path: '/graph', name: 'graph', component: GraphExplorerView, meta: { title: '图谱视图' } },
    { path: '/smoke', name: 'smoke', component: GraphSmokeView, meta: { title: '图库冒烟' } },
  ],
})
