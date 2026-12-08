<template>
  <div class="landing">
    <div class="card stack" style="max-width:500px;width:100%">
      <template v-if="info">
        <h1>Finaliser mon inscription</h1>
        <p class="alert ok small" style="margin-top:-.4rem">✓ Adresse <b>{{ info.email }}</b> validée.
          <template v-if="info.pseudo">Votre pseudo : <b>{{ info.pseudo }}</b>.</template></p>
        <div>
          <template v-if="info.needs_pseudo">
            <label>Pseudo (pour vous connecter)</label><input v-model.trim="f.pseudo" autocomplete="username" placeholder="3 à 30 caractères" />
          </template>
          <div class="row">
            <div style="flex:1;min-width:150px"><label>Prénom</label><input v-model="f.first_name" autocomplete="given-name" /></div>
            <div style="flex:1;min-width:150px"><label>Nom</label><input v-model="f.last_name" autocomplete="family-name" /></div>
          </div>
          <label>Adresse</label><input v-model="f.address" autocomplete="street-address" placeholder="Quartier, rue, repère" />
          <template v-if="info.courier">
            <p v-if="info.invited_commune" class="alert ok small" style="margin:.6rem 0 0">Vous êtes recommandé par un coursier du réseau : votre commune est déjà choisie.</p>
            <template v-else>
              <label>Région</label>
              <select v-model="geo.region" @change="geo.department = ''; f.commune_id = ''"><option value="" disabled>Choisir la région…</option>
                <option v-for="r in info.regions" :key="r.id" :value="r.id">{{ r.name }}</option></select>
              <label>Département</label>
              <select v-model="geo.department" :disabled="!geo.region" @change="f.commune_id = ''"><option value="" disabled>Choisir le département…</option>
                <option v-for="d in departments" :key="d.id" :value="d.id">{{ d.name }}</option></select>
              <label>Commune où vous livrerez</label>
              <select v-model="f.commune_id" :disabled="!geo.department"><option value="" disabled>Choisir la commune…</option>
                <option v-for="c in communes" :key="c.id" :value="c.id">{{ c.name }}</option></select>
            </template>
          </template>
          <label>Téléphone</label><input v-model="f.phone" inputmode="tel" autocomplete="tel" placeholder="77 123 45 67" />
          <label>Mot de passe</label><input v-model="f.password" type="password" autocomplete="new-password" placeholder="8 caractères, lettres et chiffres" />
          <label>Confirmer le mot de passe</label><input v-model="f.password2" type="password" autocomplete="new-password" @keyup.enter="activate" />
          <p v-if="info.courier" class="small muted" style="margin:.8rem 0 0">Votre compte sera complet mais en <b>liste d'attente</b> :
            il sera activé, dans l'ordre des inscriptions, dès que votre commune aura des livraisons. Vous recevrez alors un email.</p>
          <button class="btn block" style="margin-top:1rem" :disabled="busy" @click="activate">Terminer mon inscription</button>
        </div>
      </template>
      <template v-else-if="invalid">
        <h1>Lien invalide</h1>
        <p class="alert warn">{{ invalid }}</p>
        <button class="btn" :disabled="busy" @click="resend">Recevoir un nouveau lien</button>
        <p v-if="sentInfo" class="alert ok small">{{ sentInfo }}</p>
      </template>
      <p v-else class="muted">Chargement…</p>
      <p v-if="error" class="alert bad">{{ error }}</p>
    </div>
  </div>
</template>
<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api } from '../api'
import { homeFor, signedIn } from '../store'

const route = useRoute(), router = useRouter()
const tok = route.params.token
const info = ref(null), invalid = ref(''), error = ref(''), busy = ref(false), sentInfo = ref('')
const geo = reactive({ region: '', department: '' })
const departments = computed(() => info.value?.regions?.find((r) => r.id === geo.region)?.departments || [])
const communes = computed(() => departments.value.find((d) => d.id === geo.department)?.communes || [])
const f = reactive({ pseudo: '', first_name: '', last_name: '', address: '', commune_id: '', phone: '', password: '', password2: '' })
onMounted(async () => {
  try {
    info.value = await api(`/auth/activation/${tok}`)
    Object.assign(f, { first_name: info.value.first_name || '', last_name: info.value.last_name || '' })
  } catch (e) { invalid.value = e.message }
})
async function activate() {
  busy.value = true; error.value = ''
  try {
    const data = await api(`/auth/activation/${tok}`, { method: 'POST', body: f })
    signedIn(data)
    router.replace(homeFor(data.user))
  } catch (e) { error.value = e.message } finally { busy.value = false }
}
async function resend() {
  busy.value = true
  try { await api('/auth/activation/resend', { method: 'POST', body: { token: tok } }); sentInfo.value = 'Si le compte attend encore son activation, un nouveau lien vient de partir.' } catch (e) { error.value = e.message } finally { busy.value = false }
}
</script>
