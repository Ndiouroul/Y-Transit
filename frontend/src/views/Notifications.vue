<template>
  <div style="max-width:720px">
    <div class="row"><h1 style="margin:0">Notifications</h1><div class="spacer" />
      <button v-if="items.some((n) => !n.read)" class="btn ghost small" @click="readAll">Tout marquer comme lu</button></div>
    <div v-for="n in items" :key="n.id" class="card" :style="n.read ? 'opacity:.75' : 'border-color:var(--brand-light)'" style="margin-top:.7rem">
      <div class="row"><b>{{ n.title }}</b><div class="spacer" /><span class="small muted">{{ when(n.at) }}</span></div>
      <p class="small" style="margin:.3rem 0 0;white-space:pre-line">{{ n.body }}</p>
    </div>
    <p v-if="!items.length" class="muted">Aucune notification.</p>
  </div>
</template>
<script setup>
import { onMounted, ref } from 'vue'
import { api, when } from '../api'
import { store } from '../store'
const items = ref([])
onMounted(async () => { items.value = await api('/notifications') })
async function readAll() {
  await api('/notifications/read', { method: 'POST' })
  items.value.forEach((n) => { n.read = true })
  if (store.user) store.user.unread = false
}
</script>
