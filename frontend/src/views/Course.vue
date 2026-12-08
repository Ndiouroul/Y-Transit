<template>
  <div v-if="s" style="max-width:720px">
    <div class="row"><router-link to="/coursier" class="small">← Mes courses</router-link></div>
    <div class="row" style="margin-top:.4rem"><h1 style="margin:0">Course {{ s.delivery_number }}</h1><div class="spacer" />
      <span class="tag brand">{{ s.delivery_status_label }}</span></div>
    <p class="small muted">Segment {{ s.sequence }} / {{ s.segments }} · {{ s.distance_km }} km · ≈ {{ s.duration_min }} min</p>

    <div class="grid2">
      <div class="card"><h3>📍 Retrait</h3><p><b>{{ s.origin.address }}</b></p>
        <p v-if="s.origin.contact_name" class="small">{{ s.origin.contact_name }} · <a :href="`tel:${s.origin.contact_phone}`">{{ s.origin.contact_phone }}</a></p>
        <p v-if="s.origin.instructions" class="small muted">{{ s.origin.instructions }}</p>
        <a v-if="s.origin.lat" class="small" target="_blank" rel="noopener" :href="maps(s.origin)">Itinéraire ↗</a></div>
      <div class="card"><h3>🏁 {{ s.last ? 'Destination' : 'Point de relais' }}</h3><p><b>{{ s.destination.address }}</b></p>
        <p v-if="s.destination.contact_name" class="small">{{ s.destination.contact_name }} · <a :href="`tel:${s.destination.contact_phone}`">{{ s.destination.contact_phone }}</a></p>
        <p v-if="s.destination.instructions" class="small muted">{{ s.destination.instructions }}</p>
        <p class="small">📦 {{ s.parcel.count || 1 }} × {{ s.parcel.weight_kg }} kg<span v-if="s.parcel.fragile"> · fragile</span></p>
        <p v-if="s.cod" class="small"><b>À encaisser : {{ money(s.cod) }}</b></p>
        <a v-if="s.destination.lat" class="small" target="_blank" rel="noopener" :href="maps(s.destination)">Itinéraire ↗</a></div>
    </div>

    <div class="card stack" style="margin-top:1rem">
      <h3 style="margin:0">Étape suivante</h3>
      <template v-if="s.status === 'assigned'">
        <button v-if="s.sequence === 1 && s.delivery_status !== 'PICKUP_PENDING'" class="btn ghost" :disabled="busy" @click="step('arrive_pickup')">📍 Je suis au point de retrait</button>
        <label>{{ s.sequence === 1 ? 'Code remis par l\'expéditeur' : 'Code de passation du coursier précédent' }}</label>
        <input v-model="code" inputmode="numeric" autocomplete="one-time-code" maxlength="8" />
        <button class="btn ok" :disabled="busy || !code" @click="step('pickup', { code })">📦 Confirmer la prise en charge</button>
      </template>
      <button v-else-if="s.status === 'in_transit' && s.delivery_status !== 'DELIVERY_PENDING'" class="btn" :disabled="busy" @click="step('arrive')">
        📍 {{ s.last ? 'Je suis à destination' : 'J\'ai déposé le colis au relais' }}</button>
      <template v-else-if="s.status === 'in_transit'">
        <label>Code communiqué par le destinataire</label><input v-model="code" inputmode="numeric" autocomplete="one-time-code" maxlength="8" />
        <label>Nom de la personne qui réceptionne</label><input v-model="recipient" maxlength="80" />
        <template v-if="s.cod"><label>Montant encaissé (F)</label><input v-model="cod" inputmode="decimal" /></template>
        <button class="btn ok" :disabled="busy || !code" @click="step('deliver', { code, recipient, cod_collected: s.cod ? cod : null })">🏁 Confirmer la livraison</button>
      </template>
      <div v-else-if="s.status === 'handover_pending'" class="alert">Colis au relais. Remettez ce code au coursier suivant :
        <b style="font-size:1.5rem;letter-spacing:.15em">{{ s.relay_code }}</b></div>
      <p v-else class="muted">Aucune action attendue ({{ s.status }}).</p>

      <details v-if="['assigned', 'in_transit'].includes(s.status)" style="margin-top:.6rem">
        <summary class="small muted" style="cursor:pointer">Signaler un échec (destinataire absent, adresse introuvable…)</summary>
        <div class="row" style="margin-top:.5rem"><input v-model="failReason" placeholder="Motif (5 caractères au moins)" style="flex:1" />
          <button class="btn danger small" :disabled="busy || failReason.length < 5" @click="fail">Signaler</button></div>
      </details>
      <p v-if="error" class="alert bad">{{ error }}</p>
    </div>
  </div>
  <p v-else class="muted">{{ error || 'Chargement…' }}</p>
</template>
<script setup>
import { onMounted, onUnmounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api, money, position } from '../api'
import { toast } from '../store'

const route = useRoute(), router = useRouter()
const id = route.params.id
const s = ref(null), busy = ref(false), error = ref(''), code = ref(''), recipient = ref(''), cod = ref(''), failReason = ref('')
let track = null
const maps = (p) => `https://www.google.com/maps/dir/?api=1&destination=${p.lat},${p.lng}`
async function load() {
  try { s.value = await api(`/courier/segments/${id}`); cod.value ||= s.value.cod || '' } catch (e) { error.value = e.message }
}
async function step(name, extra = {}) {
  busy.value = true; error.value = ''
  try {
    const pos = await position(5000)
    s.value = await api(`/courier/segments/${id}/${name}`, { method: 'POST', body: { ...extra, ...(pos || {}) } })
    code.value = ''
    if (name === 'pickup') toast('Colis pris en charge.')
    if (name === 'deliver') { toast('Livraison confirmée. Merci !'); router.push('/coursier') }
  } catch (e) { error.value = e.message } finally { busy.value = false }
}
async function fail() {
  if (!window.confirm('Confirmer l\'échec de la course ?')) return
  busy.value = true
  try { await api(`/courier/segments/${id}/fail`, { method: 'POST', body: { reason: failReason.value } }); toast('Échec signalé : l\'exploitation et le partenaire sont informés.', 'warn'); router.push('/coursier') } catch (e) { error.value = e.message } finally { busy.value = false }
}
onMounted(async () => {
  await load()
  // Suivi en direct pendant la course : position toutes les 30 s.
  track = setInterval(async () => { const p = await position(); if (p) api('/courier/position', { method: 'POST', body: p }).catch(() => {}) }, 30000)
})
onUnmounted(() => clearInterval(track))
</script>
<style scoped>
.grid2 { display: grid; gap: 1rem; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); }
.grid2 h3 { margin: 0 0 .4rem; } .grid2 p { margin: .2rem 0; }
</style>
