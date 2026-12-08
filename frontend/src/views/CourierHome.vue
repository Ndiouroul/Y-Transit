<template>
  <div v-if="c" style="max-width:760px">
    <div class="row"><h1 style="margin:0">Bonjour {{ store.user.first_name || store.user.pseudo }}</h1><div class="spacer" />
      <span class="tag" :class="TONE[c.status]">{{ c.status_label }}</span></div>

    <!-- Profil pas encore opérationnel : ce qui manque, et où le compléter. -->
    <div v-if="!operational" class="alert warn" style="margin-top:1rem">
      <b>{{ c.verification_status === 'rejected' ? 'Profil non retenu' : "Inscription en liste d'attente" }}</b>
      <template v-if="c.verification_status === 'pending'">
        <p style="margin:.3rem 0">Votre compte n'est pas encore actif : vous ne recevez pas d'offres. Les comptes sont activés
          <b>dans l'ordre des inscriptions</b>, dès que votre commune ({{ c.commune.name }}) a des livraisons. Vous serez prévenu ici et par email.</p>
        <p v-if="c.queue_position" class="queue">Votre rang à {{ c.commune.name }} : <b>{{ c.queue_position === 1 ? '1er' : c.queue_position + 'e' }}</b></p>
        <p v-if="c.missing_documents.length" style="margin:.3rem 0">Pour être activé, complétez votre dossier. Pièces à envoyer : {{ c.missing_documents.join(', ') }}.</p>
        <p v-else style="margin:.3rem 0">✓ Votre dossier est complet.</p>
      </template>
      <p v-else style="margin:.3rem 0">{{ c.verification_note }}</p>
      <router-link to="/coursier/profil" class="btn small">{{ c.missing_documents.length ? 'Compléter mon dossier' : 'Voir mon profil' }}</router-link>
    </div>

    <template v-else>
      <p v-if="c.papers && c.papers.level !== 'verified'" class="alert small" style="margin-top:1rem">
        Niveau photo : vous recevez les petites livraisons<template v-if="c.papers.max_value"> (jusqu'à {{ Number(c.papers.max_value).toLocaleString('fr-FR') }} F)</template>.
        {{ c.papers.level === 'submitted' ? "Vos papiers sont en cours de vérification." : 'Envoyez vos papiers pour les livraisons plus importantes.' }}
        <router-link v-if="c.papers.level === 'photo'" to="/coursier/profil">Mettre à jour mon profil</router-link></p>
      <!-- Offre en cours : compte à rebours, accepter ou refuser. -->
      <div v-if="offer" class="card offer">
        <div class="row"><b>📦 Nouvelle offre · {{ offer.number }}</b><div class="spacer" />
          <span class="countdown" :class="{ low: left <= 10 }">{{ left }} s</span></div>
        <div class="trip">
          <div><span class="dot a" /> <div><small>Retrait</small><b>{{ offer.origin }}</b></div></div>
          <div><span class="dot b" /> <div><small>{{ offer.relay ? 'Point de relais' : 'Livraison' }}</small><b>{{ offer.destination }}</b></div></div>
        </div>
        <div class="chips">
          <span>📏 {{ offer.distance_km }} km</span><span>⏱️ ≈ {{ offer.duration_min }} min</span>
          <span v-if="offer.weight_kg">⚖️ {{ offer.weight_kg }} kg</span><span v-if="offer.fragile">⚠️ Fragile</span>
          <span v-if="offer.cod">💵 À encaisser {{ money(offer.cod) }}</span><span v-if="offer.type">{{ offer.type }}</span>
        </div>
        <p class="small muted" style="margin:.4rem 0 0">Offre comptée sur : {{ offer.source || 'quota du mois' }}.</p>
        <div class="row" style="gap:.6rem;margin-top:.9rem">
          <button class="btn ok" style="flex:1" :disabled="busy" @click="accept">✔ Accepter</button>
          <button class="btn ghost" style="flex:1" :disabled="busy" @click="rejecting = true">✖ Refuser</button>
        </div>
        <div v-if="rejecting" style="margin-top:.7rem">
          <label>Motif (facultatif)</label>
          <select v-model="reason"><option value="">Sans motif</option><option>Trop loin</option><option>Colis trop lourd</option><option>Je termine bientôt</option><option>Autre</option></select>
          <button class="btn danger small" style="margin-top:.5rem" :disabled="busy" @click="reject">Confirmer le refus</button>
        </div>
      </div>

      <!-- Disponibilité : seul choix du coursier (hors offre et course en cours). -->
      <div v-else class="card status-card" :class="c.status === 'AVAILABLE' ? 'on' : ''">
        <div>
          <b>{{ c.status === 'AVAILABLE' ? 'Vous êtes disponible' : c.status_label }}</b>
          <p class="small muted" style="margin:.2rem 0 0">{{ HINT[c.status] || '' }}</p>
          <p v-if="message" class="small" style="color:var(--warn);margin:.3rem 0 0">{{ message }}</p>
        </div>
        <button v-if="c.status === 'AVAILABLE'" class="btn ghost" :disabled="busy" @click="declare('unavailable')">Me mettre indisponible</button>
        <button v-else-if="['UNAVAILABLE', 'QUOTA_EXHAUSTED'].includes(c.status)" class="btn" :disabled="busy" @click="declare('available')">Je suis disponible</button>
      </div>

      <div v-if="c.sanction" class="alert bad" style="margin-top:1rem">Sanction en cours ({{ c.sanction.type }}) : {{ c.sanction.reason }}</div>

      <h2 style="margin-top:1.6rem">Courses en cours</h2>
      <p v-if="!c.active_segments.length" class="muted">Aucune course en cours.</p>
      <router-link v-for="s in c.active_segments" :key="s.id" :to="`/coursier/course/${s.id}`" class="card seg">
        <div class="row"><b>{{ s.delivery_number }}</b><span class="tag brand">{{ s.delivery_status_label }}</span><div class="spacer" /><span class="small muted">{{ s.distance_km }} km</span></div>
        <div class="small">📍 {{ s.origin.address }} → 🏁 {{ s.destination.address }}</div>
      </router-link>

      <h2 style="margin-top:1.6rem">Mon quota</h2>
      <div v-if="c.quota" class="kpis">
        <div class="kpi"><small>Package</small><b>{{ c.quota.package || '—' }}</b></div>
        <div class="kpi"><small>Offres restantes ce mois</small><b>{{ c.quota.monthly_remaining }} / {{ c.quota.quota }}</b></div>
        <div class="kpi"><small>Compensations</small><b>{{ c.quota.compensation }}</b></div>
        <div class="kpi"><small>Direct Offers</small><b>{{ c.quota.direct_offers }}</b></div>
      </div>
    </template>
  </div>
  <p v-else class="muted">Chargement…</p>
</template>

<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { api, money, position } from '../api'
import { store, toast } from '../store'

const TONE = { AVAILABLE: 'ok', OFFER_PENDING: 'brand', ON_DELIVERY: 'brand', UNAVAILABLE: '', QUOTA_EXHAUSTED: 'warn', SUSPENDED: 'bad', INACTIVE: 'warn' }
const HINT = { UNAVAILABLE: 'Passez « disponible » pour recevoir des offres.', AVAILABLE: 'Gardez cette page ouverte : les offres s\'affichent ici.',
  QUOTA_EXHAUSTED: 'Quota du mois épuisé : vous recevrez de nouvelles offres au prochain cycle ou avec un package supérieur.',
  ON_DELIVERY: 'Terminez votre course en cours.', SUSPENDED: 'Compte suspendu par l\'exploitation.' }
const router = useRouter()
const c = ref(null), offer = ref(null), left = ref(0), busy = ref(false), rejecting = ref(false), reason = ref(''), message = ref('')
const operational = computed(() => c.value && c.value.account_state === 'active' && c.value.verification_status === 'verified')
let poll = null, tick = null, lastPos = 0

async function load() { c.value = await api('/courier') }

// Toutes les 4 s : l'offre (son affichage vaut présentation) ; position envoyée au plus toutes les 60 s.
async function check() {
  if (!operational.value || busy.value || document.visibilityState !== 'visible') return
  try {
    const r = await api('/courier/offer')
    message.value = r.message || ''
    if (r.offer && r.offer.id !== offer.value?.id) { rejecting.value = false; reason.value = ''; navigator.vibrate?.([200, 100, 200]) }
    offer.value = r.offer
    if (r.offer) left.value = r.offer.seconds_left
    if (c.value.status !== r.status) await load()
    if (c.value.status === 'AVAILABLE' && Date.now() - lastPos > 60000) {
      lastPos = Date.now()
      const p = await position()
      if (p) api('/courier/position', { method: 'POST', body: p }).catch(() => {})
    }
  } catch { /* nouvel essai au prochain tour */ }
}
async function declare(wanted) {
  busy.value = true
  try { c.value = { ...c.value, ...(await api('/courier/status', { method: 'POST', body: { wanted } })) } } catch (e) { toast(e.message, 'bad') } finally { busy.value = false }
}
async function accept() {
  busy.value = true
  try {
    const r = await api(`/courier/offers/${offer.value.id}/accept`, { method: 'POST' })
    toast('Course acceptée : rendez-vous au point de retrait.')
    router.push(`/coursier/course/${r.segment_id}`)
  } catch (e) { toast(e.message, 'bad'); offer.value = null; await load() } finally { busy.value = false }
}
async function reject() {
  busy.value = true
  try { await api(`/courier/offers/${offer.value.id}/reject`, { method: 'POST', body: { reason: reason.value } }); toast('Offre refusée.') } catch (e) { toast(e.message, 'bad') }
  offer.value = null; rejecting.value = false; busy.value = false
  await load()
}
onMounted(async () => {
  await load(); await check()
  poll = setInterval(check, 4000)
  tick = setInterval(() => { if (offer.value && left.value > 0) left.value-- ; if (offer.value && left.value === 0) { offer.value = null; load() } }, 1000)
})
onUnmounted(() => { clearInterval(poll); clearInterval(tick) })
</script>

<style scoped>
.queue { margin: .4rem 0; font-size: 1.05rem; }
.offer { border: 2px solid var(--brand); box-shadow: var(--shadow-lg); margin-top: 1rem; animation: pop .25s ease-out; }
@keyframes pop { from { transform: scale(.97); opacity: .4; } to { transform: none; opacity: 1; } }
.countdown { font-weight: 800; font-size: 1.2rem; color: var(--brand); background: var(--brand-soft); padding: .2rem .7rem; border-radius: 999px; }
.countdown.low { color: #fff; background: var(--bad); }
.trip { display: grid; gap: .7rem; margin: .9rem 0 .6rem; }
.trip > div { display: flex; gap: .7rem; align-items: flex-start; }
.trip small { display: block; color: var(--muted); font-size: .75rem; }
.dot { width: 12px; height: 12px; border-radius: 50%; margin-top: .35rem; flex: none; }
.dot.a { background: var(--brand); } .dot.b { background: var(--ok); }
.chips { display: flex; flex-wrap: wrap; gap: .4rem; }
.chips span { background: #f1f5fb; border-radius: 999px; padding: .25rem .7rem; font-size: .85rem; font-weight: 600; }
.status-card { margin-top: 1rem; display: flex; align-items: center; gap: 1rem; flex-wrap: wrap; justify-content: space-between; }
.status-card.on { border-color: #bbf7d0; background: #f0fdf4; }
.seg { display: block; color: inherit; margin-bottom: .6rem; }
.kpis { display: grid; gap: .8rem; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); }
.kpi { background: #fff; border: 1px solid var(--line); border-radius: 14px; padding: .8rem 1rem; }
.kpi small { color: var(--muted); display: block; } .kpi b { font-size: 1.2rem; color: var(--navy); }
</style>
