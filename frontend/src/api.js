// Client de l'API de l'application Y-Transit (/api/app). Toute la logique métier est côté serveur : ici, on
// affiche et on envoie. Web : même origine (nginx relaie /api). Mobile : VITE_API_BASE = https://api.…
export const API_BASE = (import.meta.env.VITE_API_BASE || '').replace(/\/$/, '')
const KEY = 'yt_token'

export class ApiError extends Error {
  constructor(status, message, code) {
    super(message)
    this.status = status
    this.code = code
  }
}

export const token = () => localStorage.getItem(KEY) || ''
export const setToken = (t) => (t ? localStorage.setItem(KEY, t) : localStorage.removeItem(KEY))

export async function api(path, { method = 'GET', body, files } = {}) {
  const h = { Accept: 'application/json' }
  const t = token()
  if (t) h.Authorization = `Bearer ${t}`
  let payload
  if (files) {
    payload = new FormData()
    for (const [k, v] of Object.entries(body || {})) {
      if (Array.isArray(v)) v.forEach((x) => payload.append(k, x))
      else if (v !== undefined && v !== null) payload.append(k, v)
    }
    for (const [k, f] of Object.entries(files)) if (f) payload.append(k, f)
  } else if (body !== undefined) {
    h['Content-Type'] = 'application/json'
    payload = JSON.stringify(body)
  }
  let resp
  try {
    resp = await fetch(`${API_BASE}/api/app${path}`, { method, headers: h, body: payload })
  } catch {
    throw new ApiError(0, 'Connexion impossible : vérifiez votre réseau.', 'network')
  }
  let data = null
  try { data = await resp.json() } catch { /* réponse vide */ }
  if (!resp.ok || (data && data.success === false)) {
    if (resp.status === 401 && t) setToken('')
    throw new ApiError(resp.status, data?.message || `Erreur ${resp.status}`, data?.code)
  }
  return data ? data.data : null
}

export const media = (url) => (url && API_BASE && url.startsWith('/media/') ? API_BASE + url : url)

export const money = (v) => (v === null || v === undefined || v === '' ? '' :
  `${Number(v).toLocaleString('fr-FR', { maximumFractionDigits: 0 })} F`)

// Heure du Sénégal, sur 24 h (pas de AM/PM).
export const when = (iso) => (iso ? new Date(iso.endsWith('Z') || iso.includes('+') ? iso : iso + 'Z').toLocaleString('fr-FR', {
  day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', hourCycle: 'h23', timeZone: 'Africa/Dakar' }) : '')

// Position du téléphone (GPS) : jamais bloquante, null si refusée ou indisponible.
export function position(timeout = 8000) {
  return new Promise((resolve) => {
    if (!navigator.geolocation || !window.isSecureContext) return resolve(null)
    navigator.geolocation.getCurrentPosition((p) => resolve({ lat: +p.coords.latitude.toFixed(6), lng: +p.coords.longitude.toFixed(6) }),
      () => resolve(null), { enableHighAccuracy: true, timeout, maximumAge: 30000 })
  })
}
