<template>
  <div v-if="c" style="max-width:680px">
    <h1>Mon profil coursier</h1>
    <div class="row" style="gap:.4rem;margin-top:-.4rem">
      <span class="tag">{{ c.number }}</span><span class="tag">{{ c.commune.name }}</span>
      <span class="tag" :class="VS[c.verification_status][1]">{{ VS[c.verification_status][0] }}</span>
    </div>
    <p v-if="c.verification_status === 'rejected' && c.verification_note" class="alert bad">Motif : {{ c.verification_note }}</p>

    <div class="card stack" style="margin-top:1rem">
      <div class="row">
        <div style="flex:1;min-width:160px"><label>Téléphone</label><input v-model="f.phone" inputmode="tel" /></div>
        <div style="flex:1;min-width:160px"><label>Moyen de transport</label>
          <select v-model="f.transport_type"><option v-for="(l, k) in store.config.transports" :key="k" :value="k">{{ l }}</option></select></div>
        <div style="width:130px"><label>Charge max (kg)</label><input v-model="f.max_load_kg" type="number" min="1" /></div>
      </div>
      <template v-if="c.available_sectors.length">
        <label>Secteurs où vous préférez livrer</label>
        <div class="row" style="gap:.4rem;flex-wrap:wrap">
          <label v-for="s in c.available_sectors" :key="s.id" class="check" style="margin:0"><input v-model="f.sectors" type="checkbox" :value="s.id" /> {{ s.name }}</label>
        </div>
      </template>
      <label>Présentation (facultatif, visible des clients)</label><textarea v-model="f.public_bio" maxlength="280" />

      <h3 style="margin:1rem 0 .2rem">Photo de profil et papiers</h3>
      <div class="level" :class="c.papers.level">
        <b>{{ LEVEL[c.papers.level][0] }}</b>
        <span>{{ LEVEL[c.papers.level][1] }}</span>
        <span v-if="c.papers.level !== 'verified'" class="small">Pour les livraisons plus importantes, envoyez : {{ c.papers.required.join(', ') }}<template v-if="c.papers.missing.length"> (manque : {{ c.papers.missing.join(', ') }})</template>.</span>
        <span v-if="c.papers.note && c.papers.level !== 'verified'" class="small">Remarque de l'exploitation : {{ c.papers.note }}</span>
      </div>
      <p class="small muted" style="margin:.4rem 0 0">Photo ou PDF, 6 Mo au plus. Seule la photo de profil est obligatoire.</p>
      <div class="docs">
        <label v-for="[k, label] in docList" :key="k" class="doc" :class="{ have: c.documents[k] || files[k], need: k === 'photo' }">
          <input type="file" accept="image/*,application/pdf" :capture="k === 'photo' ? 'user' : 'environment'" @change="files[k] = $event.target.files[0]" />
          <span class="ico">{{ files[k] ? '🆕' : c.documents[k] ? '✅' : k === 'photo' ? '🤳' : '➕' }}</span>
          <b>{{ label }}</b>
          <small>{{ files[k] ? files[k].name : c.documents[k] ? 'Envoyée · toucher pour remplacer' : k === 'photo' ? 'Obligatoire' : paperNeeded(k) ? 'Pour les grosses livraisons' : 'Facultatif' }}</small>
        </label>
      </div>
      <p v-if="error" class="alert bad">{{ error }}</p>
      <button class="btn" :disabled="busy" @click="save">{{ busy ? 'Envoi…' : 'Enregistrer mon profil' }}</button>
    </div>

    <!-- Expériences et formations : enrichissent le profil (certains partenaires demandent des coursiers qualifiés). -->
    <div v-for="sec in SECTIONS" :key="sec.kind" class="card stack" style="margin-top:1rem">
      <div class="row"><h3 style="margin:0">{{ sec.title }}</h3><div class="spacer" />
        <button v-if="!edit || edit.kind !== sec.kind" class="btn ghost small" @click="startEdit(sec.kind)">+ Ajouter</button></div>
      <p v-if="!c[sec.kind].length && !(edit && edit.kind === sec.kind)" class="small muted" style="margin:0">{{ sec.empty }}</p>
      <div v-for="x in c[sec.kind]" :key="x.id" class="entry">
        <template v-if="sec.kind === 'experiences'">
          <b>{{ x.title }}</b>
          <span>{{ x.self_employed ? 'À mon compte' : x.organization }}<template v-if="x.domain"> · {{ x.domain }}</template></span>
          <span class="small muted">{{ x.start_year }} – {{ x.end_year || "aujourd'hui" }} · {{ years(x) }}</span>
        </template>
        <template v-else>
          <b>{{ x.title }}</b>
          <span>{{ x.school }}<template v-if="x.domain"> · {{ x.domain }}</template></span>
          <span class="small muted">{{ x.year }}</span>
        </template>
        <p v-if="x.description" class="small" style="margin:.2rem 0 0">{{ x.description }}</p>
        <div class="row small" style="gap:.4rem;margin-top:.3rem">
          <button class="btn ghost small" @click="startEdit(sec.kind, x)">Modifier</button>
          <button class="btn ghost small" @click="remove(sec.kind, x)">Supprimer</button></div>
      </div>

      <div v-if="edit && edit.kind === sec.kind" class="entry-form">
        <template v-if="sec.kind === 'experiences'">
          <label>Poste ou activité</label><input v-model="edit.data.title" placeholder="ex. Livreur, Chauffeur, Commerçant" maxlength="120" />
          <label class="check"><input v-model="edit.data.self_employed" type="checkbox" /> J'ai travaillé à mon compte</label>
          <template v-if="!edit.data.self_employed"><label>Entreprise</label><input v-model="edit.data.organization" placeholder="Nom de l'entreprise" maxlength="120" /></template>
          <label>Domaine</label><input v-model="edit.data.domain" placeholder="ex. Livraison, Restauration, Transport" maxlength="120" />
          <div class="row">
            <div style="flex:1"><label>Début (année)</label><input v-model="edit.data.start_year" type="number" :min="1950" :max="thisYear" /></div>
            <div style="flex:1"><label>Fin (vide si en cours)</label><input v-model="edit.data.end_year" type="number" :min="1950" :max="thisYear" /></div>
          </div>
        </template>
        <template v-else>
          <label>Formation ou diplôme</label><input v-model="edit.data.title" placeholder="ex. CAP Logistique, Permis de conduire, BTS" maxlength="120" />
          <label>École ou université</label><input v-model="edit.data.school" placeholder="ex. Université Cheikh Anta Diop" maxlength="120" />
          <label>Domaine</label><input v-model="edit.data.domain" placeholder="ex. Logistique, Gestion" maxlength="120" />
          <label>Année</label><input v-model="edit.data.year" type="number" :min="1950" :max="thisYear" />
        </template>
        <label>Détails (facultatif)</label><textarea v-model="edit.data.description" maxlength="500" />
        <p v-if="edit.error" class="alert bad small">{{ edit.error }}</p>
        <div class="row" style="gap:.5rem"><button class="btn small" :disabled="busy" @click="saveEntry">Enregistrer</button>
          <button class="btn ghost small" @click="edit = null">Annuler</button></div>
      </div>
    </div>
  </div>
  <p v-else class="muted">Chargement…</p>
</template>
<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { api } from '../api'
import { store, toast } from '../store'

const VS = { pending: ["Liste d'attente", 'warn'], verified: ['Actif', 'ok'], rejected: ['Non retenu', 'bad'] }
const c = ref(null), busy = ref(false), error = ref('')
const f = reactive({ phone: '', transport_type: 'moto', max_load_kg: '', public_bio: '', sectors: [] })
const files = reactive({})
const needsLicense = computed(() => ['moto', 'car', 'van'].includes(f.transport_type))
const ORDER = ['photo', 'id_card', 'license', 'vehicle']
const docList = computed(() => Object.entries(store.config.documents || {}).sort((a, b) => ORDER.indexOf(a[0]) - ORDER.indexOf(b[0])))
const paperNeeded = (k) => k === 'id_card' || (needsLicense.value && ['license', 'vehicle'].includes(k))
const money = (v) => `${Number(v).toLocaleString('fr-FR')} F`
const LEVEL = computed(() => ({
  photo: ['Niveau photo', c.value?.papers.max_value ? `Petites livraisons uniquement (jusqu'à ${money(c.value.papers.max_value)}).` : 'Petites livraisons uniquement.'],
  submitted: ['Papiers envoyés', "L'exploitation les vérifie ; en attendant, petites livraisons uniquement."],
  verified: ['Papiers vérifiés', c.value?.papers.max_value ? `Livraisons jusqu'à ${money(c.value.papers.max_value)}.` : 'Toutes les livraisons, quelle que soit leur valeur.'],
}))
const SECTIONS = [
  { kind: 'experiences', title: 'Expériences', empty: "Ajoutez vos expériences : entreprises, travail à votre compte, domaines." },
  { kind: 'trainings', title: 'Formations', empty: 'Ajoutez vos formations : diplômes, écoles ou universités, domaines.' },
]
const thisYear = new Date().getFullYear()
const edit = ref(null)
const years = (x) => { const n = (x.end_year || thisYear) - x.start_year; return n < 1 ? "moins d'un an" : `${n} an${n > 1 ? 's' : ''}` }
function startEdit(kind, x = null) {
  const blank = kind === 'experiences'
    ? { title: '', organization: '', self_employed: false, domain: '', start_year: '', end_year: '', description: '' }
    : { title: '', school: '', domain: '', year: '', description: '' }
  edit.value = { kind, id: x?.id || null, data: { ...blank, ...(x || {}) }, error: '' }
}
async function saveEntry() {
  const e = edit.value
  busy.value = true; e.error = ''
  try {
    const d = await api(`/courier/profile/${e.kind}${e.id ? `/${e.id}` : ''}`, { method: e.id ? 'PATCH' : 'POST', body: e.data })
    c.value = { ...c.value, experiences: d.experiences, trainings: d.trainings }
    edit.value = null
    toast('Profil enrichi')
  } catch (err) { e.error = err.message } finally { busy.value = false }
}
async function remove(kind, x) {
  if (!confirm(`Supprimer « ${x.title} » ?`)) return
  try {
    const d = await api(`/courier/profile/${kind}/${x.id}`, { method: 'DELETE' })
    c.value = { ...c.value, experiences: d.experiences, trainings: d.trainings }
  } catch (err) { toast(err.message, 'bad') }
}
function fill(d) {
  c.value = d
  Object.assign(f, { phone: d.phone, transport_type: d.transport_type, max_load_kg: d.max_load_kg, public_bio: d.public_bio, sectors: [...d.sectors] })
}
onMounted(async () => fill(await api('/courier')))
async function save() {
  busy.value = true; error.value = ''
  try {
    const d = await api('/courier/profile', { method: 'POST', body: f, files: Object.fromEntries(Object.entries(files).map(([k, v]) => [`doc_${k}`, v])) })
    for (const k of Object.keys(files)) delete files[k]
    fill({ ...c.value, ...d })
    store.user = await api('/me')
    toast(d.missing_documents.length ? `Enregistré. Encore à envoyer : ${d.missing_documents.join(', ')}` : 'Profil enregistré.', d.missing_documents.length ? 'warn' : 'ok')
  } catch (e) { error.value = e.message } finally { busy.value = false }
}
</script>
<style scoped>
.docs { display: grid; gap: .7rem; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); margin: .6rem 0 1rem; }
.doc { position: relative; display: flex; flex-direction: column; align-items: center; gap: .2rem; text-align: center; padding: 1rem .6rem;
  border: 2px dashed var(--line); border-radius: 14px; cursor: pointer; background: #fff; margin: 0; }
.doc input { position: absolute; inset: 0; opacity: 0; cursor: pointer; }
.doc.need { border-color: var(--brand-light); } .doc.have { border-style: solid; border-color: #bbf7d0; background: #f0fdf4; }
.level { display: flex; flex-direction: column; gap: .2rem; padding: .7rem .9rem; border-radius: 12px; background: #fff7e6; border: 1px solid #fde3b0; margin-top: .4rem; }
.level.verified { background: #f0fdf4; border-color: #bbf7d0; }
.level.submitted { background: #eff6ff; border-color: #bfdbfe; }
.entry { border-top: 1px solid var(--line); padding-top: .6rem; display: flex; flex-direction: column; gap: .1rem; }
.entry-form { border-top: 1px solid var(--line); padding-top: .6rem; }
.doc .ico { font-size: 1.6rem; } .doc small { color: var(--muted); font-size: .75rem; word-break: break-all; }
</style>
