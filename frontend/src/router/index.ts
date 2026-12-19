import { createRouter, createWebHistory } from 'vue-router'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', redirect: '/console' },
    { path: '/console', name: 'console', component: () => import('../views/Console.vue'), meta: { title: '投档控制台' } },
    { path: '/runs', name: 'runs', component: () => import('../views/Runs.vue'), meta: { title: '运行记录' } },
    { path: '/runs/:id', name: 'run-detail', component: () => import('../views/RunDetail.vue'), meta: { title: '结果总览' } },
    { path: '/results', name: 'results', component: () => import('../views/Results.vue'), meta: { title: '结果查询' } },
    { path: '/schools/:id/result', name: 'school-result', component: () => import('../views/SchoolResult.vue'), meta: { title: '学校录取结果' } },
    { path: '/juniors/:id/result', name: 'junior-result', component: () => import('../views/JuniorResult.vue'), meta: { title: '初中录取结果' } },
    { path: '/students/:id/track', name: 'track', component: () => import('../views/Track.vue'), meta: { title: '考生轨迹' } },
    { path: '/plans/:id', name: 'plan-detail', component: () => import('../views/PlanDetail.vue'), meta: { title: '计划名单' } },
    { path: '/data', name: 'data', component: () => import('../views/Data.vue'), meta: { title: '数据管理' } },
    { path: '/stats', name: 'stats', component: () => import('../views/Stats.vue'), meta: { title: '统计' } },
    { path: '/experiment', name: 'experiment', component: () => import('../views/Experiment.vue'), meta: { title: '滑档对照' } },
    { path: '/system', name: 'system', component: () => import('../views/System.vue'), meta: { title: '系统' } },
    { path: '/:pathMatch(.*)*', redirect: '/console' }
  ]
})

router.afterEach((to) => {
  document.title = `${String(to.meta.title || '控制台')} · 广州中考录取模拟`
})

export default router