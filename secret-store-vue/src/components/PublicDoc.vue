<template>
    <div id="public-doc">
        <header class="pd-head">
            <button type="button" class="pd-brand" @click="router.push('/')">비밀상회</button>
        </header>
        <main class="pd-main">
            <h1>{{ page.title }}</h1>
            <p v-if="page.version" class="pd-ver">시행일 {{ page.version }}</p>
            <section v-for="sec in page.sections" :key="sec.title">
                <h2>{{ sec.title }}</h2>
                <p v-for="(p, i) in sec.body" :key="i">{{ p }}</p>
            </section>
            <p class="pd-contact">문의: 차곡랩스 <a :href="`mailto:${CONTACT}`">{{ CONTACT }}</a></p>
        </main>
        <nav class="pd-nav" aria-label="안내 문서">
            <RouterLink v-for="d in DOCS" :key="d.path" :to="d.path" replace>{{ d.title }}</RouterLink>
        </nav>
    </div>
</template>

<script setup>
/**
 * 로그인 없이 여는 안내 문서 — /privacy · /terms · /support.
 * App Store Connect 의 개인정보처리방침 URL·지원 URL 이 이 주소를 가리킨다. 처리방침·약관은 가입 동의 화면과 같은 원문이다.
 */
import { PRIVACY_POLICY_SECTIONS, PRIVACY_POLICY_VERSION } from '@scripts/privacyPolicy.js';
import { TERMS_SECTIONS, TERMS_VERSION } from '@scripts/termsOfService.js';

const props = defineProps({ doc: { type: String, required: true } });
const router = useRouter();

const CONTACT = 'chagoklabs@gmail.com';
const DOCS = [
    { path: '/privacy', title: '개인정보 처리방침' },
    { path: '/terms', title: '이용약관' },
    { path: '/support', title: '고객지원' },
];
const SUPPORT_SECTIONS = [
    {
        title: '문의하기',
        body: ['이용 중 궁금한 점이나 오류는 아래 이메일로 보내 주세요. 가입한 이메일과 기기 종류, 문제가 생긴 화면을 함께 적어 주시면 더 빨리 확인할 수 있습니다.'],
    },
    {
        title: '로그인이 안 될 때',
        body: ['가입할 때 쓴 방법(이메일·네이버·구글·Apple)과 같은 방법으로 로그인했는지 확인해 주세요. 그래도 안 되면 이메일로 문의해 주세요.'],
    },
    {
        title: '자동매매를 멈추려면',
        body: ['운용모드를 매매정지로 바꾸면 신규 매수가 멈춥니다. 보유 중인 종목의 매도 감시는 계속됩니다.'],
    },
    {
        title: '회원 탈퇴',
        body: ['앱 안 [메뉴 > 계정 설정 > 회원 탈퇴]에서 직접 탈퇴할 수 있습니다. 앱을 쓸 수 없으면 가입한 이메일로 탈퇴를 요청해 주세요.'],
    },
];

const PAGES = {
    privacy: { title: '개인정보 처리방침', version: PRIVACY_POLICY_VERSION, sections: PRIVACY_POLICY_SECTIONS },
    terms: { title: '이용약관', version: TERMS_VERSION, sections: TERMS_SECTIONS },
    support: { title: '고객지원', sections: SUPPORT_SECTIONS },
};
const page = computed(() => PAGES[props.doc]);

const baseTitle = document.title;
watchEffect(() => { document.title = `${page.value.title} | 비밀상회`; });
onBeforeUnmount(() => { document.title = baseTitle; });
</script>

<style scoped lang="scss">
#public-doc {
    min-height: 100vh;
    box-sizing: border-box;
    padding: env(safe-area-inset-top, 0px) 20px calc(32px + env(safe-area-inset-bottom, 0px));
    background: var(--sc-surface);
    color: var(--sc-text);
    font-family: 'Pretendard', 'IBM Plex Sans KR', -apple-system, 'Apple SD Gothic Neo', sans-serif;
    text-align: left;
}
.pd-head, .pd-main, .pd-nav { max-width: 720px; margin: 0 auto; }
.pd-brand { min-height: 52px; padding: 0; border: 0; background: transparent; color: var(--sc-text); font: inherit; font-size: 16px; font-weight: 700; cursor: pointer; }
.pd-main {
    padding-top: 12px;
    h1 { margin: 0; font-size: 24px; letter-spacing: -0.5px; }
    section { padding: 18px 0; border-bottom: 1px solid var(--sc-border); }
    h2 { margin: 0 0 8px; font-size: 16px; }
    p { margin: 0 0 6px; font-size: 14.5px; line-height: 1.65; color: var(--sc-text-sub); word-break: keep-all; overflow-wrap: anywhere; }
    .pd-ver { margin: 6px 0 0; font-size: 13px; }
    .pd-contact { margin: 18px 0 0; }
    a { color: var(--sc-text); }
}
.pd-nav {
    display: flex;
    flex-wrap: wrap;
    gap: 4px 20px;
    margin-top: 16px;
    a { display: inline-flex; align-items: center; min-height: 44px; font-size: 14px; color: var(--sc-text-sub); text-decoration: none; }
    a.router-link-active { color: var(--sc-text); font-weight: 700; }
}
</style>
