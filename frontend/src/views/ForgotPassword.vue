<template>
  <div class="landing">
    <div class="card stack" style="max-width:420px;width:100%">
      <h1>Mot de passe oublié</h1>
      <template v-if="!sent">
        <p class="muted small" style="margin-top:-.6rem">Indiquez votre pseudo ou votre email : un lien de réinitialisation part à l'adresse du compte.</p>
        <label>Pseudo ou email</label><input v-model="identifier" @keyup.enter="send" />
        <button class="btn block" :disabled="busy" @click="send">Recevoir le lien</button>
      </template>
      <p v-else class="alert ok">Si un compte correspond, un lien vient d'être envoyé à son adresse email.</p>
      <p v-if="error" class="alert bad">{{ error }}</p>
      <p class="center small" style="margin:0"><router-link to="/connexion">Retour à la connexion</router-link></p>
    </div>
  </div>
</template>
<script setup>
import { ref } from 'vue'
import { api } from '../api'
const identifier = ref(''), sent = ref(false), busy = ref(false), error = ref('')
async function send() {
  busy.value = true; error.value = ''
  try { await api('/auth/password/forgot', { method: 'POST', body: { identifier: identifier.value } }); sent.value = true } catch (e) { error.value = e.message } finally { busy.value = false }
}
</script>
