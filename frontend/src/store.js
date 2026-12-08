// État partagé : session (jeton, utilisateur), configuration, messages.
import { reactive } from 'vue'
import { api, setToken, token } from './api'

export const store = reactive({ user: null, ready: false, config: { communes: [], transports: {}, documents: {} }, toasts: [] })

export function toast(text, kind = 'ok') {
  const t = { id: Math.random(), text, kind }
  store.toasts.push(t)
  setTimeout(() => { store.toasts = store.toasts.filter((x) => x.id !== t.id) }, kind === 'ok' ? 3500 : 8000)
}

export async function loadConfig() {
  try { store.config = await api('/config') } catch { /* hors ligne */ }
}

export async function loadMe() {
  await loadConfig()
  if (token()) {
    try { store.user = await api('/me') } catch { store.user = null }
  }
  store.ready = true
}

export function signedIn(data) {
  setToken(data.token)
  store.user = data.user
}

export async function signOut() {
  try { await api('/auth/logout', { method: 'POST' }) } catch { /* déjà expiré */ }
  setToken('')
  store.user = null
}

// Page d'accueil selon le compte : exploitation, coursier (opérationnel ou profil à compléter).
export function homeFor(user) {
  if (!user) return '/'
  if (user.can_operate) return '/exploitation'
  if (user.courier) return user.state === 'active' ? '/coursier' : '/coursier/profil'
  return '/'
}
