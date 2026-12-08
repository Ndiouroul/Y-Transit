<template>
  <div class="landing">
    <div class="card stack" style="max-width:420px;width:100%">
      <h1>Connexion</h1>
      <p class="muted small" style="margin-top:-.6rem">Avec votre pseudo et votre mot de passe.</p>
      <div>
        <label>Pseudo</label><input v-model="identifier" autocomplete="username" autofocus />
        <label>Mot de passe</label><input v-model="password" type="password" autocomplete="current-password" @keyup.enter="login" />
        <div class="right small" style="margin-top:.4rem"><router-link to="/mot-de-passe-oublie">Mot de passe oublié ?</router-link></div>
        <button class="btn block" style="margin-top:.8rem" :disabled="busy" @click="login">Se connecter</button>
      </div>
      <p v-if="error" class="alert bad">{{ error }}</p>
      <p class="center small" style="margin:0">Pas encore coursier ? <router-link to="/inscription">Créer un compte</router-link></p>
    </div>
  </div>
</template>
<script setup>
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api } from '../api'
import { homeFor, signedIn } from '../store'

const route = useRoute(), router = useRouter()
const identifier = ref(''), password = ref(''), error = ref(''), busy = ref(false)
async function login() {
  busy.value = true; error.value = ''
  try {
    const data = await api('/auth/login', { method: 'POST', body: { identifier: identifier.value, password: password.value } })
    signedIn(data)
    router.replace(route.query.next || homeFor(data.user))
  } catch (e) { error.value = e.message } finally { busy.value = false }
}
</script>
