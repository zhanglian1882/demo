import { createRouter, createWebHistory } from 'vue-router'
import ProjectsView from './views/ProjectsView.vue'
import GraphSmokeView from './views/GraphSmokeView.vue'

export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'projects', component: ProjectsView, meta: { title: '项目列表' } },
    { path: '/graph', name: 'graph', component: GraphSmokeView, meta: { title: '图谱冒烟' } },
  ],
})
