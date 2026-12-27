<template>
  <PolicyDoc title="개인정보 처리방침" :version="PRIVACY_POLICY_VERSION" :sections="PRIVACY_POLICY_SECTIONS" />
</template>

<script setup>
// App Store 심사와 스토어 등록이 이 주소(/privacy)를 가리킨다.
// data/privacyPolicy.js 는 앱 원본(secret-store-vue/src/scripts/privacyPolicy.js)의 사본이다.
// 원본을 고친 뒤 `yarn sync:docs` 로 다시 복사한다(이 폴더만으로 Docker 빌드하므로 원본을 직접 가져올 수 없다).
import PolicyDoc from '@/components/PolicyDoc.vue';
import { PRIVACY_POLICY_SECTIONS, PRIVACY_POLICY_VERSION } from '@/data/privacyPolicy.js';
</script>
