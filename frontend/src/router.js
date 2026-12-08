import { createRouter, createWebHistory } from 'vue-router'
import { store } from './store'

const routes = [
  { path: '/', name: 'landing', component: () => import('./views/Landing.vue') },
  { path: '/connexion', component: () => import('./views/Login.vue') },
  { path: '/inscription', component: () => import('./views/Signup.vue') },
  { path: '/activation/:token', component: () => import('./views/Activate.vue') },
  { path: '/mot-de-passe-oublie', component: () => import('./views/ForgotPassword.vue') },
  { path: '/mot-de-passe/reinitialiser/:token', component: () => import('./views/ResetPassword.vue') },
  { path: '/coursier', component: () => import('./views/CourierHome.vue'), meta: { auth: true, courier: true } },
  { path: '/coursier/profil', component: () => import('./views/CourierProfile.vue'), meta: { auth: true, courier: true } },
  { path: '/coursier/course/:id', component: () => import('./views/Course.vue'), meta: { auth: true, courier: true } },
  { path: '/coursier/historique', component: () => import('./views/History.vue'), meta: { auth: true, courier: true } },
  { path: '/notifications', component: () => import('./views/Notifications.vue'), meta: { auth: true } },
  { path: '/compte', component: () => import('./views/Account.vue'), meta: { auth: true } },
  { path: '/exploitation', component: () => import('./views/staff/Staff.vue'), meta: { auth: true, staff: true } },
  { path: '/:pathMatch(.*)*', redirect: '/' },
]

const router = createRouter({ history: createWebHistory(), routes, scrollBehavior: () => ({ top: 0 }) })

router.beforeEach((to) => {
  if (to.meta.auth && !store.user) return { path: '/connexion', query: { next: to.fullPath } }
  if (to.meta.courier && !store.user?.courier) return store.user?.can_operate ? '/exploitation' : '/'
  if (to.meta.staff && !store.user?.can_operate) return '/'
  return true
})

export default router
