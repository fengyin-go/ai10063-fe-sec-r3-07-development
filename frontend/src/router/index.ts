import { createRouter, createWebHistory } from 'vue-router'

import Overview from '@/views/Overview.vue'
import PublishEntry from '@/views/PublishEntry.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'overview', component: Overview },
    { path: '/publish', name: 'publish-entry', component: PublishEntry },
    { path: '/:moduleKey', name: 'module', component: WorkbenchView, props: true },
  ],
})

export default router
