<template>
  <main>
    <section class="hero wrap-wide">
      <div>
        <h1>정해 둔 규칙대로,<br />자동으로.</h1>
        <p class="lead">비밀상회는 국내 주식 자동매매 앱입니다. 살 종목을 고르고, 조건에 닿으면 사고팔고, 결과를 기록하는 일까지 한곳에서 확인하세요.</p>
        <InstallButtons />
      </div>
      <!-- 로고(육각형 + 내려진 셔터)를 크게 그린 그림. 셔터가 한 번 내려온다 -->
      <svg class="mark" viewBox="0 0 64 64" aria-hidden="true">
        <defs><clipPath id="hex"><polygon points="32,3.5 56.7,17.75 56.7,46.25 32,60.5 7.3,46.25 7.3,17.75" /></clipPath></defs>
        <g clip-path="url(#hex)">
          <g class="shutter"><line v-for="y in 7" :key="y" x1="6" x2="58" :y1="y * 5 + 1" :y2="y * 5 + 1" /></g>
        </g>
        <polygon points="32,3.5 56.7,17.75 56.7,46.25 32,60.5 7.3,46.25 7.3,17.75" />
        <line class="bar" x1="19" y1="38" x2="45" y2="38" />
      </svg>
    </section>

    <section id="flow" class="sec wrap-wide">
      <h2>하루는 이렇게 흘러갑니다</h2>
      <ol class="flow">
        <li v-for="s in FLOW" :key="s.when">
          <b>{{ s.when }}</b>
          <div><h3>{{ s.title }}</h3><p>{{ s.desc }}</p></div>
        </li>
      </ol>
    </section>

    <section id="features" class="sec wrap-wide">
      <h2>앱에서 할 수 있는 일</h2>
      <dl class="features">
        <div v-for="f in FEATURES" :key="f.title"><dt>{{ f.title }}</dt><dd>{{ f.desc }}</dd></div>
      </dl>
    </section>

    <section id="faq" class="sec wrap-wide">
      <h2>자주 묻는 질문</h2>
      <details v-for="q in FAQ" :key="q.q"><summary>{{ q.q }}</summary><p>{{ q.a }}</p></details>
      <p class="contact">더 궁금한 점은 <a :href="`mailto:${CONTACT}`">{{ CONTACT }}</a> 으로 보내 주세요.</p>
    </section>

    <section id="install" class="sec wrap-wide">
      <h2>비밀상회 시작하기</h2>
      <InstallButtons />
      <div class="notice">
        <h3>꼭 알아 두세요</h3>
        <ul>
          <li>앱이 보여 주는 정보는 참고 자료이며 투자 권유나 투자 자문이 아닙니다.</li>
          <li>주식 투자는 원금 손실이 날 수 있고, 자동매매도 손실을 막아 주지 않습니다.</li>
          <li>과거 성과는 앞으로의 수익을 보장하지 않습니다.</li>
          <li>투자 판단과 그 결과의 책임은 이용자 본인에게 있습니다.</li>
        </ul>
      </div>
    </section>
  </main>
</template>

<script setup>
import InstallButtons from '@/components/InstallButtons.vue';
import { CONTACT } from '@/site.js';

// 문구는 secret-store-vue 에 실제로 있는 화면만 적는다. 수익률·승률 같은 성과 수치는 넣지 않는다.
const FLOW = [
  { when: '전날 저녁', title: '살 종목을 정해요', desc: '그날 시세를 바탕으로 다음 날 매수할 후보와 순서를 정합니다.' },
  { when: '아침', title: '조건이 맞으면 사요', desc: '가격이 전날보다 너무 벌어진 종목은 건너뛰고, 남은 후보를 순서대로 매수합니다.' },
  { when: '장중', title: '가격을 지켜봐요', desc: '손절, 익절, 보유 기간 조건을 계속 확인하다가 하나라도 닿으면 팝니다.' },
  { when: '장 마감 뒤', title: '결과를 남겨요', desc: '체결 내역과 수수료·세금을 뺀 실현손익을 날짜별로 확인합니다.' },
];
const FEATURES = [
  { title: '운용모드', desc: '자동매매를 켜고, 원할 때 매매정지로 바꿉니다. 매매정지 중에도 보유 종목의 매도 감시는 계속됩니다.' },
  { title: '매매 조건 설정', desc: '매수 후보의 우선순위와 손절·익절·보유 기간을 내 기준으로 정합니다.' },
  { title: '직접 주문', desc: '원하는 종목을 직접 사거나, 보유 종목에 매도 가격을 걸어 둡니다.' },
  { title: '매수추천', desc: '조건을 통과한 종목과 고른 이유, 지난 추천의 성과를 함께 봅니다.' },
  { title: '종목 분석', desc: '차트와 보조지표, AI가 정리한 기업개요·재무현황·뉴스를 확인합니다.' },
  { title: '시장 흐름', desc: '업종별 움직임과 세계 주요 지표를 한눈에 봅니다.' },
];
const FAQ = [
  { q: '누구나 자동매매를 쓸 수 있나요?', a: '자동매매는 권한을 받은 회원만 쓸 수 있습니다. 본인 명의의 증권사 계좌와 API 키가 필요합니다.' },
  { q: '제 돈을 비밀상회에 맡기나요?', a: '아니요. 돈과 주식은 이용자의 증권사 계좌에 그대로 있고, 비밀상회는 등록한 API 키로 그 계좌에 주문만 보냅니다.' },
  { q: '자동매매를 멈추려면 어떻게 하나요?', a: '앱에서 운용모드를 매매정지로 바꾸면 자동 매수가 멈춥니다. 이미 가진 종목은 매도 조건을 계속 확인합니다.' },
  { q: '회원 탈퇴는 어디서 하나요?', a: '앱 안 [메뉴 > 계정 설정 > 회원 탈퇴]에서 직접 할 수 있습니다. 앱을 쓸 수 없으면 이메일로 요청해 주세요.' },
];
</script>

<style scoped>
.wrap-wide { max-width: 1040px; margin: 0 auto; padding-left: 32px; padding-right: 32px; }
.hero { display: grid; grid-template-columns: 1.2fr .8fr; gap: 56px; align-items: center; padding-top: 88px; padding-bottom: 104px; }
h1 { margin: 0; font-size: 54px; line-height: 1.2; letter-spacing: -0.035em; font-weight: 800; }
.lead { max-width: 520px; margin: 22px 0 32px; color: var(--sub); font-size: 18px; line-height: 1.75; }

.mark { width: 100%; max-width: 320px; justify-self: center; fill: none; stroke: var(--silver); stroke-width: 1.6; stroke-linejoin: round; stroke-linecap: round; }
.mark .bar { stroke: var(--brand); stroke-width: 2.2; }
.shutter { stroke: #3f444f; stroke-width: 1; animation: close 1.1s cubic-bezier(.2, .7, .2, 1) both; }
@keyframes close { from { transform: translateY(-40px); } to { transform: none; } }

.sec { padding-top: 72px; padding-bottom: 72px; border-top: 1px solid var(--line); scroll-margin-top: 16px; }
h2 { margin: 0 0 28px; font-size: 32px; line-height: 1.3; letter-spacing: -0.03em; font-weight: 800; }

.flow { margin: 0; padding: 0; list-style: none; }
.flow li { display: grid; grid-template-columns: 140px 1fr; gap: 24px; padding: 20px 0; border-top: 1px solid var(--line); }
.flow li:first-child { border-top: 0; padding-top: 0; }
.flow b { color: var(--brand); font-size: 16px; font-weight: 700; }
.flow h3 { margin: 0; font-size: 19px; line-height: 1.45; letter-spacing: -0.02em; }
.flow p { margin: 4px 0 0; color: var(--sub); font-size: 16px; }

.features { display: grid; grid-template-columns: 1fr 1fr; gap: 32px 56px; margin: 0; }
.features dt { font-size: 18px; font-weight: 700; letter-spacing: -0.02em; }
.features dd { margin: 6px 0 0; color: var(--sub); font-size: 16px; }

details { border-bottom: 1px solid var(--line); }
summary { padding: 18px 0; font-size: 17px; font-weight: 600; cursor: pointer; }
summary::marker { color: var(--muted); }
details p { margin: 0 0 20px; color: var(--sub); font-size: 16px; }
.contact { margin: 24px 0 0; color: var(--sub); }

.notice { margin-top: 48px; color: var(--sub); font-size: 14px; }
.notice h3 { margin: 0 0 8px; color: var(--ink); font-size: 15px; }
.notice ul { margin: 0; padding-left: 18px; }
.notice li { margin: 3px 0; }

@media (max-width: 760px) {
  .wrap-wide { padding-left: 20px; padding-right: 20px; }
  .hero { grid-template-columns: 1fr; gap: 40px; padding-top: 48px; padding-bottom: 64px; }
  h1 { font-size: 38px; }
  .lead { font-size: 16.5px; }
  .mark { max-width: 180px; justify-self: start; order: -1; }
  .sec { padding-top: 56px; padding-bottom: 56px; }
  h2 { font-size: 26px; margin-bottom: 22px; }
  .flow li { grid-template-columns: 1fr; gap: 4px; }
  .features { grid-template-columns: 1fr; gap: 24px; }
}
@media (prefers-reduced-motion: reduce) { .shutter { animation: none; } }
</style>
