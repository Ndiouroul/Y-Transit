<template>
  <div class="landing">
    <div class="card stack" style="max-width:460px;width:100%">
      <template v-if="!sent">
        <h1>Devenir coursier</h1>
        <p class="muted small" style="margin-top:-.6rem">Choisissez un pseudo et donnez votre email. Vous recevrez un lien pour valider
          votre adresse et finaliser votre inscription (nom, adresse, commune…).</p>
        <div>
          <label>Pseudo (pour vous connecter)</label>
          <div class="field" :class="state.pseudo">
            <input v-model.trim="f.pseudo" autocomplete="username" placeholder="ex. awa_moto" maxlength="30" @input="check('pseudo')" />
            <span class="mark">{{ MARK[state.pseudo] }}</span>
          </div>
          <p v-if="msg.pseudo" class="hint" :class="state.pseudo">{{ msg.pseudo }}</p>

          <label>Adresse email</label>
          <div class="field" :class="state.email">
            <input v-model.trim="f.email" type="email" autocomplete="email" placeholder="prenom@gmail.com" @input="check('email')" @keyup.enter="send" />
            <span class="mark">{{ MARK[state.email] }}</span>
          </div>
          <p v-if="msg.email" class="hint" :class="state.email">{{ msg.email }}</p>
          <p v-if="state.email === 'bad' && msg.email.includes('en cours')" class="small" style="margin:.2rem 0 0">
            <a href="#" @click.prevent="resend">Renvoyer le lien à cette adresse</a></p>

          <button class="btn block" style="margin-top:1rem" :disabled="busy || !ready" @click="send">Recevoir mon lien de validation</button>
        </div>
        <p v-if="error" class="alert bad">{{ error }}</p>
        <p v-if="info" class="alert ok small">{{ info }}</p>
        <p class="center small" style="margin:0">Déjà inscrit ? <router-link to="/connexion">Se connecter</router-link></p>
      </template>
      <template v-else>
        <h1>Vérifiez vos emails</h1>
        <p>Un lien vient d'être envoyé à <b>{{ f.email }}</b>. Ouvrez-le pour valider votre adresse et finaliser votre
          inscription (pensez aux courriers indésirables). Votre pseudo <b>{{ f.pseudo }}</b> vous est réservé.</p>
        <button class="btn ghost" :disabled="busy" @click="resend">Je n'ai rien reçu : renvoyer le lien</button>
        <p v-if="info" class="alert ok small">{{ info }}</p>
      </template>
    </div>
  </div>
</template>
<script setup>
import { computed, reactive, ref } from 'vue'
import { useRoute } from 'vue-router'
import { api } from '../api'

const MARK = { ok: '✓', bad: '✕', wait: '…', '': '' }
const route = useRoute()
const f = reactive({ pseudo: '', email: route.query.email || '' })
const state = reactive({ pseudo: '', email: '' }), msg = reactive({ pseudo: '', email: '' })
const busy = ref(false), error = ref(''), sent = ref(false), info = ref('')
const ready = computed(() => state.pseudo === 'ok' && state.email === 'ok')
const timers = {}, seq = { pseudo: 0, email: 0 }

// Vérification pendant la saisie (après une courte pause), une réponse périmée est ignorée.
function check(field) {
  clearTimeout(timers[field])
  error.value = ''
  const value = f[field]
  if (!value) { state[field] = ''; msg[field] = ''; return }
  state[field] = 'wait'; msg[field] = ''
  const n = ++seq[field]
  timers[field] = setTimeout(async () => {
    try {
      const r = (await api(`/auth/availability?${new URLSearchParams({ [field]: value })}`))[field]
      if (n !== seq[field]) return
      state[field] = r.available ? 'ok' : 'bad'
      msg[field] = r.message
    } catch (e) { if (n === seq[field]) { state[field] = ''; msg[field] = e.message } }
  }, 450)
}
if (f.email) check('email')

async function send() {
  if (!ready.value) return
  busy.value = true; error.value = ''
  try { await api('/auth/signup', { method: 'POST', body: f }); sent.value = true }
  catch (e) { error.value = e.message; check('pseudo'); check('email') } finally { busy.value = false }
}
async function resend() {
  busy.value = true
  try { await api('/auth/activation/resend', { method: 'POST', body: { email: f.email } }); info.value = 'Si une inscription attend cette adresse, un nouveau lien est parti (au plus un toutes les 2 minutes).' }
  catch (e) { info.value = e.message } finally { busy.value = false }
}
</script>
<style scoped>
.field { position: relative; }
.field input { padding-right: 2.2rem; }
.field.ok input { border-color: #16a34a; }
.field.bad input { border-color: #dc2626; }
.mark { position: absolute; right: .8rem; top: 50%; transform: translateY(-50%); font-weight: 800; }
.field.ok .mark, .hint.ok { color: #16a34a; }
.field.bad .mark, .hint.bad { color: #dc2626; }
.field.wait .mark { color: var(--muted); }
.hint { margin: .25rem 0 0; font-size: .82rem; }
</style>
