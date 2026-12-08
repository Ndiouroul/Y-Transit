<template>
  <div style="max-width:820px">
    <h1>Historique</h1>
    <div v-if="h" class="table-wrap"><table>
      <thead><tr><th>Course</th><th>Trajet</th><th>Distance</th><th>État</th><th>Terminée</th></tr></thead>
      <tbody>
        <tr v-for="s in h.segments" :key="s.id"><td>{{ s.delivery_number }}</td>
          <td class="small">{{ s.origin.address }} → {{ s.destination.address }}</td><td>{{ s.distance_km }} km</td>
          <td><span class="tag" :class="s.status === 'completed' ? 'ok' : 'bad'">{{ ST[s.status] || s.status }}</span></td><td class="small">{{ when(s.completed_at) }}</td></tr>
        <tr v-if="!h.segments.length"><td colspan="5" class="muted">Aucune course terminée pour le moment.</td></tr>
      </tbody></table></div>
    <h2 style="margin-top:1.6rem">Disponibilités</h2>
    <ul v-if="h" class="small" style="padding-left:1.1rem">
      <li v-for="(a, i) in h.availability" :key="i">{{ when(a.at) }} — {{ store.config.statuses[a.from] || a.from }} → <b>{{ store.config.statuses[a.to] || a.to }}</b> <span class="muted">{{ a.reason }}</span></li>
    </ul>
  </div>
</template>
<script setup>
import { onMounted, ref } from 'vue'
import { api, when } from '../api'
import { store } from '../store'
const ST = { completed: 'Livrée', failed: 'Échec', cancelled: 'Annulée' }
const h = ref(null)
onMounted(async () => { h.value = await api('/courier/history') })
</script>
