import { createRouter, createWebHistory } from 'vue-router'
import ProjectsView from './views/ProjectsView.vue'
import DocumentsView from './views/DocumentsView.vue'
import GraphExplorerView from './views/GraphExplorerView.vue'
import GraphSmokeView from './views/GraphSmokeView.vue'

export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'projects', component: ProjectsView, meta: { title: '项目列表' } },
    { path: '/documents', name: 'documents', component: DocumentsView, meta: { title: '文档与条款' } },
    { path: '/graph', name: 'graph', component: GraphExplorerView, meta: { title: '图谱视图' } },
    { path: '/smoke', name: 'smoke', component: GraphSmokeView, meta: { title: '图库冒烟' } },
  ],
})
