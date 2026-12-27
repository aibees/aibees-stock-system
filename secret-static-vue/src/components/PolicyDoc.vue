<template>
  <main class="doc wrap">
    <h1>{{ title }}</h1>
    <p class="meta">시행일: {{ version }}</p>
    <section v-for="s in sections" :key="s.title">
      <h2>{{ s.title }}</h2>
      <ul v-if="s.body.length > 1">
        <li v-for="(line, i) in s.body" :key="i">{{ line }}</li>
      </ul>
      <p v-else>{{ s.body[0] }}</p>
    </section>
    <p class="meta end">운영: 차곡랩스 · 문의 <a :href="`mailto:${CONTACT}`">{{ CONTACT }}</a></p>
  </main>
</template>

<script setup>
import { CONTACT } from '@/site.js';

defineProps({
  title: { type: String, required: true },
  version: { type: String, required: true },
  sections: { type: Array, required: true },
});
</script>

<style scoped>
.doc .end { margin: 40px 0 0; }
</style>
