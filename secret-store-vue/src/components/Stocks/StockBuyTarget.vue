<template>
    <div id="stock-buy-target">
        <BrandHeader :title="title" back="/menu" />

        <div class="contents">
            <section class="head-desc">
                <div class="head-actions">
                    <div class="date-picker-trigger" @click="openDatePicker">
                        <svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none"
                            stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                            <rect x="3" y="4" width="18" height="18" rx="2" ry="2"></rect>
                            <line x1="16" y1="2" x2="16" y2="6"></line>
                            <line x1="8" y1="2" x2="8" y2="6"></line>
                            <line x1="3" y1="10" x2="21" y2="10"></line>
                        </svg>
                        <span class="date-value">{{ dateLabel }}</span>
                        <input type="date" ref="dateInput" class="hidden-input" v-model="selectedDate"
                            @change="handleDateChange" />
                    </div>
                </div>
            </section>

            <!-- ── 베이직 · 프리미엄: 각각 자기 테이블에서 조회(2026-11-25, 정렬 조건 칩은 없앰) ──
                 베이직 = trade_buy_target_basic(기본 알고리즘) / 프리미엄 = trade_buy_target_stock(2파 종합순위, 워커가 사는 목록) -->
            <div ref="tabsEl" class="src-tabs" role="tablist" aria-label="추천 종류">
                <button v-for="t in TABS" :key="t.key" type="button" role="tab" class="src-tab" :data-tab="t.key"
                    :class="{ on: source === t.key }" :aria-selected="source === t.key ? 'true' : 'false'"
                    @click="selectSource(t.key)">
                    {{ t.label }}<CountUp v-if="tabCount(t.key) !== null" class="count" :value="tabCount(t.key)" />
                </button>
                <!-- 선택 밑줄: 새 탭으로 미끄러져 간다(useTabInk) -->
                <span class="src-ink" :style="inkStyle" aria-hidden="true"></span>
            </div>

            <section class="buy-target reco">
                <!-- 열 머리글: 아래 윗줄과 같은 칸 나눔(종목 | 현재가 | 봉) -->
                <div v-if="!isLoading && sortedData.length" class="reco-cols" aria-hidden="true">
                    <span class="c-who"></span>
                    <span class="c-px">{{ priceLabel }}</span>
                    <span class="c-candle"></span>
                </div>

                <div v-if="!isLoading && sortedData.length" class="reco-list">
                  <!-- 눌림목 구간종목은 게이트 통과 / 미통과 두 묶음, 그 밖의 탭은 묶음 하나(제목 없음) -->
                  <template v-for="g in groups" :key="g.key">
                    <div v-if="g.title" class="grp-head">
                        <span class="grp-title">{{ g.title }}</span><CountUp class="count" :value="g.rows.length" />
                        <span class="grp-desc">{{ g.desc }}</span>
                    </div>
                    <p v-if="g.title && !g.rows.length" class="grp-empty">{{ g.empty }}</p>
                    <div v-for="(r, idx) in g.rows" :key="r.item.stock_code ?? idx" class="reco-item">
                        <button type="button" class="reco-row" :class="{ open: expandedCode === r.item.stock_code }"
                            :aria-expanded="expandedCode === r.item.stock_code ? 'true' : 'false'"
                            @click="toggleRow(r.item.stock_code)">
                            <span class="who">
                                <span class="name-line">
                                    <span class="rank">{{ String(rankNumber(idx)).padStart(2, '0') }}</span>
                                    <span class="name">{{ r.item.stock_name }}</span>
                                    <span v-if="r.item.sector_name" class="sector">{{ r.item.sector_name }}</span>
                                </span>
                                <!-- 시가총액은 코드 옆에 짧게(펼치면 정확한 값·수급) -->
                                <span class="code">{{ r.item.stock_code }}<template v-if="r.capShort"> · {{ r.capShort }}</template></span>
                            </span>
                            <span class="px">
                                <span class="price">{{ formatNumber(r.item.close) }}</span>
                                <span class="chg" :class="r.chg.cls">
                                    <span class="chg-full">{{ r.chg.text }}</span>
                                    <span class="chg-short">{{ r.chgShort }}</span>
                                </span>
                            </span>
                            <!-- 최근 5개 봉(chart_data 마지막 5개, 맨 오른쪽 = 추천일). 차트 데이터가 없으면 그날 봉 1개 -->
                            <MiniCandles v-if="r.recentBars.length" class="candle" :bars="r.recentBars" />
                            <DayCandle v-else mini class="candle" :open="r.item.open" :high="r.item.high" :low="r.item.low"
                                :close="r.item.close" :close-label="priceLabel" />
                            <!-- 7개 조건: 윗줄 아래 전체 폭 한 줄로 "이름 + 충족/미달" (✓ 기호 대신 글자 — 가독성 피드백 2026-10-11) -->
                            <!-- 눌림목 구간종목: 2파 신호 수치 4칸 + 게이트 결과 한 줄 -->
                            <span v-if="source === 'wave2'" class="conds w2">
                                <span v-for="f in r.w2" :key="f.name" class="cond on">
                                    <span class="cond-name">{{ f.name }}</span>
                                    <span class="cond-state">{{ f.value }}</span>
                                </span>
                            </span>
                            <span v-if="source === 'wave2'" class="gate-line" :class="{ pass: r.item.gate_pass === 'Y' }">
                                <template v-if="String(r.item.gate_note || '').startsWith('빠짐')">빠진 이유 {{
                                    r.item.gate_note.replace(/^빠짐\s*·\s*/, '') }}</template><template
                                    v-else>게이트 {{ r.item.gate_note || (r.item.gate_pass === 'Y' ? '통과' : '미통과') }}</template><template
                                    v-if="r.item.composite_rank_no"> · 프리미엄 {{ r.item.composite_rank_no }}위</template>
                            </span>
                            <span v-else class="conds" :aria-label="`조건 ${r.summary.pass}/${r.summary.total} 충족`">
                                <span v-for="c in r.summary.rows" :key="c.key" class="cond" :class="{ on: c.pass }">
                                    <span class="cond-name">{{ COND_NAMES[c.key] ?? c.head }}</span>
                                    <span class="cond-state">{{ c.pass ? '충족' : '미달' }}</span>
                                </span>
                            </span>
                            <!-- 펼침 안내: 누르면 아래에 수급·밸류·조건 상세가 열린다(줄 전체가 버튼) -->
                            <span class="more-hint" aria-hidden="true">
                                {{ expandedCode === r.item.stock_code ? '접기' : '상세보기' }}
                                <svg class="more-chev" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor"
                                    stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><path d="M6 9l6 6 6-6"></path></svg>
                            </span>
                        </button>

                        <div v-if="expandedCode === r.item.stock_code" class="reco-detail">
                            <!-- 수급·밸류 요약(펼침 맨 위): 조건 줄과 같은 칸 모양. 수급은 추천일 이하 최근 영업일, PER/PBR 은 추천일 배치 시점 -->
                            <div class="facts">
                                <span v-for="f in r.facts" :key="f.name" class="fact">
                                    <span class="cond-name">{{ f.name }}</span>
                                    <span class="fact-value" :class="f.cls">{{ f.value }}</span>
                                </span>
                            </div>
                            <!-- 시가총액 · 수급: 추천일 이하 가장 최근 영업일 기준. 순매수=빨강 / 순매도=파랑 -->
                            <div v-if="r.market" class="mk">
                                <div class="mk-head">
                                    <span class="mk-title">시가총액 · 수급</span>
                                    <span v-if="r.market.dateLabel" class="mk-date">{{ r.market.dateLabel }} 종가·순매수 기준</span>
                                </div>
                                <ul class="mk-list">
                                    <li v-if="r.item.market_cap != null" class="mk-row">
                                        <span class="mk-label">시가총액</span>
                                        <span class="mk-value">{{ formatEok(r.item.market_cap) }}</span>
                                    </li>
                                    <li v-for="f in r.market.flows" :key="f.label" class="mk-row">
                                        <span class="mk-label">{{ f.label }}</span>
                                        <span class="mk-value" :class="signClass(f.amt)">
                                            {{ formatNetAmt(f.amt) }}<span v-if="f.qty != null" class="mk-qty">{{ formatNetQty(f.qty) }}</span>
                                        </span>
                                    </li>
                                </ul>
                            </div>
                            <!-- 눌림목 구간종목: 게이트 판정 근거 -->
                            <ul v-if="source === 'wave2'" class="cs-list">
                                <li v-for="c in r.gateRows" :key="c.label" class="cs-row" :class="{ off: !c.pass }">
                                    <span class="cs-label">{{ c.label }}</span>
                                    <span class="cs-value">{{ c.value }}</span>
                                    <span class="cs-state">{{ c.pass ? '충족' : '미달' }}</span>
                                </li>
                            </ul>
                            <!-- 조건 목록(홈과 같은 모양): 거래량 두 줄은 실제 수치 -->
                            <ul v-else class="cs-list">
                                <li v-for="c in r.summary.rows" :key="c.key" class="cs-row" :class="{ off: !c.pass }">
                                    <span class="cs-label">{{ detailLabel(c.label) }}</span>
                                    <span class="cs-value">{{ isStatusText(c.value) ? '' : c.value }}</span>
                                    <span class="cs-state">{{ c.pass ? '충족' : '미달' }}</span>
                                </li>
                            </ul>
                            <!-- 점수가 아직 없으면(장 마감 후 산출) 칸 자체를 숨긴다 -->
                            <div v-if="hasValue(r.item.score)" class="score-line">종합 점수 <b>{{ numOrNull(r.item.score) }}</b> / 100</div>

                            <div class="rd-actions">
                                <button type="button" class="btn-outline strong" @click="goToStockInfo(r.item.stock_code, r.item.stock_name)">AI 분석</button>
                                <button type="button" class="btn-outline" @click="toggleChart(r.item.stock_code)">
                                    {{ expandedCharts.has(r.item.stock_code) ? '차트 접기' : '차트' }}
                                </button>
                            </div>

                            <!-- 간이 차트: 최근 120영업일 봉차트 + 20/60/120일선 -->
                            <div v-if="expandedCharts.has(r.item.stock_code) && r.item.chart_data && r.item.chart_data.length" class="mini-chart">
                                <div class="mini-chart-head">
                                    <div class="mini-legend">
                                        <span class="leg-item" style="--c:#efa55b">MA20</span>
                                        <span class="leg-item" style="--c:#8bb400">MA60</span>
                                        <span class="leg-item" style="--c:#01b6f3">MA120</span>
                                    </div>
                                    <button type="button" class="mini-chart-detail" @click="goToChart(r.item.stock_code)">자세히보기 ›</button>
                                </div>
                                <div class="mini-chart-canvas">
                                    <CandlestickChart :chartData="buyTargetCandleData(r.item)" :extraOptions="miniCandleOptions" />
                                </div>
                            </div>
                        </div>
                    </div>
                  </template>
                </div>

                <div v-else-if="isLoading" class="reco-list">
                    <div class="skeleton-row" v-for="n in 4" :key="n"></div>
                </div>

                <div v-else class="empty-box">
                    <p v-if="source === 'premium'">이 날짜에는 프리미엄 추천이 없어요. 시장 상황에 따라 매수를 쉬는 날일 수 있어요.</p>
                    <p v-else-if="source === 'wave2'">이 날짜에는 눌림목 구간종목(2파 신호)이 없어요.</p>
                    <p v-else>분석된 데이터가 없습니다. 날짜를 변경해 보세요.</p>
                </div>
            </section>
        </div>
    </div>
</template>

<script setup>
// 미니 봉차트는 chart.js·luxon·hammer 묶음(수백 KB)을 쓴다 → 비동기 컴포넌트로 받아 목록 글자가 먼저 뜨게 한다.
const CandlestickChart = defineAsyncComponent(() => import('../common/comp/CandlestickChart.vue'));
import { buyTargetCandleData, miniCandleOptions } from '@scripts/miniCandle.js';
import aibeesApi from '@scripts/aibeesApi.js';
import { recoLevel } from '@scripts/useAccess.js';
import { useTabInk } from '@scripts/useTabInk.js';
import CountUp from '../common/comp/CountUp.vue';
import {
    numOrNull, formatNumber, hasValue, changeInfo, conditionSummary,
    kstNowParts, isMarketOpenNow, weekdayKo, toYmdString, getLatestBatchDate,
} from '@scripts/stockSignals.js';
import {
    formatEok, formatCapShort, formatNetAmt, formatNetAmtShort, formatNetQty, formatRatio, signClass, shortYmd,
} from '@scripts/marketFormat.js';

const router = useRouter();
const title = ref('매수추천');

const goToStockInfo = (stock_code, stock_name) => {
    // ymd: 상세 화면이 같은 날짜의 매수타겟 행(근거·재무·조건)을 찾는 데 쓴다.
    router.push({ path: '/stock/info', query: { stock_code, stock_name, ymd: selectedDate.value.replaceAll('-', '') } });
};
const goToChart = (stock_code) => {
    router.push({ path: '/stock/chart', query: { code: stock_code } });
};
const resultData = ref([]);
const isLoading = ref(true);

/* ── 기준일: 가장 최신 배치 데이터가 있는 날(KST) / 장중 여부는 홈과 같은 규칙 ── */
const nowKst = ref(kstNowParts());
let clock = null;
const selectedDate = ref(getLatestBatchDate());
const dateInput = ref(null);

const todayDash = computed(() => toYmdString(nowKst.value.year, nowKst.value.month, nowKst.value.day));
const marketState = computed(() =>
    selectedDate.value === todayDash.value && isMarketOpenNow(nowKst.value) ? 'live' : 'closed');
const priceLabel = computed(() => (marketState.value === 'live' ? '현재가' : '종가'));
const dateLabel = computed(() => {
    const [y, m, d] = selectedDate.value.split('-');
    return `${y}.${m}.${d} (${weekdayKo(selectedDate.value)})`;
});

onMounted(async () => {
    clock = setInterval(() => { nowKst.value = kstNowParts(); }, 30 * 1000);
    loadTabCounts();
    await getStockMainData();
});
onBeforeUnmount(() => clearInterval(clock));

const getStockMainData = async () => {
    isLoading.value = true;
    try {
        // 탭마다 자기 테이블만 읽는다(비밀 API /buy-target/table — router_stocks.py)
        const searchParam = { ymd: selectedDate.value.replaceAll('-', ''), source: source.value };
        const { data } = await aibeesApi.get('/api/v1/stocks/buy-target/table', { params: searchParam });
        resultData.value = Array.isArray(data?.data) ? data.data : [];
        tabCounts.value = { ...tabCounts.value, [searchParam.source]: resultData.value.length };
    } catch (e) {
        console.error(e);
        resultData.value = [];
    }
    finally {
        isLoading.value = false;
    }
};

/* ── 탭 옆 종목 수(2026-12-20): 선택 안 된 탭도 그 날짜 종목 수를 보여준다 ──
 * 다른 탭은 가벼운 목록(lite=1)으로 한 번씩 읽어 개수만 쓴다. 날짜가 바뀔 때 다시 센다.
 * 지금 탭은 화면에 그린 목록 길이를 그대로 쓴다(같은 응답이라 어긋나지 않는다). 못 읽은 탭은 숫자를 빼 둔다. */
const tabCounts = ref({});
let countSeq = 0;
const loadTabCounts = async () => {
    const seq = ++countSeq;
    const ymd = selectedDate.value.replaceAll('-', '');
    const counts = {};
    await Promise.all(TABS.value.filter(t => t.key !== source.value).map(async (t) => {
        try {
            const { data } = await aibeesApi.get('/api/v1/stocks/buy-target/table', { params: { ymd, source: t.key, lite: 1 } });
            counts[t.key] = Array.isArray(data?.data) ? data.data.length : null;
        } catch (e) {
            counts[t.key] = null;
        }
    }));
    // 날짜를 빨리 넘기면 늦게 온 이전 날짜 응답은 버린다. 지금 탭 값(getStockMainData 가 적음)은 지우지 않는다.
    if (seq === countSeq) tabCounts.value = { ...tabCounts.value, ...counts };
};
const tabCount = (key) => {
    if (key === source.value && !isLoading.value) return sortedData.value.length;
    const n = tabCounts.value[key];
    return n === undefined ? null : n;
};

const handleDateChange = () => { tabCounts.value = {}; getStockMainData(); loadTabCounts(); };
const openDatePicker = () => dateInput.value?.showPicker();

/* ══════════════ 베이직 · 프리미엄 탭(2026-11-25) ══════════════
 * 정렬 조건 칩은 없앴다. 목록 순서는 각 테이블의 순위 그대로다.
 *   베이직   : rank_no 오름차순(기본 알고리즘 추천순위)
 *   프리미엄 : composite_rank_no 오름차순(2파 종합순위 — 워커가 사는 순서)
 * 프리미엄은 고급 단계 이상(RECO_ADVANCED·WORKER_USER)만 열린다 — 서버가 같은 기준으로 막고(403), 여기는 탭만 숨긴다.
 */
const route = useRoute();
const userLevel = computed(() => {
    if (import.meta.env.DEV) {   // 개발 중 미리보기 전용(?level=1|2|3)
        const q = Number(route.query.level);
        if (q >= 1 && q <= 3) return q;
    }
    return recoLevel();
});

// 눌림목 구간종목(2026-12-14) = 그날 2파 신호 전체. 그중 실전 게이트(변동성 상위 1/3·시장 폭 40%)를 통과해
// 순위가 붙은 종목이 프리미엄(워커가 사는 목록)이다. 프리미엄과 같은 열람 단계.
const TABS = computed(() => [
    { key: 'basic', label: '베이직' },
    ...(userLevel.value >= 2 ? [{ key: 'premium', label: '프리미엄' }, { key: 'wave2', label: '눌림목 구간종목' }] : []),
]);
const source = ref('basic');
const tabsEl = ref(null);
const { inkStyle, refresh: refreshInk } = useTabInk(tabsEl, () => source.value);
watch(TABS, refreshInk);   // 권한에 따라 탭이 늘면 밑줄 위치를 다시 잰다
const selectSource = (key) => {
    if (source.value === key) return;
    source.value = key;
    getStockMainData();
};

const RANK_KEY = { basic: 'rank_no', premium: 'composite_rank_no', wave2: null };   // wave2 는 서버 순서(게이트 통과 → 거래량 배수)
const sortNum = (v) => {
    if (v === null || v === undefined || v === '') return null;
    const n = Number(v);
    return Number.isNaN(n) ? null : n;
};
const sortedData = computed(() => {
    const key = RANK_KEY[source.value];
    if (!key) return [...resultData.value];
    return [...resultData.value].sort((a, b) => {
        const va = sortNum(a[key]);
        const vb = sortNum(b[key]);
        if (va === null && vb === null) return String(a.stock_code ?? '').localeCompare(String(b.stock_code ?? ''));
        if (va === null) return 1;      // 순위 없는 종목은 뒤
        if (vb === null) return -1;
        return va - vb;
    });
});
const rankNumber = (index) => index + 1;

// 좁은 화면용 등락: 기호 + 퍼센트만(절대값은 PC 폭에서만 보인다)
const shortChange = (chg) => {
    if (chg.pct === null) return '';
    const mark = chg.dir > 0 ? '▲' : (chg.dir < 0 ? '▼' : '–');
    return `${mark}${Math.abs(chg.pct).toFixed(2)}%`;
};

// 펼침 영역 '시가총액 · 수급' — 값이 하나도 없으면(수급 배치 전 등) 블록을 숨긴다
const marketInfo = (item) => {
    const flows = [
        { label: '외국인', amt: item.frgn_amt, qty: item.frgn_qty },
        { label: '기관',   amt: item.orgn_amt, qty: item.orgn_qty },
        { label: '개인',   amt: item.prsn_amt, qty: item.prsn_qty },
    ].filter(f => f.amt != null);
    if (item.market_cap == null && !flows.length) return null;
    return { flows, dateLabel: shortYmd(item.investor_ymd) };
};

// 목록 줄 오른쪽 미니 봉 개수 — chart_data(최근 120영업일)의 마지막 N개. 마지막 봉 = 추천일 봉
const RECENT_BARS = 5;

// 목록 줄 조건 이름 — 열 머리글 줄임말(거래/급증/BB …)보다 알아보기 쉬운 이름. 키는 conditionSummary rows.key
const COND_NAMES = {
    '거래제한': '거래량', '거래급등': '거래급증', 'MACD 크로스': 'MACD', 'OBV 크로스': 'OBV',
    'BB중심돌파': 'BB돌파', 'BB상단아래': '비과열', '중심선위': '20일선',
};
// conditionSummary 의 value 는 거래량 두 줄만 실제 수치, 나머지는 '충족'/'미충족' 문구 — 상태 칸과 겹치므로 숨긴다
const isStatusText = (v) => v === '충족' || v === '미충족';
// 상세 라벨 "거래량 기준 충족" 처럼 끝에 '충족'이 붙은 이름은 상태 칸(충족/미달)과 겹쳐 떼어 낸다
const detailLabel = (label) => String(label ?? '').replace(/\s*충족$/, '');

const rows = computed(() =>
    sortedData.value.map(item => {
        const chg = changeInfo(item);
        return {
            item, chg, chgShort: shortChange(chg), summary: conditionSummary(item),
            capShort: formatCapShort(item.market_cap), market: marketInfo(item),
            recentBars: (item.chart_data || []).slice(-RECENT_BARS),
            w2: source.value === 'wave2' ? w2Facts(item) : [],
            gateRows: source.value === 'wave2' ? gateRows(item) : [],
            facts: [
                // 수급은 고급 정보 — 기본 단계는 서버가 값을 주지 않으므로 칸도 그리지 않는다
                ...(userLevel.value >= 2 ? [
                    { name: '외국인', value: formatNetAmtShort(item.frgn_amt), cls: signClass(item.frgn_amt) },
                    { name: '기관',   value: formatNetAmtShort(item.orgn_amt), cls: signClass(item.orgn_amt) },
                ] : []),
                { name: 'PER',    value: formatRatio(item.per, { lossLabel: '적자' }), cls: '' },
                { name: 'PBR',    value: formatRatio(item.pbr), cls: '' },
            ],
        };
    }));

/* ── 눌림목 구간종목: 2파 신호 수치·게이트 근거 ── */
const fixed = (v, d = 2) => (numOrNull(v) === null ? '–' : Number(v).toFixed(d));
const pctText = (v, d = 0) => (numOrNull(v) === null ? '–' : `${(Number(v) * 100).toFixed(d)}%`);
const w2Facts = (it) => [
    { name: '거래량', value: numOrNull(it.vol_ratio) === null ? '–' : `${fixed(it.vol_ratio, 1)}배` },
    { name: '되돌림', value: fixed(it.retr) },
    { name: '고점까지', value: numOrNull(it.to_h1) === null ? '–' : `+${pctText(it.to_h1)}` },
    { name: '변동성', value: numOrNull(it.vol_pct) === null ? '–' : `상위 ${Math.max(1, Math.round((1 - Number(it.vol_pct)) * 100))}%` },
];
const GATE_MIN_VOL = 2 / 3, GATE_MIN_BREADTH = 0.4;   // 표시용 기준 문구(판정은 배치가 한 값 gate_pass 를 쓴다)
const gateRows = (it) => [
    { label: '시장 폭(종가 > 20일선 비율)', value: `${pctText(it.breadth)} · 기준 ${pctText(GATE_MIN_BREADTH)} 이상`,
      pass: numOrNull(it.breadth) === null || Number(it.breadth) >= GATE_MIN_BREADTH },
    { label: '20일 변동성 백분위', value: `${fixed(it.vol_pct)} · 기준 상위 1/3`,
      pass: numOrNull(it.vol_pct) !== null && Number(it.vol_pct) >= GATE_MIN_VOL - 1e-4 },
    { label: '1파 고점 이후', value: it.since_h1 != null ? `${it.since_h1}봉` : '–', pass: true },
    { label: '프리미엄 순위', value: it.composite_rank_no ? `${it.composite_rank_no}위` : '없음', pass: !!it.composite_rank_no },
];

const groups = computed(() => {
    if (source.value !== 'wave2') return [{ key: 'all', title: null, rows: rows.value }];
    // 2026-12-19: '빠짐 · …' = 2파 추세선은 돌파했지만 시총·거래량 배수 등 사전 조건에서 빠진 종목(배치가 이유를 적는다)
    const isMiss = (r) => String(r.item.gate_note || '').startsWith('빠짐');
    const pass = rows.value.filter(r => r.item.gate_pass === 'Y');
    const fail = rows.value.filter(r => r.item.gate_pass !== 'Y' && !isMiss(r));
    const miss = rows.value.filter(isMiss);
    return [
        { key: 'pass', title: '게이트 통과', rows: pass, desc: '프리미엄 후보',
          empty: '게이트를 통과한 종목이 없어요. 오늘은 매수를 쉬는 날이에요.' },
        { key: 'fail', title: '2파 신호', rows: fail, desc: '게이트 미통과',
          empty: '게이트에서 걸러진 종목이 없어요.' },
        { key: 'miss', title: '아깝게 빠진 종목', rows: miss, desc: '2파 돌파 · 조건 미달(이유 표시)',
          empty: '조건에서 빠진 2파 돌파 종목이 없어요.' },
    ];
});

/* ── 아코디언: 한 번에 하나만 펼침 ── */
const expandedCode = ref(null);
const toggleRow = (code) => { expandedCode.value = expandedCode.value === code ? null : code; };
watch([source, selectedDate], () => { expandedCode.value = null; });

/* ── 매수타겟 카드 간이차트 (최근 120영업일 봉차트 + 5/20/60/120일선) ──
 * 기본 숨김 — "차트보기" 버튼으로 종목별 개별 토글. ChartStock.vue(전체 차트 페이지)와
 * 동일한 CandlestickChart 컴포넌트·색상 배색을 재사용해 일관성을 맞춘다.
 */
const expandedCharts = ref(new Set());
const toggleChart = (code) => {
    const next = new Set(expandedCharts.value);
    next.has(code) ? next.delete(code) : next.add(code);
    expandedCharts.value = next;
};

</script>

<style scoped lang="scss">
// 양봉상회 디자인 토큰 (홈과 동일)

#stock-buy-target {
    min-height: 100vh;
    background: var(--sc-surface);
    color: var(--sc-text);
    text-align: left;
    font-family: 'Pretendard', 'IBM Plex Sans KR', -apple-system, 'Apple SD Gothic Neo', sans-serif;
    font-variant-numeric: tabular-nums;
}

.contents {
    max-width: 720px;
    margin: 0 auto;
    padding: 16px 16px 24px;
}

.head-desc { display: flex; margin-bottom: 12px; }

/* ── Head Actions ── */
.head-actions {
    display: flex;
    align-items: center;
    gap: 10px;

    @media (max-width: 600px) {
        width: 100%;
    }
}

/* ── Date Picker ── */
.date-picker-trigger {
    position: relative;
    display: inline-flex;
    align-items: center;
    gap: 8px;
    padding: 0 14px;
    min-height: 44px;
    border-radius: 14px;
    border: 1px solid var(--sc-border-strong);
    background: var(--sc-surface);
    color: var(--sc-point-ink);
    font-size: 0.88rem;
    font-weight: 600;
    cursor: pointer;
    transition: border-color .15s;

    &:hover { border-color: var(--sc-point); }

    .date-value { color: var(--sc-point-ink); }

    .hidden-input {
        position: absolute;
        opacity: 0;
        width: 0;
        height: 0;
    }
}

/* ── 베이직 · 프리미엄 탭(2026-11-25): 글자 탭 + 밑줄. 선택된 탭 옆에 종목 수 ── */
.src-tabs {
    position: relative;   // .src-ink(선택 밑줄)의 기준
    overflow-x: auto;
    white-space: nowrap;
    scrollbar-width: none;
    display: flex;
    gap: 20px;
    margin-bottom: 12px;
    border-bottom: 1px solid var(--sc-border);
}
.src-tab {
    position: relative;
    height: 44px;
    padding: 0;
    border: 0;
    background: none;
    color: var(--sc-text-sub);
    font: inherit;
    font-size: 17px;
    font-weight: 600;
    cursor: pointer;
    -webkit-tap-highlight-color: transparent;
    .count { margin-left: 6px; color: var(--sc-point-ink); }
    transition: color .2s ease;
    &.on {
        color: var(--sc-text);
        font-weight: 700;
    }
}
/* 선택 밑줄(2026-12-20): 탭마다 따로 그리지 않고 하나를 두어 새 탭으로 미끄러지게 한다 */
.src-ink {
    position: absolute;
    left: 0;
    bottom: 0;
    height: 2px;
    border-radius: 2px;
    background: var(--sc-text);
    pointer-events: none;
    transition: transform .28s cubic-bezier(.2, .8, .2, 1), width .28s cubic-bezier(.2, .8, .2, 1);
    will-change: transform, width;
}
@media (prefers-reduced-motion: reduce) {
    .src-tab, .src-ink { transition: none !important; }
}

/* ── 정렬 (홈과 동일) ── */
.list-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin-bottom: 12px;

    h2 { margin: 0; font-size: 18px; font-weight: 700; }
    .count { color: var(--sc-point-ink); }
}
.list-tools { display: flex; align-items: center; gap: 4px; }
.dir-btn {
    width: 40px;
    height: 40px;
    border: 0;
    border-radius: 20px;
    background: var(--sc-border);
    color: var(--sc-point-ink);
    cursor: pointer;
    display: inline-flex;
    align-items: center;
    justify-content: center;
}

/* ── 컴팩트 리스트: 카드 없이 페이지 배경 위에 구분선으로만 나열 (홈과 동일) ── */
.reco-list {
    border-top: 1px solid var(--sc-border);
    display: flex;
    flex-direction: column;
}
.reco-item { border-bottom: 1px solid var(--sc-border); }
/* 눌림목 구간종목 묶음 제목(게이트 통과 / 2파 신호) */
.grp-head {
    display: flex;
    align-items: baseline;
    gap: 6px;
    padding: 18px 0 8px;
    border-bottom: 1px solid var(--sc-border);
    .grp-title { font-size: 15px; font-weight: 700; color: var(--sc-text); }
    .count { font-size: 15px; font-weight: 700; color: var(--sc-point-ink); }
    .grp-desc { font-size: 12px; color: var(--sc-text-sub); }
    &:first-child { padding-top: 6px; }
}
.grp-empty { margin: 0; padding: 16px 0; font-size: 13px; color: var(--sc-text-sub); border-bottom: 1px solid var(--sc-border); }

/* 줄 칸 나눔: 윗줄 = 종목 | 현재가 | 작은 봉, 아랫줄 = 7개 조건(전체 폭). 머리글(.reco-cols)은 윗줄과 같은 값. */
.reco {
    --px-w: 96px;            // 현재가 칸(좁은 화면: 등락은 퍼센트만)
    --candle-w: 35px;        // 미니 봉 5개(MiniCandles: 봉 4px, 간격 7px)
    --gap: 10px;
    @media (min-width: 640px) {
        --px-w: 132px;       // 넓은 화면: 등락 절대값까지
        --gap: 14px;
    }
}
.reco-row, .reco-cols {
    display: grid;
    grid-template-columns: minmax(0, 1fr) var(--px-w) var(--candle-w);
    column-gap: var(--gap);
    align-items: center;
}

.reco-cols {
    padding: 0 0 6px;
    font-size: 9px;
    font-weight: 600;
    color: var(--sc-text-sub);
    .c-px { text-align: right; }
    @media (min-width: 640px) { font-size: 12px; }
}

.reco-row {
    width: 100%;
    border: 0;
    background: transparent;
    padding: 14px 0;
    text-align: left;
    cursor: pointer;
    color: var(--sc-text);
    font-family: inherit;

    .rank { font-family: 'Do Hyeon', 'Pretendard', sans-serif; font-size: 17px; line-height: 1; color: var(--sc-point-ink); flex-shrink: 0; }
    .who { display: flex; flex-direction: column; gap: 3px; min-width: 0; }
    .name-line { display: flex; align-items: baseline; gap: 5px; min-width: 0; }    // 순위는 종목명 줄 안에
    // 좁은 칸이라 자르지 않고 최대 두 줄로 감싼다(한글 종목명은 띄어쓰기가 없어 글자 단위로 넘긴다)
    .name {
        font-size: 14px;
        font-weight: 600;
        line-height: 1.3;
        letter-spacing: -.2px;
        min-width: 0;
        overflow-wrap: anywhere;
        display: -webkit-box;
        -webkit-line-clamp: 2;
        -webkit-box-orient: vertical;
        overflow: hidden;
    }
    .code { font-size: 11px; color: var(--sc-text-sub); }
    .sector { font-size: 11px; color: var(--sc-text-sub); white-space: nowrap; flex-shrink: 0; }   // 업종(지수업종 중분류)

    // 7개 조건 — 윗줄 아래 전체 폭, 항상 7칸 1줄. 칸마다 이름 위 / 상태 아래, 칸 사이 옅은 세로선
    .conds {
        grid-column: 1 / -1;
        display: grid;
        grid-template-columns: repeat(7, minmax(0, 1fr));
        margin-top: 10px;
    }
    .cond {
        display: flex;
        flex-direction: column;
        align-items: center;
        gap: 3px;
        min-width: 0;
        padding: 2px 0;
        line-height: 1.2;
        text-align: center;
        & + .cond { border-left: 1px solid var(--sc-border); }                    // 칸 사이 옅은 구분선
    }
    .cond-name {
        max-width: 100%;
        font-size: 11px;
        letter-spacing: -.3px;
        color: var(--sc-text-sub);
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
        @media (max-width: 359px) { font-size: 10px; letter-spacing: -.5px; }
    }
    // 펼침 안내 — 조건 줄 아래 오른쪽. 펼치면 '접기' + 화살표 뒤집힘
    .more-hint {
        grid-column: 1 / -1;
        justify-self: end;
        display: inline-flex;
        align-items: center;
        gap: 3px;
        margin-top: 8px;
        font-size: 12px;
        font-weight: 600;
        color: var(--sc-point-ink);
    }
    .more-chev { transition: transform .15s ease; }
    &.open .more-chev { transform: rotate(180deg); }
    .conds.w2 { grid-template-columns: repeat(4, minmax(0, 1fr)); }
    .conds.w2 .cond-state { color: var(--sc-text); font-weight: 600; }
    // 게이트 결과 — 통과는 빨강 굵게, 미통과는 회색(뱃지 없이 글자색만)
    .gate-line {
        grid-column: 1 / -1;
        margin-top: 8px;
        font-size: 12px;
        color: var(--sc-text-mute);
        &.pass { color: var(--sc-up); font-weight: 700; }
    }
    .cond-state { font-size: 13px; font-weight: 400; color: var(--sc-text-mute); }    // 미달: 회색 보통
    .cond.on .cond-state { color: var(--sc-up); font-weight: 700; }               // 충족: 빨강 볼드

    .px { display: flex; flex-direction: column; align-items: flex-end; gap: 3px; min-width: 0; }
    .price { font-size: 15px; font-weight: 700; }
    .candle { justify-self: end; }
}

// 등락: 색뿐 아니라 ▲/▼ 기호를 함께 쓴다(넓은 화면은 절대값까지)
.chg {
    font-size: 12px;
    font-weight: 600;
    white-space: nowrap;
    .chg-full { display: none; }
    @media (min-width: 640px) {
        font-size: 13px;
        .chg-full { display: inline; }
        .chg-short { display: none; }
    }
    &.up   { color: var(--sc-up); }
    &.down { color: var(--sc-down); }
    &.flat { color: var(--sc-text-sub); }
}

.reco-detail {
    padding: 0 0 16px;
    display: flex;
    flex-direction: column;
    gap: 12px;
}

.score-line { font-size: 12px; color: var(--sc-text-sub); b { color: var(--sc-text); } }

// 수급·밸류 요약 — 펼침 영역 맨 위. 조건 줄과 같은 칸 모양(4칸), 아래쪽에 옅은 가로선
.facts {
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    padding-bottom: 10px;
    border-bottom: 1px solid var(--sc-border);
}
.fact {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 3px;
    min-width: 0;
    padding: 2px 0;
    line-height: 1.2;
    & + .fact { border-left: 1px solid var(--sc-border); }
}
.fact-value {
    max-width: 100%;
    font-size: 13px;
    font-weight: 600;
    color: var(--sc-text);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    &.up   { color: var(--sc-up); }      // 순매수
    &.down { color: var(--sc-down); }    // 순매도
}
.facts .cond-name { font-size: 11px; letter-spacing: -.3px; color: var(--sc-text-sub); white-space: nowrap; }

// 시가총액 · 수급 — 조건 목록과 같은 줄 리스트(카드·칩 없음). 등락은 글자색으로만
.mk {
    .mk-head {
        display: flex;
        align-items: baseline;
        justify-content: space-between;
        gap: 8px;
        padding-bottom: 6px;
    }
    .mk-title { font-size: 13px; font-weight: 700; color: var(--sc-text); }
    .mk-date  { font-size: 11px; color: var(--sc-text-sub); }
}
.mk-list { margin: 0; padding: 0; list-style: none; border-top: 1px solid var(--sc-border); }
.mk-row {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: 12px;
    padding: 9px 0;
    border-bottom: 1px solid var(--sc-border);
    font-size: 13px;

    .mk-label { color: var(--sc-text-sub); white-space: nowrap; }
    .mk-value {
        font-weight: 600;
        color: var(--sc-text);
        text-align: right;
        white-space: nowrap;
        &.up   { color: var(--sc-up); }
        &.down { color: var(--sc-down); }
    }
    .mk-qty { margin-left: 6px; font-size: 11px; font-weight: 400; color: var(--sc-text-sub); }
}

// 조건 목록 (홈과 같은 모양)
.cs-list { margin: 0; padding: 0; list-style: none; border-top: 1px solid var(--sc-border); }
.cs-row {
    display: grid;
    grid-template-columns: auto minmax(0, 1fr) auto;
    align-items: baseline;
    column-gap: 10px;
    padding: 9px 0;
    border-bottom: 1px solid var(--sc-border);
    font-size: 13px;

    .cs-state { font-weight: 700; color: var(--sc-up); white-space: nowrap; }      // 충족: 빨강 볼드
    .cs-label { font-weight: 600; color: var(--sc-text); white-space: nowrap; }
    .cs-value {
        justify-self: end;
        text-align: right;
        font-size: 12px;
        color: var(--sc-text);
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
        max-width: 100%;
    }
    &.off { .cs-label, .cs-value { color: var(--sc-text-sub); font-weight: 400; } .cs-state { color: var(--sc-text-mute); font-weight: 400; } }
}

.rd-actions { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
.btn-outline {
    min-height: 44px;
    border-radius: 10px;
    border: 1px solid var(--sc-border-strong);
    background: transparent;
    color: var(--sc-text);
    font-size: 14px;
    cursor: pointer;
    font-family: inherit;

    &.strong { border: 1.5px solid var(--sc-point); color: var(--sc-point-ink); font-weight: 600; }
}

.more-btn {
    min-height: 52px;
    border: 0;
    background: transparent;
    color: var(--sc-point-ink);
    font-size: 14px;
    font-weight: 600;
    cursor: pointer;
}

.skeleton-row { height: 72px; border-bottom: 1px solid var(--sc-border); background: color-mix(in srgb, var(--sc-border) 35%, transparent); animation: pulse 1.6s infinite ease-in-out; }
.empty-box { text-align: center; padding: 56px 0; color: var(--sc-text-sub); font-size: 14px; }

/* ── 간이 차트 ── */
.mini-chart {
    width: 100%;
    box-sizing: border-box;

    .mini-chart-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 6px; }
    .mini-legend { display: flex; gap: 8px; flex-wrap: wrap; }
    .leg-item {
        font-size: 11px;
        font-weight: 600;
        color: var(--sc-text-sub);
        display: flex;
        align-items: center;
        gap: 3px;
        &::before { content: ''; display: inline-block; width: 10px; height: 2px; background: var(--c); }
    }
    .mini-chart-detail {
        flex-shrink: 0;
        min-height: 32px;
        padding: 0 10px;
        border: 1px solid var(--sc-border-strong);
        border-radius: 8px;
        background: var(--sc-surface);
        color: var(--sc-point-ink);
        font-size: 12px;
        font-weight: 600;
        cursor: pointer;
        font-family: inherit;
    }
    .mini-chart-canvas { width: 100%; height: 220px; }
}

@keyframes pulse {
    0%, 100% { opacity: .5; }
    50%       { opacity: .9; }
}
</style>
