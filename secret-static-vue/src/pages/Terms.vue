<template>
  <PolicyDoc title="이용약관" :version="TERMS_VERSION" :sections="TERMS_SECTIONS" />
</template>

<script setup>
// 앱 가입 화면에서 동의받는 약관과 같은 문구. data/termsOfService.js 도 앱 원본의 사본이다(`yarn sync:docs`).
import PolicyDoc from '@/components/PolicyDoc.vue';
import { TERMS_SECTIONS, TERMS_VERSION } from '@/data/termsOfService.js';
</script>
