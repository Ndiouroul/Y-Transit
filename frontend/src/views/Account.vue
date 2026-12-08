<template>
  <div style="max-width:460px">
    <h1>Mot de passe</h1>
    <p class="muted small">Compte : <b>{{ store.user.pseudo }}</b> · {{ store.user.email }}</p>
    <div class="card stack">
      <label>Mot de passe actuel</label><input v-model="f.current" type="password" autocomplete="current-password" />
      <label>Nouveau mot de passe</label><input v-model="f.password" type="password" autocomplete="new-password" />
      <label>Confirmer</label><input v-model="f.password2" type="password" autocomplete="new-password" />
      <p v-if="error" class="alert bad">{{ error }}</p>
      <button class="btn" :disabled="busy" @click="save">Changer le mot de passe</button>
      <p class="small muted" style="margin:0">Les autres appareils connectés devront se reconnecter.</p>
    </div>
  </div>
</template>
<script setup>
import { reactive, ref } from 'vue'
import { api, setToken } from '../api'
import { store, toast } from '../store'
const f = reactive({ current: '', password: '', password2: '' }), busy = ref(false), error = ref('')
async function save() {
  busy.value = true; error.value = ''
  try {
    const r = await api('/me/password', { method: 'POST', body: f })
    setToken(r.token)
    Object.assign(f, { current: '', password: '', password2: '' })
    toast('Mot de passe modifié.')
  } catch (e) { error.value = e.message } finally { busy.value = false }
}
</script>
