<template>
  <div class="shell" :class="{ open: menuOpen, guest: !store.user }">
    <header class="topbar">
      <button v-if="store.user" class="icon-btn only-mobile" aria-label="Menu" @click="menuOpen = !menuOpen">☰</button>
      <router-link to="/" class="brand"><span class="logo">Y</span><span>Y-<b>Transit</b></span></router-link>
      <!-- Barre principale, sur toutes les pages. -->
      <nav class="mainnav only-desktop">
        <router-link to="/" exact-active-class="on">Accueil</router-link>
        <router-link v-if="store.user?.courier" to="/coursier" active-class="on">Mes courses</router-link>
        <router-link v-if="store.user?.can_operate" to="/exploitation" active-class="on">Exploitation</router-link>
      </nav>
      <div class="spacer" />
      <template v-if="store.user">
        <router-link to="/notifications" class="icon-btn" aria-label="Notifications">🔔<b v-if="store.user.unread" class="badge">•</b></router-link>
        <router-link to="/compte" class="avatar" :title="store.user.pseudo"><span>{{ initials }}</span></router-link>
        <button class="btn small ghost only-desktop" @click="logout">Déconnexion</button>
      </template>
      <template v-else>
        <router-link to="/inscription" class="btn small ghost only-desktop">Devenir coursier</router-link>
        <router-link to="/connexion" class="btn small">Connexion</router-link>
      </template>
    </header>

    <aside v-if="store.user" class="sidebar" @click="menuOpen = false">
      <nav>
        <router-link to="/" exact-active-class="router-link-active">🏠 Accueil</router-link>
        <template v-if="store.user.courier">
          <p class="nav-title">Coursier</p>
          <router-link to="/coursier" exact-active-class="router-link-active">🛵 Mes courses</router-link>
          <router-link to="/coursier/profil">🪪 Mon profil</router-link>
          <router-link to="/coursier/historique">🧾 Historique</router-link>
        </template>
        <template v-if="store.user.can_operate">
          <p class="nav-title">Exploitation</p>
          <router-link to="/exploitation">🧭 Vérifications et essais</router-link>
          <a :href="consoleUrl" target="_blank" rel="noopener">🗂️ Console complète ↗</a>
        </template>
        <p class="nav-title">Compte</p>
        <router-link to="/notifications">🔔 Notifications</router-link>
        <router-link to="/compte">🔐 Mot de passe</router-link>
        <a href="#" @click.prevent="logout">↩ Déconnexion</a>
      </nav>
    </aside>

    <main class="content" :class="{ wide: $route.name === 'landing' }"><router-view :key="$route.fullPath" /></main>

    <nav v-if="store.user" class="bottom-nav only-mobile">
      <router-link to="/" exact-active-class="router-link-active">🏠<span>Accueil</span></router-link>
      <router-link v-if="store.user.courier" to="/coursier" exact-active-class="router-link-active">🛵<span>Courses</span></router-link>
      <router-link v-if="store.user.can_operate" to="/exploitation">🧭<span>Exploitation</span></router-link>
      <router-link to="/notifications">🔔<span>Alertes</span></router-link>
      <a href="#" @click.prevent="menuOpen = !menuOpen">☰<span>Menu</span></a>
    </nav>
  </div>
  <div class="toasts"><div v-for="t in store.toasts" :key="t.id" class="toast" :class="t.kind">{{ t.text }}</div></div>
</template>

<script setup>
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'
import { store, signOut } from './store'

const router = useRouter()
const menuOpen = ref(false)
const initials = computed(() => (store.user?.first_name?.[0] || '') + (store.user?.last_name?.[0] || '') || (store.user?.pseudo || '?').slice(0, 2))
const consoleUrl = computed(() => store.config.console_url || '/gestion')

async function logout() {
  await signOut()
  router.push('/')
}
</script>
