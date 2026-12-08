<template>
  <div class="landing">
    <div class="card stack" style="max-width:420px;width:100%">
      <h1>Nouveau mot de passe</h1>
      <template v-if="!done">
        <label>Mot de passe</label><input v-model="f.password" type="password" autocomplete="new-password" />
        <label>Confirmer</label><input v-model="f.password2" type="password" autocomplete="new-password" @keyup.enter="save" />
        <button class="btn block" :disabled="busy" @click="save">Enregistrer</button>
      </template>
      <p v-else class="alert ok">Mot de passe modifié. <router-link to="/connexion">Se connecter</router-link></p>
      <p v-if="error" class="alert bad">{{ error }}</p>
    </div>
  </div>
</template>
<script setup>
import { reactive, ref } from 'vue'
import { useRoute } from 'vue-router'
import { api } from '../api'
const route = useRoute()
const f = reactive({ password: '', password2: '' }), done = ref(false), busy = ref(false), error = ref('')
async function save() {
  busy.value = true; error.value = ''
  try { await api(`/auth/password/reset/${route.params.token}`, { method: 'POST', body: f }); done.value = true } catch (e) { error.value = e.message } finally { busy.value = false }
}
</script>
