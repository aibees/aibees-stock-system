<template>
    <div id="sector-stocks">
        <BrandHeader :title="title" back="/home#sector-rank" />

        <main class="ss-main">
            <section class="ss-sum" aria-label="업종 요약">
                <p class="ss-market">{{ marketLabel }}<template v-if="sector?.parent_name"> · {{ sector.parent_name }}</template></p>
                <p v-if="sector" class="ss-rate" :class="clsOf(sector.chg_rate)">{{ rateText(sector.chg_rate) }}</p>
                <p v-if="sector" class="ss-meta">
                    {{ sector.stock_count }}종목 · <span class="up">상승 {{ sector.up_count ?? 0 }}</span>
                    · <span class="down">하락 {{ sector.down_count ?? 0 }}</span>
                    <template v-if="sector.market_cap"> · 시가총액 {{ formatCapShort(sector.market_cap) }}</template>
                </p>
                <p v-if="basisText" class="ss-basis">{{ basisText }}</p>
            </section>

            <section class="ss-list-sec" aria-labelledby="ss-list-title">
                <div class="ss-head">
                    <h2 id="ss-list-title">종목</h2>
                    <div class="ss-sort" role="group" aria-label="정렬">
                        <button v-for="s in SORTS" :key="s.key" type="button" :class="{ on: sortKey === s.key }"
                            :aria-pressed="sortKey === s.key ? 'true' : 'false'" @click="sortKey = s.key">{{ s.label }}</button>
                    </div>
                </div>

                <div v-if="isLoading" class="ss-skel" aria-busy="true" aria-label="불러오는 중"><i v-for="n in 8" :key="n"></i></div>
                <p v-else-if="failed" class="ss-empty">업종 정보를 불러오지 못했어요.</p>
                <p v-else-if="!rows.length" class="ss-empty">이 업종에 종목이 없어요.</p>
                <ol v-else class="ss-list">
                    <li v-for="(st, i) in rows" :key="st.stock_code">
                        <button type="button" class="ss-row" :aria-label="`${st.stock_name} 종목 보기`" @click="goToStock(st)">
                            <span class="who">
                                <span class="name-line">
                                    <span class="rank">{{ i + 1 }}</span>
                                    <span class="name">{{ st.stock_name }}</span>
                                </span>
                                <span class="code">{{ st.stock_code }}<template v-if="st.market_cap"> · {{ formatCapShort(st.market_cap) }}</template></span>
                            </span>
                            <span class="px">
                                <b class="price">{{ st.close != null ? formatNumber(st.close) : '–' }}</b>
                                <span class="chg" :class="clsOf(st.chg_rate)">{{ rateText(st.chg_rate) }}</span>
                            </span>
                        </button>
                    </li>
                </ol>
            </section>
        </main>
    </div>
</template>

<script setup>
/**
 * 업종별 종목 리스트(2026-12-04). 홈 > 시장 > 오늘의 업종 순위에서 업종을 누르면 온다.
 *   GET /api/v1/stocks/sectors/<KOSPI|KOSDAQ>/<sector_cd>  (비로그인 허용, 비밀상회 업종 화면 펼침과 같은 응답)
 *   주소: /sector/<market>/<sector_cd> — 정적 라우트라 메뉴 권한과 무관하게 비로그인도 연다(authPaths.GUEST_PREFIXES).
 *   종목을 누르면 종목 상세(/stock/info) — 로그인 전용이라 비로그인은 가드가 로그인으로 보냈다가 돌려보낸다.
 */
import BrandHeader from '../common/comp/BrandHeader.vue';
import aibeesApi from '@scripts/aibeesApi.js';
import { formatNumber, numOrNull } from '@scripts/stockSignals.js';
import { formatCapShort, shortYmd } from '@scripts/marketFormat.js';

const route = useRoute();
const router = useRouter();

const MARKET_LABEL = { KOSPI: '코스피', KOSDAQ: '코스닥' };
const SORTS = [
    { key: 'cap', label: '시가총액순' },
    { key: 'rate', label: '등락률순' },
];

const market = computed(() => String(route.params.market || '').toUpperCase());
const sectorCd = computed(() => String(route.params.cd || ''));
const marketLabel = computed(() => MARKET_LABEL[market.value] ?? market.value);

const sector = ref(null);
const ymd = ref(null);
const isLoading = ref(true);
const failed = ref(false);
const sortKey = ref('cap');

// 응답이 오기 전에도 제목이 비지 않게 홈에서 넘긴 이름(query.name)을 먼저 쓴다
const title = computed(() => sector.value?.sector_name || route.query.name || '업종');
const basisText = computed(() => (ymd.value ? `${shortYmd(ymd.value)} 종가 기준 · 등락률은 시가총액으로 묶어 계산` : ''));

const clsOf = (v) => {
    const n = numOrNull(v);
    return n === null || n === 0 ? 'flat' : (n > 0 ? 'up' : 'down');
};
const rateText = (v) => {
    const n = numOrNull(v);
    return n === null ? '–' : `${n > 0 ? '+' : (n < 0 ? '−' : '')}${Math.abs(n).toFixed(2)}%`;
};

// 서버는 시가총액 큰 순으로 준다. 등락률순은 값 없는 종목을 뒤로.
const rows = computed(() => {
    const list = sector.value?.stocks ?? [];
    if (sortKey.value === 'cap') return list;
    return [...list].sort((a, b) => {
        const va = numOrNull(a.chg_rate), vb = numOrNull(b.chg_rate);
        if (va === null || vb === null) return va === null ? (vb === null ? 0 : 1) : -1;
        return vb - va;
    });
});

let seq = 0;
const load = async () => {
    const my = ++seq;
    isLoading.value = true;
    failed.value = false;
    try {
        const { data } = await aibeesApi.get(`/api/v1/stocks/sectors/${market.value}/${sectorCd.value}`);
        if (my !== seq) return;
        sector.value = data?.data?.sector ?? null;
        ymd.value = data?.data?.ymd ?? null;
        failed.value = !sector.value;
    } catch (e) {
        if (my !== seq) return;
        console.error('[sector] 업종 종목 조회 실패', e);
        failed.value = true;
    } finally {
        if (my === seq) isLoading.value = false;
    }
};

const goToStock = (st) => router.push({ path: '/stock/info', query: { stock_code: st.stock_code, stock_name: st.stock_name } });

watch(() => [market.value, sectorCd.value], load, { immediate: true });
</script>

<style scoped lang="scss">
@use '@@/_home-tokens.scss' as *;

button { font: inherit; letter-spacing: inherit; }

#sector-stocks {
    min-height: 100vh;
    background: $card;
    color: $ink;
    text-align: left;
    font-family: $font-body;
    font-variant-numeric: tabular-nums;
    letter-spacing: -0.2px;
    -webkit-font-smoothing: antialiased;
}
.ss-main { max-width: 640px; margin: 0 auto; padding-bottom: 32px; }

.up { color: $up; }
.down { color: $down; }

/* ── 요약: 시장 · 등락률(크게) · 종목 수 ── */
.ss-sum {
    padding: 4px $pad-x 20px;
    border-bottom: $band-h solid $band;
    p { margin: 0; }
}
.ss-market { font-size: 14px; color: $sub; }
.ss-rate { margin-top: 4px !important; font-size: 28px; font-weight: 800; letter-spacing: -0.6px; color: $sub-ink; &.up { color: $up; } &.down { color: $down; } }
.ss-meta { margin-top: 6px !important; font-size: 14px; color: $sub-ink; }
.ss-basis { margin-top: 4px !important; font-size: 12px; color: $sub; }

/* ── 종목 목록 ── */
.ss-list-sec { padding: $sec-pt $pad-x 0; }
.ss-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    margin-bottom: 4px;
    h2 { margin: 0; font-size: 20px; font-weight: 700; letter-spacing: -0.5px; }
}
.ss-sort {
    display: flex;
    gap: 12px;
    button {
        min-height: 32px;
        padding: 0;
        border: 0;
        background: transparent;
        color: $sub;
        font-size: 14px;
        cursor: pointer;
        &.on { color: $ink; font-weight: 700; }
    }
}

.ss-list { margin: 0; padding: 0; list-style: none; }
.ss-list li + li { border-top: 1px solid $line-soft; }
.ss-row {
    width: 100%;
    min-height: $row-h + 8px;
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto;
    column-gap: 12px;
    align-items: center;
    padding: 10px 0;
    border: 0;
    border-radius: 0;
    background: transparent;
    color: inherit;
    text-align: left;
    cursor: pointer;
    -webkit-tap-highlight-color: transparent;
    &:active { background: $bg; }
}
.who { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.name-line { display: flex; align-items: baseline; gap: 10px; min-width: 0; }
.rank { flex: none; min-width: 18px; font-size: 15px; font-weight: 700; color: $amber-700; }
.name { font-size: 16px; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.code { padding-left: 28px; font-size: 12px; color: $sub; }
.px { display: flex; flex-direction: column; align-items: flex-end; gap: 2px; }
.price { font-size: 16px; font-weight: 700; }
.chg { font-size: 13px; font-weight: 600; color: $sub; &.up { color: $up; } &.down { color: $down; } }

.ss-empty { margin: 0; padding: 40px 0; text-align: center; font-size: 14px; color: $sub; }
.ss-skel { padding-top: 8px; i { display: block; height: 52px; margin-bottom: 8px; border-radius: 8px; background: $bg; animation: ss-pulse 1.6s infinite ease-in-out; } }
@keyframes ss-pulse { 50% { opacity: .55; } }
@media (prefers-reduced-motion: reduce) { .ss-skel i { animation: none; } }
</style>
