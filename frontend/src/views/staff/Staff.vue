<template>
  <div>
    <h1>Exploitation</h1>
    <div class="tabs">
      <button :class="{ on: tab === 'verify' }" @click="tab = 'verify'">Liste d'attente <b v-if="wl.couriers.length" class="pill">{{ wl.couriers.length }}</b></button>
      <button :class="{ on: tab === 'communes' }" @click="tab = 'communes'">Recrutement par commune</button>
      <button :class="{ on: tab === 'tests' }" @click="tab = 'tests'">Livraisons d'essai</button>
    </div>

    <div v-if="tab === 'verify'">
      <p class="muted small">Inscriptions complètes mais pas encore actives : elles ne reçoivent aucune offre. Quand une zone a des
        livraisons, activez d'abord <b>la première inscrite</b> de la commune (puis du département, puis de la région).</p>

      <h2 style="margin-bottom:.4rem">Zones</h2>
      <div class="table-wrap"><table>
        <thead><tr><th>Commune</th><th>Livraisons sans coursier</th><th>Coursiers actifs</th><th>En attente</th><th></th></tr></thead>
        <tbody>
          <tr v-for="z in wl.zones" :key="z.commune.id" :class="{ need: z.unserved && !z.active }">
            <td><b>{{ z.commune.name }}</b><div class="small muted">{{ z.department.name }} · {{ z.region.name }}</div></td>
            <td><span :class="z.unserved ? 'tag warn' : 'muted'">{{ z.unserved }}</span></td>
            <td>{{ z.active }} / {{ z.density_limit }}</td><td>{{ z.waiting }}</td>
            <td class="right"><button class="btn ghost small" @click="pickZone(z)">Voir la file</button></td></tr>
          <tr v-if="!wl.zones.length"><td colspan="5" class="muted">Aucune inscription en attente ni livraison sans coursier.</td></tr>
        </tbody></table></div>

      <h2 style="margin-bottom:.4rem">File d'attente <span class="small muted">— du plus ancien inscrit au plus récent</span></h2>
      <div class="row" style="gap:.5rem">
        <select v-model="zf.region" style="max-width:200px" @change="zf.department = ''; zf.commune = ''; loadWaitlist()">
          <option value="">Toutes les régions</option><option v-for="r in wl.regions" :key="r.id" :value="r.id">{{ r.name }}</option></select>
        <select v-model="zf.department" style="max-width:200px" :disabled="!zf.region" @change="zf.commune = ''; loadWaitlist()">
          <option value="">Tous les départements</option><option v-for="d in zDeps" :key="d.id" :value="d.id">{{ d.name }}</option></select>
        <select v-model="zf.commune" style="max-width:200px" :disabled="!zf.department" @change="loadWaitlist()">
          <option value="">Toutes les communes</option><option v-for="c in zComs" :key="c.id" :value="c.id">{{ c.name }}</option></select>
      </div>
      <div class="table-wrap" style="margin-top:.6rem"><table>
        <thead><tr><th>Rang</th><th>Coursier</th><th>Zone</th><th>Inscrit le</th><th>Dossier</th><th></th></tr></thead>
        <tbody>
          <tr v-for="c in wl.couriers" :key="c.id">
            <td><b>{{ c.rank_in_commune }}</b><div class="small muted">dans la commune</div></td>
            <td><b>{{ c.name }}</b><div class="small muted">{{ c.pseudo }} · {{ c.phone }}</div></td>
            <td>{{ c.commune.name }}<div class="small muted">{{ c.department }} · {{ c.region }}</div></td>
            <td class="small">{{ when(c.joined_at) }}</td>
            <td><span v-if="c.complete" class="tag ok">Complet</span><span v-else class="tag warn">Manque : {{ c.missing_documents.join(', ') || 'activation' }}</span></td>
            <td class="right"><button class="btn small" @click="open(c)">Examiner</button></td></tr>
          <tr v-if="!wl.couriers.length"><td colspan="6" class="muted">Personne en attente dans cette zone.</td></tr>
        </tbody></table></div>
    </div>

    <div v-if="tab === 'communes'">
      <p class="muted small">L'inscription est possible partout (liste d'attente). « Ouvert » marque les communes où l'on recrute activement.</p>
      <input v-model="q" placeholder="Rechercher une commune…" style="max-width:320px" />
      <div class="table-wrap" style="margin-top:.6rem"><table>
        <thead><tr><th>Commune</th><th>Coursiers actifs</th><th>Recrutement</th></tr></thead>
        <tbody><tr v-for="c in shownCommunes" :key="c.id"><td>{{ c.name }} <span class="small muted">{{ c.code }}</span></td>
          <td>{{ c.active_couriers }} / {{ c.density_limit }}</td>
          <td><label class="check" style="margin:0"><input type="checkbox" :checked="c.recruitment_open" @change="toggle(c, $event.target.checked)" /> {{ c.recruitment_open ? 'Ouvert' : 'Fermé' }}</label></td></tr></tbody>
      </table></div>
    </div>

    <div v-if="tab === 'tests'">
      <div class="card stack" style="max-width:560px">
        <p class="small muted" style="margin:0">Crée une vraie demande (même circuit qu'un partenaire) au centre de la commune : elle est proposée aux coursiers disponibles de la commune.</p>
        <label>Commune</label>
        <select v-model="t.commune_id"><option value="" disabled>Choisir…</option><option v-for="c in communes" :key="c.id" :value="c.id">{{ c.name }}</option></select>
        <div class="row">
          <div style="flex:1;min-width:180px"><label>Adresse de retrait</label><input v-model="t.pickup_address" placeholder="Centre (par défaut)" /></div>
          <div style="flex:1;min-width:180px"><label>Adresse de livraison</label><input v-model="t.dropoff_address" placeholder="Quartier (par défaut)" /></div>
        </div>
        <label>Poids (kg)</label><input v-model="t.weight_kg" type="number" min="0.1" step="0.1" style="max-width:120px" />
        <label>Valeur déclarée (F CFA)</label><input v-model="t.declared_value" type="number" min="0" step="500" style="max-width:160px" />
        <p class="small muted" style="margin:.2rem 0 0">Au-delà de 5 000 F, seuls les coursiers aux papiers vérifiés reçoivent l'offre.</p>
        <button class="btn" :disabled="busy || !t.commune_id" @click="testDelivery">Créer la livraison d'essai</button>
      </div>
      <h3 style="margin-top:1.4rem">Dernières livraisons</h3>
      <div class="table-wrap"><table>
        <thead><tr><th>N°</th><th>État</th><th>Trajet</th><th>Codes (essais)</th><th>Créée</th></tr></thead>
        <tbody><tr v-for="d in deliveries" :key="d.id"><td>{{ d.number }}</td><td><span class="tag brand">{{ d.status_label }}</span></td>
          <td class="small">{{ d.pickup }} → {{ d.dropoff }}</td>
          <td class="small"><template v-if="d.pickup_code">retrait <b>{{ d.pickup_code }}</b> · livraison <b>{{ d.delivery_code }}</b></template></td>
          <td class="small">{{ when(d.created_at) }}</td></tr></tbody></table></div>
    </div>

    <Modal v-if="cur" :title="cur.name" @close="cur = null">
      <p class="small muted" style="margin-top:0">{{ cur.number }} · {{ cur.commune.name }} · {{ cur.transport_label }} ({{ cur.max_load_kg }} kg) · {{ cur.phone }} · {{ cur.email }}</p>
      <div class="docs">
        <div v-for="(label, k) in cur.document_labels" :key="k" class="doc">
          <b class="small">{{ label }}</b>
          <a v-if="cur.document_urls[k]" :href="media(cur.document_urls[k])" target="_blank" rel="noopener">
            <img v-if="!/\.pdf(\?|$)/i.test(cur.document_urls[k].split('?')[0])" :src="media(cur.document_urls[k])" alt="" />
            <span v-else>📄 Ouvrir le PDF</span></a>
          <span v-else class="small muted">Non envoyée</span>
        </div>
      </div>
      <p v-if="cur.ai_review?.result?.summary" class="alert small">Analyse IA (aide, pas une décision) : {{ cur.ai_review.result.summary }}</p>
      <label>Note (obligatoire en cas de refus, compte ou papiers)</label><textarea v-model="note" />
      <div class="row" style="gap:.6rem;margin-top:.8rem">
        <button class="btn ok" :disabled="busy || cur.missing_documents.length" @click="verify('verified')">✔ Activer le compte</button>
        <button class="btn danger" :disabled="busy" @click="verify('rejected')">✖ Refuser</button>
      </div>
      <p v-if="cur.missing_documents.length" class="small muted">Activation possible dès que la photo de profil est envoyée.</p>
      <p v-else class="small muted">Une fois activé, le coursier peut passer « disponible » et recevoir les offres de sa commune
        (petites livraisons tant que ses papiers ne sont pas vérifiés).</p>

      <h3 style="margin:1rem 0 .3rem">Papiers <span class="tag" :class="PL[cur.papers.level][1]">{{ PL[cur.papers.level][0] }}</span></h3>
      <p class="small muted" style="margin:0">Requis pour les livraisons de plus grande valeur : {{ cur.papers.required.join(', ') }}.
        <template v-if="cur.papers.missing.length">Manque : {{ cur.papers.missing.join(', ') }}.</template></p>
      <div v-if="cur.papers.level === 'submitted' || cur.papers.level === 'verified'" class="row" style="gap:.6rem;margin-top:.5rem">
        <button v-if="cur.papers.level === 'submitted'" class="btn ok small" :disabled="busy" @click="papers('verified')">✔ Valider les papiers</button>
        <button class="btn danger small" :disabled="busy" @click="papers('rejected')">✖ Papiers à reprendre</button>
      </div>

      <template v-if="cur.experiences.length || cur.trainings.length">
        <h3 style="margin:1rem 0 .3rem">Expériences et formations</h3>
        <div v-for="x in cur.experiences" :key="x.id" class="small">💼 <b>{{ x.title }}</b> — {{ x.self_employed ? 'à son compte' : x.organization }}<template v-if="x.domain"> · {{ x.domain }}</template> ({{ x.start_year }}–{{ x.end_year || 'en cours' }})</div>
        <div v-for="x in cur.trainings" :key="x.id" class="small">🎓 <b>{{ x.title }}</b> — {{ x.school }}<template v-if="x.domain"> · {{ x.domain }}</template> ({{ x.year }})</div>
      </template>
    </Modal>
  </div>
</template>
<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { api, media, when } from '../../api'
import { toast } from '../../store'
import Modal from '../../components/Modal.vue'

const tab = ref('verify'), wl = ref({ zones: [], couriers: [], regions: [] }), zf = reactive({ region: '', department: '', commune: '' }), communes = ref([]), deliveries = ref([]), cur = ref(null), note = ref(''), busy = ref(false), q = ref('')
const t = reactive({ commune_id: '', pickup_address: '', dropoff_address: '', weight_kg: 2, declared_value: 3000 })
const shownCommunes = computed(() => communes.value.filter((c) => !q.value || c.name.toLowerCase().includes(q.value.toLowerCase())))
const zDeps = computed(() => wl.value.regions.find((r) => r.id === zf.region)?.departments || [])
const zComs = computed(() => zDeps.value.find((d) => d.id === zf.department)?.communes || [])
async function loadWaitlist() {
  try { wl.value = await api(`/staff/waitlist?${new URLSearchParams(zf)}`) } catch (e) { toast(e.message, 'bad') }
}
function pickZone(z) { Object.assign(zf, { region: z.region.id, department: z.department.id, commune: z.commune.id }); loadWaitlist() }
async function load() {
  const [c, d] = await Promise.all([api('/staff/communes'), api('/staff/deliveries'), loadWaitlist()])
  communes.value = c; deliveries.value = d
  if (!t.commune_id) t.commune_id = c.find((x) => x.recruitment_open)?.id || ''
}
async function open(c) { note.value = ''; cur.value = await api(`/staff/couriers/${c.id}`) }
async function verify(decision) {
  busy.value = true
  try {
    await api(`/staff/couriers/${cur.value.id}/verify`, { method: 'POST', body: { decision, note: note.value } })
    toast(decision === 'verified' ? 'Compte activé : le coursier est prévenu.' : 'Profil refusé : le coursier est prévenu.')
    cur.value = null; await load()
  } catch (e) { toast(e.message, 'bad') } finally { busy.value = false }
}
const PL = { photo: ['Photo seule', 'warn'], submitted: ['À vérifier', 'warn'], verified: ['Vérifiés', 'ok'] }
async function papers(decision) {
  busy.value = true
  try {
    cur.value = { ...cur.value, ...(await api(`/staff/couriers/${cur.value.id}/papers`, { method: 'POST', body: { decision, note: note.value } })) }
    toast(decision === 'verified' ? 'Papiers validés : livraisons de plus grande valeur ouvertes.' : 'Papiers refusés : le coursier est prévenu.')
  } catch (e) { toast(e.message, 'bad') } finally { busy.value = false }
}
async function toggle(c, open) {
  try { Object.assign(c, await api(`/staff/communes/${c.id}/recruitment`, { method: 'POST', body: { open } })) } catch (e) { toast(e.message, 'bad') }
}
async function testDelivery() {
  busy.value = true
  try {
    const d = await api('/staff/test-delivery', { method: 'POST', body: t })
    toast(d.failure_reason ? `Demande refusée : ${d.failure_reason}` : `${d.number} créée : en attente d'un coursier.`, d.failure_reason ? 'bad' : 'ok')
    deliveries.value = await api('/staff/deliveries')
  } catch (e) { toast(e.message, 'bad') } finally { busy.value = false }
}
onMounted(load)
</script>
<style scoped>
.need td { background: #fff7e6; }
.docs { display: grid; gap: .7rem; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); margin: .6rem 0; }
.doc { border: 1px solid var(--line); border-radius: 12px; padding: .5rem; display: flex; flex-direction: column; gap: .3rem; }
.doc img { width: 100%; height: 110px; object-fit: cover; border-radius: 8px; }
</style>
