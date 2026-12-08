<template>
  <div class="home">
    <header class="hero"><div class="wrap">
      <span class="eyebrow">Réseau de coursiers · Sénégal</span>
      <h1>Livrez près de chez vous, <span>à votre rythme</span>.</h1>
      <p>Y-Transit confie les livraisons des boutiques et restaurants (Y-Food…) aux coursiers de votre commune.
        Passez « disponible », recevez une offre, acceptez-la ou non : c'est vous qui décidez.</p>
      <div class="actions">
        <router-link v-if="!store.user" to="/inscription" class="btn">🛵 Devenir coursier</router-link>
        <router-link v-if="!store.user" to="/connexion" class="btn outline">J'ai déjà un compte</router-link>
        <router-link v-else :to="homeFor(store.user)" class="btn">Ouvrir mon espace</router-link>
      </div>
    </div></header>

    <section><div class="wrap">
      <div class="title"><h2>Pourquoi rouler avec Y-Transit</h2><p>Des courses courtes, claires et sécurisées.</p></div>
      <div class="features">
        <article class="feature"><div class="ico">📍</div><h3>Des courses près de vous</h3><p>Les offres viennent de votre commune : retrait et livraison à quelques minutes.</p></article>
        <article class="feature"><div class="ico">✋</div><h3>Vous choisissez</h3><p>Chaque offre affiche le trajet, la distance et le colis. Acceptez ou refusez en un geste.</p></article>
        <article class="feature"><div class="ico">🔒</div><h3>Codes de sécurité</h3><p>Un code à la prise en charge, un autre à la livraison : chaque remise est prouvée.</p></article>
        <article class="feature"><div class="ico">📈</div><h3>Quota clair</h3><p>Le package Classic est gratuit ; votre quota d'offres du mois est toujours affiché.</p></article>
      </div>
    </div></section>

    <section style="padding-top:0"><div class="wrap">
      <div class="title"><h2>Commencer en quatre étapes</h2><p>Simple et transparent.</p></div>
      <div class="steps">
        <div class="step"><h3>Inscription</h3><p>Nom, email et commune : un lien d'activation arrive par email.</p></div>
        <div class="step"><h3>Profil</h3><p>Moyen de transport, pièce d'identité, photo (permis et carte grise pour moto ou voiture).</p></div>
        <div class="step"><h3>Vérification</h3><p>L'exploitation Y-Transit vérifie vos pièces et vous prévient.</p></div>
        <div class="step"><h3>Offres</h3><p>Passez « disponible » : une offre s'affiche avec un compte à rebours. Acceptez ou refusez.</p></div>
      </div>
    </div></section>

    <section style="padding-top:0"><div class="wrap">
      <div class="cta-band">
        <h2>{{ store.config.communes?.length ? 'Recrutement ouvert' : 'Recrutement selon la demande' }}</h2>
        <p>{{ store.config.communes?.length ? store.config.communes.map((c) => c.name).join(' · ')
          : "Les inscriptions ouvrent commune par commune, selon le nombre de livraisons." }}</p>
        <router-link v-if="!store.user" to="/inscription" class="btn">Je m'inscris</router-link>
      </div>
    </div></section>

    <footer class="footer">© Y-Transit — les livraisons du réseau Cons.</footer>
  </div>
</template>
<script setup>
import { homeFor, store } from '../store'
</script>
