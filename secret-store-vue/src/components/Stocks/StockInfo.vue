<template>
    <div id="stock-analysis">
        <BrandHeader :title="title" />

        <div class="contents">
            <!-- 검색 섹션 -->
            <section class="search-section">
                <SAutoInput
                id="search-input"
                v-model:name="inputName"
                v-model:code="inputCode"
                @search="stockSearchHandler"
                width="100%" />
                <!-- 차트 이동은 하단 고정 바의 "차트 보기" 버튼이 맡는다 -->
            </section>

            <!-- 최근 검색(2026-12-08, 양봉상회와 같다): 종목을 열기 전 첫 화면에만. 계정에 저장, 최근 순 20개(stockSearchHistory.js · sql/stock/008).
                 한 줄: 종목명(길면 …) · 코드 · 지우기. 한 번 누르면 열릴 때까지 잠가 연타·더블클릭을 막는다. -->
            <section v-if="!stockDetail && searchHistoryLoaded" class="recent-section" aria-labelledby="recent-title">
                <div class="rc-head">
                    <h2 id="recent-title">최근 검색<small v-if="searchHistory.length">{{ searchHistory.length }}/20</small></h2>
                    <button v-if="searchHistory.length" type="button" class="rc-clear" @click="clearSearchHistory">전체 지우기</button>
                </div>
                <ul v-if="searchHistory.length" class="rc-list">
                    <li v-for="r in searchHistory" :key="r.stock_code">
                        <button type="button" class="rc-row" :aria-busy="openingCode === r.stock_code ? 'true' : 'false'"
                            @click="openFromHistory(r)" @dblclick.prevent>
                            <span class="rc-name">{{ r.stock_name }}</span>
                            <span class="rc-code">{{ r.stock_code }}</span>
                        </button>
                        <button type="button" class="rc-del" :aria-label="`${r.stock_name} 기록 지우기`"
                            @click="removeSearchHistory(r.stock_code)">✕</button>
                    </li>
                </ul>
                <p v-else class="rc-empty">검색한 종목이 여기에 쌓여요. 최근 20개까지 보여 드려요.</p>
            </section>

            <transition name="fade-slide">
                <div v-if="stockDetail" class="body-box">

                    <!-- ═══ 종목 요약 헤더: 이름/코드 + (추천 행이 있으면) 현재가·등락·장 상태 ═══ -->
                    <section class="stock-head">
                        <div class="sh-who">
                            <span class="sh-name">{{ item?.stock_name || stockDetail.name }}</span>
                            <span class="sh-code">{{ stockDetail.code }}</span>
                        </div>
                        <div v-if="item" class="sh-px">
                            <span class="sh-price">{{ formatNumber(item.close) }}</span>
                            <span class="sh-chg" :class="chg.cls">{{ chg.text }}</span>
                        </div>
                        <div v-if="item" class="sh-status" :class="status.state"><i class="dot"></i>{{ status.label }}</div>
                    </section>

                    <!-- ═══ 탭: 분석내용(재무+조건) / AI 견해 ═══ -->
                    <div class="tabs" role="tablist" aria-label="종목 상세">
                        <button v-for="t in TABS" :key="t.key" type="button" role="tab" class="tab-btn"
                            :class="{ on: tab === t.key }" :aria-selected="tab === t.key ? 'true' : 'false'" @click="tab = t.key">
                            {{ t.label }}
                        </button>
                    </div>

                    <!-- ───────────── AI 견해 탭(기업개요·테마·뉴스·추천 이력) ───────────── -->
                    <div v-show="tab === 'basis'" class="tab-panel" role="tabpanel">

                    <!-- ① 기업개요 + 재무현황 (버튼 갱신, 실적발표월만) -->
                    <section class="ai-result-section">
                        <div class="section-header">
                            <span class="section-title">기업개요 · 재무현황</span>
                            <span v-if="overview" class="token-info">{{ formatUpdatedAt(overview.updated_at) }} 업데이트</span>
                            <button type="button" class="ai-refresh-btn" :disabled="overviewButtonDisabled" @click="refreshOverview">
                                {{ overviewButtonLabel }}
                            </button>
                        </div>
                        <div class="ai-result-body compact">
                            <p v-if="jobErrors.overview" class="ai-job-error">{{ jobErrors.overview }}</p>
                            <div v-if="overviewHtml" class="markdown-body" v-html="overviewHtml" />
                            <div v-else-if="overviewLoading || overviewRefreshing || isActiveJob(jobs.overview)" class="ai-loading">
                                <div class="loading-dots"><span></span><span></span><span></span></div>
                                <span class="loading-label">{{ isActiveJob(jobs.overview) ? JOB_WAIT_TEXT : '불러오는 중입니다…' }}</span>
                            </div>
                            <div v-else class="ai-empty">아직 생성된 내용이 없습니다. 새로고침을 눌러주세요.</div>
                        </div>
                    </section>

                    <!-- 봉 모양: 매수추천 펼침 행과 같은 DayCandle(그날 시/고/저/종 + 거래량, 장중엔 '현재가') -->
                    <section v-if="item" class="ai-result-section">
                        <div class="section-header">
                            <span class="section-title">봉 모양</span>
                            <span class="token-info">{{ itemDateLabel }} 기준</span>
                        </div>
                        <DayCandle class="flat-candle" :open="item.open" :high="item.high" :low="item.low" :close="item.close"
                            :volume="item.volume" :close-label="status.state === 'live' ? '현재가' : '종가'" />
                    </section>

                    <!-- 충족한 신호: 칩 나열 대신 체크 + 이름 + 한 줄 설명의 목록(전체 조건은 분석내용 탭) -->
                    <section v-if="item" class="ai-result-section">
                        <div class="section-header">
                            <span class="section-title">충족한 신호</span>
                            <span class="sig-count"><b>{{ cond.pass }}</b> / {{ cond.total }}</span>
                        </div>
                        <ul v-if="passedSignals.length" class="sig-list">
                            <li v-for="r in passedSignals" :key="r.label">
                                <span class="sig-mark" aria-hidden="true">✓</span>
                                <div class="sig-body">
                                    <div class="sig-name">{{ r.short }}</div>
                                    <div class="sig-desc">{{ r.desc }}</div>
                                </div>
                            </li>
                        </ul>
                        <p v-else class="muted">아직 충족한 신호가 없어요. 전체 조건은 분석내용 탭에서 볼 수 있어요.</p>
                    </section>
                    <section v-else-if="itemLoaded" class="ai-result-section">
                        <p class="muted">이 날짜의 추천 목록에 없는 종목이라 차트 모양·신호 정보가 없어요.</p>
                    </section>

                    <!-- ② 현재 테마 (버튼 갱신, 주 1회 권장) -->
                    <section class="ai-result-section">
                        <div class="section-header">
                            <span class="section-title">현재 테마</span>
                            <span v-if="theme" class="token-info">{{ formatUpdatedAt(theme.updated_at) }} 업데이트</span>
                            <button type="button" class="ai-refresh-btn" :disabled="themeButtonDisabled" @click="refreshTheme">
                                {{ themeButtonLabel }}
                            </button>
                        </div>
                        <div class="ai-result-body compact">
                            <p v-if="jobErrors.theme" class="ai-job-error">{{ jobErrors.theme }}</p>
                            <div v-if="themeHtml" class="markdown-body" v-html="themeHtml" />
                            <div v-else-if="themeLoading || themeRefreshing || isActiveJob(jobs.theme)" class="ai-loading">
                                <div class="loading-dots"><span></span><span></span><span></span></div>
                                <span class="loading-label">{{ isActiveJob(jobs.theme) ? JOB_WAIT_TEXT : '불러오는 중입니다…' }}</span>
                            </div>
                            <div v-else class="ai-empty">아직 생성된 내용이 없습니다. 새로고침을 눌러주세요.</div>
                        </div>
                    </section>

                    <!-- ③ 최근 공시·뉴스 (자동, 2시간 캐시) -->
                    <section class="ai-result-section">
                        <div class="section-header">
                            <span class="section-title">최근 공시 · 뉴스</span>
                            <span v-if="isActiveJob(jobs.news)" class="token-info">새 소식 확인 중…</span>
                            <span v-else-if="news" class="token-info">{{ formatUpdatedAt(news.updated_at) }} 업데이트</span>
                        </div>
                        <div class="ai-result-body compact">
                            <div v-if="newsHtml" class="markdown-body" v-html="newsHtml" />
                            <div v-else-if="newsLoading || isActiveJob(jobs.news)" class="ai-loading">
                                <div class="loading-dots"><span></span><span></span><span></span></div>
                                <span class="loading-label">뉴스 확인 중입니다…</span>
                            </div>
                            <div v-else class="ai-empty">{{ jobErrors.news || '확인된 뉴스가 없습니다.' }}</div>
                        </div>
                    </section>

                    <!-- ② 최근 분기 실적 -->
                    <!-- <section class="quarterly-section">
                        <div class="section-header">
                            <span class="section-title">최근 분기 실적</span>
                            <span class="section-unit">단위: 억원</span>
                        </div>
                        <div class="quarterly-table">
                            <div class="qt-row qt-head">
                                <div class="qt-cell label-col"></div>
                                <div class="qt-cell" v-for="q in quarterlyResults" :key="q.quarter">{{ q.quarter }}</div>
                            </div>
                            <div class="qt-row">
                                <div class="qt-cell label-col">매출액</div>
                                <div class="qt-cell num" v-for="q in quarterlyResults" :key="'rev-' + q.quarter">
                                    {{ q.revenue }}
                                </div>
                            </div>
                            <div class="qt-row">
                                <div class="qt-cell label-col">영업이익</div>
                                <div class="qt-cell num" v-for="q in quarterlyResults" :key="'op-' + q.quarter">
                                    <span :class="profitClass(q.operatingProfit)">{{ q.operatingProfit }}</span>
                                </div>
                            </div>
                            <div class="qt-row last">
                                <div class="qt-cell label-col">당기순이익</div>
                                <div class="qt-cell num" v-for="q in quarterlyResults" :key="'np-' + q.quarter">
                                    <span :class="profitClass(q.netProfit)">{{ q.netProfit }}</span>
                                </div>
                            </div>
                        </div>
                    </section> -->

                    <!-- ③ 추천 성과 추적 (최근 1달 이내 추천된 경우) -->
                    <section class="rec-section" v-if="recommendationData?.rec_record && recommendationData?.now_record && recommendationData?.max_record">
                        <div class="section-header">
                            <span class="section-title">추천 성과 추적</span>
                            <span class="rec-date-badge">추천일 {{ recommendationData.rec_record.ymd }}</span>
                        </div>
                        <div class="rec-grid">
                            <div class="rec-card base-card">
                                <span class="rec-label">추천당시 종가 {{ recommendationData.rec_record.ymd }}</span>
                                <span class="rec-price">{{ formatNumber(recommendationData.rec_record.close) }}<em>원</em></span>
                                <span class="rec-rate-badge neutral">기준가</span>
                            </div>
                            <div class="rec-card">
                                <span class="rec-label">현재 종가 {{ recommendationData.now_record.ymd }}</span>
                                <span class="rec-price">{{ formatNumber(recommendationData.now_record.close) }}<em>원</em></span>
                                <span class="rec-rate-badge" :class="rateClass(recommendationData.now_record.rate)">
                                    {{ formatRate(recommendationData.now_record.rate) }}
                                </span>
                            </div>
                            <div class="rec-card high-card">
                                <span class="rec-label">추천 후 최고가 {{ recommendationData.max_record.ymd }}</span>
                                <span class="rec-price">{{ formatNumber(recommendationData.max_record.close) }}<em>원</em></span>
                                <span class="rec-rate-badge" :class="rateClass(recommendationData.max_record.rate)">
                                    {{ formatRate(recommendationData.max_record.rate) }}
                                </span>
                            </div>
                        </div>
                    </section>

                    </div><!-- /AI 견해 탭 -->

                    <!-- ───────────── 분석내용 탭: 재무 + 조건 ───────────── -->
                    <div v-show="tab === 'analysis'" class="tab-panel" role="tabpanel">
                        <section class="an-section">
                            <!-- 기준: PER·PBR 은 현재가 ÷ 결산 EPS/BPS, ROE·증가율은 그 결산 기준(KIS 재무비율) -->
                            <div class="an-head">
                                <h3 class="an-title">재무</h3>
                                <span v-if="fin" class="an-basis">{{ fin.settle_ym || '-' }} 결산 · 한국투자증권</span>
                            </div>
                            <template v-if="fin">
                                <!-- 판별조건과 같은 체크 목록 — 저평가·적합(pass)이면 노란 체크 -->
                                <ul class="cond-list fin-list">
                                    <li v-for="r in finRows" :key="r.label" :class="{ ok: r.pass === true }">
                                        <span class="mark" aria-hidden="true">{{ r.pass === true ? '✓' : '–' }}</span>
                                        <div class="fin-body">
                                            <div class="fin-line">
                                                <span class="fin-label">{{ r.label }}</span>
                                                <span class="fin-right">
                                                    <span class="fin-value">{{ r.value ?? '-' }}</span>
                                                    <span class="verdict" :class="r.pass === true ? 'ok' : (r.pass === false ? 'ng' : 'na')">{{ r.verdict }}</span>
                                                </span>
                                            </div>
                                            <span class="fin-desc">{{ r.desc }}</span>
                                        </div>
                                    </li>
                                </ul>
                            </template>
                            <p v-else-if="finError || jobErrors.finance" class="muted card-empty">
                                {{ finError || jobErrors.finance }} <button type="button" class="link-btn" @click="loadFin(stockDetail.code, true)">다시 시도</button>
                            </p>
                            <p v-else class="muted card-empty">{{ finPending ? '한국투자증권에서 재무 지표를 받는 중이에요…' : '불러오는 중입니다…' }}</p>
                        </section>

                        <section class="an-section">
                            <h3 class="an-title">판별조건</h3>
                            <template v-if="item">
                                <div class="cond-head">
                                    <strong>조건 충족 {{ cond.pass }}/{{ cond.total }}개</strong>
                                </div>
                                <ul class="cond-list">
                                    <li v-for="r in condRows" :key="r.label" :class="{ ok: r.pass }">
                                        <span class="mark" aria-hidden="true">{{ r.pass ? '✓' : '–' }}</span>
                                        <div class="cond-body">
                                            <div class="cond-name">{{ r.label }}<span class="cond-state">{{ r.pass ? '충족' : '미충족' }}</span></div>
                                            <div class="cond-desc">{{ r.desc }}</div>
                                        </div>
                                    </li>
                                </ul>
                                <!-- 점수는 장 마감 후 산출된다 — 값이 있을 때만 보여준다 -->
                                <p v-if="hasValue(item.score)" class="basis-note">종합 점수 {{ numOrNull(item.score) }} / 100</p>
                            </template>
                            <p v-else class="muted card-empty">{{ itemLoaded ? '이 날짜의 추천 목록에 없는 종목이라 판별조건 정보가 없어요.' : '불러오는 중입니다…' }}</p>
                        </section>
                    </div>

                    <p class="disclaimer">본 정보는 투자 권유가 아니며, 투자 판단의 책임은 투자자 본인에게 있습니다.</p>

                    <!-- ═══ 하단 고정 버튼 ═══ -->
                    <div class="action-bar">
                        <button type="button" class="act primary" @click="goToChart">차트 보기</button>
                    </div>
                </div>
            </transition>
        </div>
    </div>
</template>

<script setup>
import { ref, computed, onBeforeUnmount } from 'vue';
import { marked } from 'marked';
import aibeesApi from '@scripts/aibeesApi.js';
import { isActiveJob, jobLabel, waitForJob, myActiveJobs } from '@scripts/aiJob.js';
import { assUserSession } from '@scripts/stores/user-stores';
import { searchHistory, searchHistoryLoaded, loadSearchHistory, addSearchHistory, removeSearchHistory, clearSearchHistory } from '@scripts/stockSearchHistory.js';
import {
    numOrNull, formatNumber as fmtNum, hasValue, changeInfo, fundamentalRows, technicalRows,
    conditionCount, kstNowParts, marketStatus, getLatestBatchDate,
} from '@scripts/stockSignals.js';

// marked 옵션
marked.setOptions({ breaks: true, gfm: true });

const route = useRoute();
const router = useRouter();
const title = ref('종목 심층 분석');
const stockDetail = ref(null);
const inputName = ref('');
const inputCode = ref('');

const userSession = assUserSession();

/* ── 탭 / 추천 행(item) ──
 * 근거·재무·조건 정보는 /stocks/buy-target 의 한 행에서 나온다(홈과 같은 데이터·판정 로직).
 * 홈에서 들어오면 query.ymd 로 같은 날짜의 행을 찾고, 직접 검색해 들어오면 최신 배치일을 쓴다.
 * 그 날짜 추천 목록에 없는 종목이면 item 이 null — 해당 탭은 안내 문구를 보여준다. */
const TABS = [
    { key: 'analysis', label: '분석내용' },   // 재무 + 조건
    { key: 'basis',    label: 'AI 견해' },     // 기업개요·테마·뉴스·추천 이력
];
const tab = ref('analysis');
const item = ref(null);
const itemLoaded = ref(false);

const status = computed(() => {
    const ymd = item.value?.ymd;
    const dash = ymd ? `${ymd.slice(0, 4)}-${ymd.slice(4, 6)}-${ymd.slice(6, 8)}` : getLatestBatchDate();
    return marketStatus(dash, kstNowParts());
});
const chg = computed(() => (item.value ? changeInfo(item.value) : { cls: 'flat', text: '' }));
const cond = computed(() => (item.value ? conditionCount(item.value) : { pass: 0, total: 0 }));
const condRows = computed(() => (item.value ? technicalRows(item.value) : []));
/* ── AI 작업 기다리기(2026-12-07 큐 전환) ──
 * 새로고침·뉴스·재무는 서버가 작업으로 받아 AI 워커가 만든다. 화면은 작업 상태를 물어 끝나면 다시 부른다.
 * 종목이 바뀌면 viewSeq 가 올라가 이전 종목의 기다림은 조용히 그만둔다. */
let viewSeq = 0;
onBeforeUnmount(() => { viewSeq++; });
const jobs = ref({ overview: null, theme: null, news: null, finance: null });
const jobErrors = ref({ overview: '', theme: '', news: '', finance: '' });
const JOB_WAIT_TEXT = 'AI가 만드는 중이에요. 다 되면 알림으로 알려 드려요.';
const followJob = async (section, job, reload) => {
    if (!job) return;
    const seq = viewSeq;
    jobs.value[section] = job;
    const done = await waitForJob(job, {
        isCancelled: () => seq !== viewSeq,
        onUpdate: (j) => { if (seq === viewSeq) jobs.value[section] = j; },
    });
    if (!done || seq !== viewSeq) return;
    jobs.value[section] = null;
    if (done.status === 'DONE') reload();
    else if (done.status === 'FAILED') jobErrors.value[section] = done.error_message || 'AI 분석을 만들지 못했어요. 잠시 후 다시 시도해 주세요.';
};

/* ── 재무 탭: 서버 캐시(AI 워커가 KIS 로 채움)를 읽는다. 없거나 10분 지났으면 서버가 작업을 넣고 finance_job 으로 알려 준다. ── */
const fin = ref(null);
const finError = ref('');
let finCode = null;
const loadFin = async (code, force = false) => {
    if (!code || (!force && finCode === code)) return;
    finCode = code;
    if (force) fin.value = null;
    finError.value = '';
    jobErrors.value.finance = '';
    try {
        const { data } = await aibeesApi.get(`/api/v1/stocks/id/${encodeURIComponent(code)}/finance`);
        if (!data?.success) throw new Error(data?.error?.message);
        if (finCode !== code) return;
        fin.value = data.data;
        if (isActiveJob(data.finance_job)) followJob('finance', data.finance_job, () => loadFin(code, true));
        else if (!data.data) finError.value = '재무 지표를 아직 받지 못했어요.';
    } catch (e) {
        if (finCode === code) finError.value = e?.response?.data?.error?.message || e?.message || '재무 지표를 불러오지 못했어요.';
    }
};
const finPending = computed(() => isActiveJob(jobs.value.finance));
watch(tab, (t) => { if (t === 'analysis') loadFin(stockDetail.value?.code); });
const finRows = computed(() => (fin.value ? fundamentalRows(fin.value) : []));
const passedSignals = computed(() => condRows.value.filter(r => r.pass));
const itemDateLabel = computed(() => {
    const y = item.value?.ymd;
    return y ? `${y.slice(4, 6)}/${y.slice(6, 8)}` : '';
});

const loadItem = async (code) => {
    item.value = null;
    itemLoaded.value = false;
    const ymd = String(route.query.ymd || getLatestBatchDate().replaceAll('-', ''));
    try {
        const { data } = await aibeesApi.get('/api/v1/stocks/buy-target', { params: { ymd } });
        item.value = (data?.data ?? []).find(r => r.stock_code === code) ?? null;
    } catch (e) {
        console.error(e);
    } finally {
        itemLoaded.value = true;
    }
};

const ADMIN_USER_ID = 1;
const ANNOUNCEMENT_MONTHS = [2, 5, 8, 11];
const MIN_REFRESH_INTERVAL_MS = 60 * 60 * 1000; // 1시간

const isAdmin = computed(() =>
    userSession.isUserSession() && Number(userSession.user.loginInfo.user_id) === ADMIN_USER_ID
);
const isAnnouncementMonth = computed(() => ANNOUNCEMENT_MONTHS.includes(new Date().getMonth() + 1));

/* ── 기업개요 + 재무현황 (버튼 갱신) ── */
const overview = ref(null);          // { content, updated_at, input_tokens, output_tokens, model } | null
const overviewLoading = ref(false);
const overviewRefreshing = ref(false);
const overviewHtml = computed(() => overview.value?.content ? marked.parse(overview.value.content) : '');
const overviewOnCooldown = computed(() => cooldownRemainingMs(overview.value?.updated_at) > 0);
// 한 번도 생성된 적 없는 종목(overview === null)은 발표월 무관 최초 1회 허용 — 백엔드와 동일 규칙
const overviewButtonDisabled = computed(() =>
    overviewRefreshing.value || isActiveJob(jobs.value.overview)
    || (!!overview.value && !isAnnouncementMonth.value)
    || (overviewOnCooldown.value && !isAdmin.value)
);
const overviewButtonLabel = computed(() => {
    if (overviewRefreshing.value) return '요청 중…';
    if (isActiveJob(jobs.value.overview)) return jobLabel(jobs.value.overview);
    if (overview.value && !isAnnouncementMonth.value) return '실적발표월(2·5·8·11월)만 가능';
    if (overviewOnCooldown.value && !isAdmin.value) return `${cooldownUntilLabel(overview.value.updated_at)} 이후 가능`;
    return '새로고침';
});

/* ── 현재 테마 (버튼 갱신) ── */
const theme = ref(null);
const themeLoading = ref(false);
const themeRefreshing = ref(false);
const themeHtml = computed(() => theme.value?.content ? marked.parse(theme.value.content) : '');
const themeOnCooldown = computed(() => cooldownRemainingMs(theme.value?.updated_at) > 0);
const themeButtonDisabled = computed(() =>
    themeRefreshing.value || isActiveJob(jobs.value.theme) || (themeOnCooldown.value && !isAdmin.value)
);
const themeButtonLabel = computed(() => {
    if (themeRefreshing.value) return '요청 중…';
    if (isActiveJob(jobs.value.theme)) return jobLabel(jobs.value.theme);
    if (themeOnCooldown.value && !isAdmin.value) return `${cooldownUntilLabel(theme.value.updated_at)} 이후 가능`;
    return '새로고침';
});

/* ── 최근 공시·뉴스 (자동, 버튼 없음) ── */
const news = ref(null);
const newsLoading = ref(false);
const newsHtml = computed(() => news.value?.content ? marked.parse(news.value.content) : '');

const cooldownRemainingMs = (updatedAt) => {
    if (!updatedAt) return 0;
    return new Date(updatedAt).getTime() + MIN_REFRESH_INTERVAL_MS - Date.now();
};
const cooldownUntilLabel = (updatedAt) => {
    const until = new Date(new Date(updatedAt).getTime() + MIN_REFRESH_INTERVAL_MS);
    return `${String(until.getHours()).padStart(2, '0')}:${String(until.getMinutes()).padStart(2, '0')}`;
};
const formatUpdatedAt = (v) => {
    if (!v) return '';
    const d = new Date(v);
    return `${d.getFullYear()}.${String(d.getMonth() + 1).padStart(2, '0')}.${String(d.getDate()).padStart(2, '0')} `
        + `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
};

// 최근 분기 실적 (mock)
const quarterlyResults = ref([
    { quarter: '24Q2', revenue: '2,841', operatingProfit: '312', netProfit: '228' },
    { quarter: '24Q3', revenue: '3,104', operatingProfit: '-45', netProfit: '-38' },
    { quarter: '24Q4', revenue: '3,520', operatingProfit: '487', netProfit: '361' },
    { quarter: '25Q1', revenue: '3,215', operatingProfit: '401', netProfit: '290' },
]);

// 최근 1달 이내 추천 데이터 (mock, null이면 섹션 미노출)
const recommendationData = ref(null);   // {} 는 truthy 라 v-if 를 통과해 .rec_record.ymd 에서 터졌다

onMounted(() => {
    const code = route.query.stock_code;
    const name = route.query.stock_name;
    if (!code) loadSearchHistory();   // 첫 화면(종목 없이 들어옴)에서만 목록을 보여 준다
    if (code) {
        inputCode.value = code;
        inputName.value = name || code;
        stockSearchHandler(code);
        // 알림(완료 푸시·알림함)에서 들어오면 tab=basis 로 AI 견해 탭을 연다
        if (route.query.tab === 'basis') tab.value = 'basis';
    }
});

const goToChart = () => {
    router.push({ path: '/stock/chart', query: { code: stockDetail.value?.code || inputCode.value } });
};

// 최근 검색 줄을 누르면 검색한 것과 똑같이 연다. 누른 줄은 열릴 때까지 잠근다(연타·더블클릭 방지).
const openingCode = ref('');
const openFromHistory = (r) => {
    if (openingCode.value) return;
    openingCode.value = r.stock_code;
    inputCode.value = r.stock_code;
    inputName.value = r.stock_name;
    stockSearchHandler(r.stock_code);
    setTimeout(() => { openingCode.value = ''; }, 800);
};

const stockSearchHandler = (code) => {
    if (!code) return;
    // 화면 제목·새로고침은 입력칸이 아니라 실제로 조회한 종목을 따른다(입력칸 글자를 바꿔도 내용과 어긋나지 않게).
    stockDetail.value = { code, name: inputCode.value === code ? (inputName.value || code) : code };
    addSearchHistory(code, stockDetail.value.name);   // 첫 화면 "최근 검색"(계정 저장)
    tab.value = 'analysis';
    viewSeq++;           // 이전 종목의 작업 기다리기를 그만둔다
    jobs.value = { overview: null, theme: null, news: null, finance: null };
    jobErrors.value = { overview: '', theme: '', news: '', finance: '' };
    finCode = null;      // 종목이 바뀌면 재무를 새로 조회(첫 탭이 분석내용이라 바로 부른다)
    fin.value = null;
    finError.value = '';
    loadFin(code);
    loadItem(code);
    overview.value = null;
    theme.value = null;
    news.value = null;

    getOverview(code);
    getTheme(code);
    getNews(code);
    getRecommandResult(code);
    resumeMyJobs(code);
};

// 내가 요청해 두고 화면을 떠났던 기업개요·테마 작업이 아직 돌고 있으면 이어서 기다린다
const resumeMyJobs = async (code) => {
    const seq = viewSeq;
    const list = await myActiveJobs(code);
    if (seq !== viewSeq) return;
    for (const j of list) {
        if (j.section === 'overview') followJob('overview', j, () => getOverview(code));
        else if (j.section === 'theme') followJob('theme', j, () => getTheme(code));
    }
};

const getOverview = async (code) => {
    overviewLoading.value = true;
    try {
        const { data } = await aibeesApi.get('/api/v1/anthropic/stock-analysis/overview', { params: { stock_code: code } });
        overview.value = data.data;
    } catch (e) {
        console.error(e);
        overview.value = null;
    } finally {
        overviewLoading.value = false;
    }
};

const getTheme = async (code) => {
    themeLoading.value = true;
    try {
        const { data } = await aibeesApi.get('/api/v1/anthropic/stock-analysis/theme', { params: { stock_code: code } });
        theme.value = data.data;
    } catch (e) {
        console.error(e);
        theme.value = null;
    } finally {
        themeLoading.value = false;
    }
};

const getNews = async (code) => {
    newsLoading.value = true;
    try {
        const { data } = await aibeesApi.get('/api/v1/anthropic/stock-analysis/news', { params: { stock_code: code } });
        news.value = data.data;
        // 2시간 지났으면 서버가 새 요약 작업을 넣는다 — 다 되면 다시 부른다(그땐 새것이라 작업이 또 생기지 않는다)
        if (isActiveJob(data.news_job)) followJob('news', data.news_job, () => getNews(code));
    } catch (e) {
        console.error(e);
        news.value = null;
    } finally {
        newsLoading.value = false;
    }
};

const refreshOverview = async () => {
    if (!userSession.isUserSession()) {
        alert('로그인 후 이용할 수 있습니다.');
        return;
    }

    let force = false;
    if (overviewOnCooldown.value) {
        if (!isAdmin.value) return;
        if (!confirm('1시간 이내에 이미 갱신되었습니다. 그래도 다시 갱신하시겠습니까?')) return;
        force = true;
    }

    overviewRefreshing.value = true;
    jobErrors.value.overview = '';
    const code = stockDetail.value.code;
    try {
        // 202: 작업 접수 → AI 워커가 만든다. 다 되면 다시 불러오고, 알림함·푸시로도 알려 준다.
        const { data } = await aibeesApi.post(
            '/api/v1/anthropic/stock-analysis/overview',
            { force },
            { params: { stock_code: code } },
        );
        followJob('overview', data.data, () => getOverview(code));
    } catch (e) {
        console.error(e);
        // 한도 초과(429)·쿨다운·실적발표월 제한은 서버 문구를 그대로 보여 준다.
        alert(e?.response?.data?.error?.message || 'AI 분석을 새로 만들지 못했어요. 잠시 후 다시 시도해 주세요.');
    } finally {
        overviewRefreshing.value = false;
    }
};

const refreshTheme = async () => {
    if (!userSession.isUserSession()) {
        alert('로그인 후 이용할 수 있습니다.');
        return;
    }

    let force = false;
    if (themeOnCooldown.value) {
        if (!isAdmin.value) return;
        if (!confirm('1시간 이내에 이미 갱신되었습니다. 그래도 다시 갱신하시겠습니까?')) return;
        force = true;
    }

    themeRefreshing.value = true;
    jobErrors.value.theme = '';
    const code = stockDetail.value.code;
    try {
        const { data } = await aibeesApi.post(
            '/api/v1/anthropic/stock-analysis/theme',
            { force },
            { params: { stock_code: code } },
        );
        followJob('theme', data.data, () => getTheme(code));
    } catch (e) {
        console.error(e);
        // 한도 초과(429)·쿨다운·실적발표월 제한은 서버 문구를 그대로 보여 준다.
        alert(e?.response?.data?.error?.message || 'AI 분석을 새로 만들지 못했어요. 잠시 후 다시 시도해 주세요.');
    } finally {
        themeRefreshing.value = false;
    }
};

const getRecommandResult = async (code) => {
    try {
        recommendationData.value = null;   // 종목 전환 시 이전 종목 데이터 잔존 방지
        const { data } = await aibeesApi.get(`/api/v1/stocks/rec-record?stock_code=${code}`);
        recommendationData.value = data?.data ?? null;
    } catch (e) {
        recommendationData.value = null;
        console.error(e);
    }
}

const profitClass = (val) => {
    const n = parseFloat(String(val).replace(/,/g, ''));
    if (n > 0) return 'val-up';
    if (n < 0) return 'val-down';
    return '';
};

const rateClass = (rate) => {
    if (rate > 0) return 'rate-up';
    if (rate < 0) return 'rate-down';
    return 'neutral';
};

const formatNumber = (v) => fmtNum(v);
const formatRate = (v) => (v > 0 ? '+' : '') + v.toFixed(2) + '%';
</script>

<style scoped lang="scss">
/* ── 색상 변수: 양봉상회 토큰(홈·매수추천과 동일). 변수명은 유지하고 값만 브랜드 톤으로 ── */

/* ── 기본 레이아웃 ── */
#stock-analysis {
    min-height: 100vh;
    background: var(--sc-surface);
    color: var(--sc-text);
    font-family: 'Pretendard', -apple-system, sans-serif;
}

.contents {
    max-width: 600px;
    margin: 0 auto;
    padding: 20px 16px 100px;
}

/* ── 최근 검색(2026-12-08) — 여백 넉넉히, 화면 끝까지. 줄 깨짐 방지: 이름만 줄며 …, 코드·지우기는 고정 폭 ── */
.recent-section {
    margin: 12px -16px 0;
    padding: 16px 0 12px;
    touch-action: manipulation;   // 두 번 탭 확대 막기
}
.rc-head {
    display: flex; align-items: baseline; justify-content: space-between; gap: 12px;
    padding: 0 24px 14px;
    h2 { margin: 0; font-size: 17px; font-weight: 700; color: var(--sc-text); white-space: nowrap; }
    small { margin-left: 6px; font-size: 13px; font-weight: 500; color: var(--sc-text-mute); }
}
.rc-clear {
    flex: none; padding: 8px 0; border: 0; background: none;
    font: inherit; font-size: 13px; color: var(--sc-text-sub); white-space: nowrap; cursor: pointer;
}
.rc-list {
    list-style: none; margin: 0; padding: 0; border-bottom: 1px solid var(--sc-border);
    li { display: flex; align-items: center; border-top: 1px solid var(--sc-border); }
}
.rc-row {
    flex: 1; min-width: 0; display: flex; align-items: center; gap: 10px;
    min-height: 64px; padding: 16px 4px 16px 24px;
    border: 0; background: transparent; color: var(--sc-text); font: inherit; text-align: left; cursor: pointer;
    -webkit-tap-highlight-color: transparent; user-select: none; -webkit-user-select: none;
    @media (hover: hover) { &:hover { background: var(--sc-surface-2); } }
    &:active { background: var(--sc-surface-2); }
    &[aria-busy="true"] { pointer-events: none; opacity: .55; }
}
.rc-name { min-width: 0; font-size: 16px; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.rc-code { flex: none; font-size: 13px; color: var(--sc-text-mute); white-space: nowrap; }
.rc-del {
    flex: none; width: 52px; height: 64px; margin-right: 8px; border: 0; background: none;
    font-size: 18px; line-height: 1; color: var(--sc-text-mute); cursor: pointer; -webkit-tap-highlight-color: transparent;
    &:active { color: var(--sc-text); }
}
.rc-empty {
    margin: 0; padding: 20px 24px 28px; border-top: 1px solid var(--sc-border);
    font-size: 14px; line-height: 1.6; color: var(--sc-text-sub);
}

/* ── 검색 영역 — SAutoInput 스타일 오버라이드 ── */
.search-section {
    margin-bottom: 20px;
    display: flex;
    flex-direction: column;
    gap: 8px;

    .chart-btn {
        align-self: flex-end;
        padding: 5px 12px;
        border: 1px solid var(--sc-border);
        border-radius: 0;
        background: var(--sc-surface);
        color: var(--sc-text);
        font-size: 0.72rem;
        font-weight: 600;
        font-family: inherit;
        cursor: pointer;
        transition: border-color .12s, color .12s, background .12s;

        &:hover { border-color: var(--sc-point); color: var(--sc-point-ink); background: var(--sc-point-bg); }
    }

    /* ① 컨테이너 자체 여백 제거 */
    :deep(.auto-complete-container) {
        margin: 0;
        width: 100%;
    }

    /* ② 각 요소별로 :deep() 평탄하게 선언 — 중첩 컴파일 문제 방지 */
    :deep(.search-bar) {
        width: 100% !important;   /* SAutoInput의 width:90% 덮어쓰기 */
        box-sizing: border-box;
        margin: 0 !important;
        background: var(--sc-surface);
        border: 1.5px solid var(--sc-border);
        border-radius: 0;
        padding: 6px 6px 6px 14px;
        box-shadow: 0 2px 8px rgba(0, 0, 0, 0.06);
        transition: border-color 0.15s;

        &:focus-within {
            border-color: var(--sc-point);
            box-shadow: 0 2px 12px color-mix(in srgb, var(--sc-down) 12%, transparent);
        }
    }

    :deep(.search-bar .search-icon) {
        font-size: 1rem;
        margin-right: 10px;
    }

    :deep(.search-bar input) {
        color: var(--sc-text);
        font-size: 0.95rem;

        &::placeholder { color: var(--sc-text-sub); }
    }

    :deep(.search-bar .search-btn) {
        background: var(--sc-strong-bg);
        color: var(--sc-strong-text);
        border-radius: 0;
        padding: 9px 18px;
        font-size: 0.88rem;
        font-weight: 700;
        font-family: inherit;
        white-space: nowrap;

        &:hover  { background: var(--sc-strong-bg); }
        &:active { transform: scale(0.97); }
    }

    /* 자동완성 드롭다운 */
    :deep(.suggestion-div) {
        background: var(--sc-surface);
        border: 1px solid var(--sc-border);
        border-radius: 0;
        box-shadow: 0 8px 24px rgba(0, 0, 0, 0.1);
    }

    :deep(.suggestion-header) {
        background: var(--sc-bg);
        border-bottom: 1px solid var(--sc-border);

        .item {
            color: var(--sc-text-sub);
            font-size: 0.75rem;
            font-weight: 700;
        }
    }

    :deep(.list-item) {
        .s_code { color: var(--sc-text-sub); }
        .s_name { color: var(--sc-text); }
        .s_type { color: var(--sc-text-sub); }

        &:hover { background: var(--sc-bg); }
    }
}

/* ── body-box ── */
.body-box {
    display: flex;
    flex-direction: column;
    gap: 16px;
}

/* ── 공통: 섹션 헤더 — 제목은 한 줄 유지, 공간이 모자라면 업데이트 시각·버튼이 다음 줄로 ── */
.section-header {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 4px 8px;
    margin-bottom: 12px;

    .section-icon {
        font-size: 0.95rem;
    }

    .section-title {
        text-align: start;
        font-size: 17px;
        font-weight: 700;
        color: var(--sc-text);
        flex: 1 0 auto;
        white-space: nowrap;
    }

    .section-badge {
        font-size: 0.68rem;
        font-weight: 700;
        color: var(--sc-point-ink);
        background: var(--sc-surface-2);
        border: 1px solid var(--sc-border-strong);
        padding: 2px 8px;
        border-radius: 0;
    }

    .token-info {
        font-size: 12px;
        font-weight: 500;
        color: var(--sc-text-sub);
        white-space: nowrap;
        font-variant-numeric: tabular-nums;
    }

    .section-unit {
        font-size: 0.72rem;
        color: var(--sc-text-sub);
    }

    .ai-refresh-btn {
        flex-shrink: 0;
        min-height: 32px;
        padding: 0 10px;
        border: 1px solid var(--sc-border-strong);
        border-radius: 8px;
        background: var(--sc-surface);
        color: var(--sc-point-ink);
        font-family: inherit;
        font-size: 12px;
        font-weight: 600;
        cursor: pointer;
        white-space: nowrap;
        transition: border-color .15s, color .15s;

        &:hover:not(:disabled) { border-color: var(--sc-point); color: var(--sc-point-ink); }
        &:disabled { color: var(--sc-text-sub); cursor: not-allowed; }
    }
}

/* ── ① AI 분석 결과 섹션 ── */
.ai-result-section {
    background: var(--sc-surface);
    border: 1px solid var(--sc-border);
    border-radius: 0;
    padding: 18px 16px;
    box-shadow: 0 2px 8px rgba(0, 0, 0, 0.05);

    .ai-result-body {
        // min-height: 80vw; /* 모바일 기준 화면 폭의 80% → 세로 큰 공간 */
        max-height: 50vh;
        display: flex;
        flex-direction: column;
        justify-content: flex-start;

        @media (min-width: 600px) {
            min-height: 400px;
        }

        /* 3개 섹션으로 나뉘며 공간을 덜 차지하도록 축소 */
        &.compact {
            max-height: 40vh;

            @media (min-width: 600px) {
                min-height: 160px;
            }
        }
    }

    .ai-empty {
        display: flex;
        align-items: center;
        justify-content: center;
        flex: 1;
        padding: 24px 0;
        font-size: 0.85rem;
        color: var(--sc-text-sub);
    }

    /* 작업 실패 문구 — 기존 내용 위에 한 줄(내용은 그대로 보인다) */
    .ai-job-error {
        margin: 0 0 8px;
        font-size: 0.8rem;
        color: var(--sc-down, #e5484d);
    }

    /* ── marked 렌더링 영역 ── */
    .markdown-body {
        overflow: scroll;
        text-align: start;
        font-size: 0.9rem;
        line-height: 1.8;
        color: var(--sc-text);
        word-break: keep-all;

        :deep(h1), :deep(h2) {
        font-size: 0.95rem;
            font-weight: 700;
            color: var(--sc-point-ink);
            margin: 18px 0 6px;
            padding-bottom: 5px;
            border-bottom: 1px solid var(--sc-border);
        }

        :deep(h3) {
            font-size: 0.88rem;
            font-weight: 700;
            color: var(--sc-text);
            margin: 14px 0 4px;
        }

        :deep(p) {
            margin: 6px 0;
        color: var(--sc-text);
        }

        :deep(ul), :deep(ol) {
            padding-left: 18px;
            margin: 6px 0;

            li {
                font-size: 0.88rem;
                line-height: 1.7;
                color: var(--sc-text);
            }
        }

        :deep(strong) {
            font-weight: 700;
            color: var(--sc-text);
        }

        :deep(code) {
            background: var(--sc-bg);
            border: 1px solid var(--sc-border);
            border-radius: 0;
            padding: 1px 5px;
            font-size: 0.82rem;
            color: var(--sc-point-ink);
        }

        :deep(pre) {
            background: var(--sc-bg);
            border: 1px solid var(--sc-border);
            border-radius: 0;
            padding: 12px 14px;
            overflow-x: auto;

            code {
                border: none;
                padding: 0;
                background: none;
            }
        }

        :deep(blockquote) {
            border-left: 3px solid var(--sc-point);
            margin: 8px 0;
            padding: 4px 12px;
            color: var(--sc-text-sub);
            background: var(--sc-bg);
            border-radius: 0;
        }

        :deep(table) {
            width: 100%;
            border-collapse: collapse;
            font-size: 0.82rem;
            margin: 10px 0;

            th {
                background: var(--sc-bg);
                color: var(--sc-text-sub);
                font-weight: 700;
                padding: 7px 8px;
                border: 1px solid var(--sc-border);
                text-align: center;
            }

            td {
                padding: 7px 8px;
                border: 1px solid var(--sc-border);
                color: var(--sc-text);
                text-align: right;

                &:first-child { text-align: left; }
            }

            tr:nth-child(even) td { background: var(--sc-bg); }
        }

        /* 첫 번째 h2 상단 여백 제거 */
        :deep(> h1:first-child),
        :deep(> h2:first-child) { margin-top: 0; }
    }

    .ai-loading {
        display: flex;
        flex-direction: column;
        align-items: center;
        justify-content: center;
        flex: 1;
        gap: 14px;

        .loading-dots {
            display: flex;
            gap: 8px;

            span {
                width: 8px;
                height: 8px;
                background: var(--sc-strong-bg);
                border-radius: 4px;
                animation: bounce 1.2s infinite ease-in-out;

                &:nth-child(2) { animation-delay: 0.2s; }
                &:nth-child(3) { animation-delay: 0.4s; }
            }
        }

        .loading-label {
            font-size: 0.85rem;
            color: var(--sc-text-sub);
        }
    }
}

/* ── ② 분기 실적 ── */
.quarterly-section {
    background: var(--sc-surface);
    border: 1px solid var(--sc-border);
    border-radius: 0;
    padding: 18px 16px;
    box-shadow: 0 2px 8px rgba(0, 0, 0, 0.05);
}

.quarterly-table {
    border: 1px solid var(--sc-border);
    border-radius: 0;
    overflow: hidden;

    .qt-row {
        display: grid;
        grid-template-columns: 5.5rem repeat(4, 1fr);
        border-bottom: 1px solid var(--sc-border);

        &.qt-head {
            background: var(--sc-bg);

            .qt-cell {
                font-size: 0.72rem;
                font-weight: 700;
                color: var(--sc-text-sub);
            }
        }

        &.last {
            border-bottom: none;
        }
    }

    .qt-cell {
        padding: 9px 4px;
        text-align: center;
        font-size: 0.8rem;
        color: var(--sc-text);

        &.label-col {
            text-align: left;
            padding-left: 10px;
            font-size: 0.78rem;
            font-weight: 600;
            color: var(--sc-text-sub);
            background: var(--sc-bg);
            border-right: 1px solid var(--sc-border);
        }

        &.num {
            font-weight: 600;
            font-size: 0.82rem;
        }
    }

    .val-up   { color: var(--sc-up); }
    .val-down { color: var(--sc-point-ink); }
}

/* ── ③ 추천 성과 ── */
.rec-section {
    background: var(--sc-surface);
    border: 1px solid var(--sc-border);
    border-radius: 0;
    padding: 18px 16px;
    box-shadow: 0 2px 8px rgba(0, 0, 0, 0.05);
}

.rec-date-badge {
    font-size: 12px;
    color: var(--sc-text-sub);
}

// 세 값은 박스 없이 세로 구분선으로만 나눈다
.rec-grid {
    display: grid;
    grid-template-columns: repeat(3, 1fr);
}

.rec-card {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 6px;
    padding: 6px 8px;
    text-align: center;
    border-left: 1px solid var(--sc-border);

    &:first-child { border-left: 0; }

    .rec-label {
        font-size: 0.68rem;
        font-weight: 600;
        color: var(--sc-text-sub);
        line-height: 1.3;
    }

    .rec-price {
        font-size: 1rem;
        font-weight: 800;
        color: var(--sc-text);
        line-height: 1.2;

        em {
            font-size: 0.7rem;
            font-weight: 500;
            color: var(--sc-text-sub);
            font-style: normal;
            margin-left: 1px;
        }
    }
}

.rec-rate-badge {
    font-size: 13px;
    font-weight: 700;

    &.neutral  { color: var(--sc-text-sub); }
    &.rate-up  { color: var(--sc-up); }
    &.rate-down{ color: var(--sc-down); }
}

/* ── 전환 애니메이션 ── */
.fade-slide-enter-active,
.fade-slide-leave-active {
    transition: opacity 0.3s ease, transform 0.3s ease;
}
.fade-slide-enter-from {
    opacity: 0;
    transform: translateY(16px);
}
.fade-slide-leave-to {
    opacity: 0;
}

/* ── 로딩 바운스 ── */
@keyframes bounce {
    0%, 80%, 100% { transform: scale(0.7); opacity: 0.4; }
    40%           { transform: scale(1);   opacity: 1; }
}

/* ════════════════════════════════════════════════════════════════
 * 양봉상회 상세 화면 테마 (홈과 같은 토큰). 아래 규칙이 위의 기본 규칙을 덮어쓴다.
 * ════════════════════════════════════════════════════════════════ */

#stock-analysis :deep(.search-btn) {
    background: var(--sc-point);
    color: var(--sc-on-point);
    font-weight: 700;
    border-radius: 8px;
}
#stock-analysis :deep(.search-bar) {
    border-radius: 14px;
    border-color: var(--sc-border-strong);
    background: var(--sc-surface);
    box-shadow: none;
}
#stock-analysis :deep(.search-bar .search-icon) { display: none; }   // 돋보기 이모지는 다른 화면과 맞춰 숨긴다
#stock-analysis :deep(.search-bar input) { font-size: 16px; }         // iOS 포커스 확대 방지

#stock-analysis {
    background: var(--sc-surface);
    color: var(--sc-text);
    font-variant-numeric: tabular-nums;
    text-align: left;
}
.contents { padding-bottom: calc(112px + env(safe-area-inset-bottom, 0px)); }

// 섹션은 카드 없이 위쪽 구분선 + 제목으로만 나눈다(홈·트레이드와 같은 방식)
.ai-result-section,
.rec-section {
    background: transparent;
    border: 0;
    border-top: 1px solid var(--sc-border);
    border-radius: 0;
    box-shadow: none;
    padding: 16px 0 4px;
    margin: 0;
}
.section-header .section-title { color: var(--sc-text); }
.ai-refresh-btn { border-radius: 8px; }

.body-box { display: flex; flex-direction: column; gap: 12px; }

/* ── 종목 요약 헤더 ── */
.stock-head {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto;
    gap: 4px 12px;
    align-items: end;
    padding: 4px 2px 0;

    .sh-who { display: flex; align-items: baseline; gap: 8px; min-width: 0; }
    .sh-name { font-size: 22px; font-weight: 700; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .sh-code { font-size: 13px; color: var(--sc-text-sub); }
    .sh-px { display: flex; flex-direction: column; align-items: flex-end; gap: 2px; }
    .sh-price { font-size: 22px; font-weight: 700; }
    .sh-chg {
        font-size: 13px;
        font-weight: 600;
        &.up { color: var(--sc-up); }
        &.down { color: var(--sc-down); }
        &.flat { color: var(--sc-text-sub); }
    }
    .sh-status {
        grid-column: 1 / -1;
        display: inline-flex;
        align-items: center;
        gap: 6px;
        font-size: 12px;
        color: var(--sc-text-sub);
        .dot { width: 7px; height: 7px; border-radius: 4px; background: var(--sc-border-strong); }
        &.live .dot { background: #E07A00; }
    }
}

/* ── 탭 ── */
.tabs {
    // 탭 개수만큼 전체 폭을 똑같이 나눈다(오른쪽 빈칸 없이)
    display: grid;
    grid-auto-flow: column;
    grid-auto-columns: minmax(0, 1fr);
    border-bottom: 1px solid var(--sc-border-strong);
    margin-top: 4px;

    .tab-btn {
        min-height: 44px;
        border: 0;
        border-bottom: 3px solid transparent;
        background: transparent;
        color: var(--sc-text-sub);
        font-size: 15px;
        font-family: inherit;
        cursor: pointer;
        em { font-style: normal; font-size: 13px; margin-left: 4px; }

        &.on {
            color: var(--sc-point-ink);
            font-weight: 700;
            border-bottom-color: var(--sc-point);
        }
    }
}
.tab-panel { display: flex; flex-direction: column; gap: 12px; }
// 분석내용 탭: 재무 / 조건 두 묶음 — 카드 없이 소제목 + 구분선으로 나눈다
.an-section { display: flex; flex-direction: column; gap: 10px; }
.an-section + .an-section { margin-top: 8px; padding-top: 16px; border-top: 1px solid var(--sc-border); }
.an-title { margin: 0; font-size: 15px; font-weight: 700; color: var(--sc-text); }
.an-head { display: flex; align-items: baseline; justify-content: space-between; gap: 10px; }
.an-basis { font-size: 11px; color: var(--sc-text-sub); white-space: nowrap; }
// 탭 밑줄 바로 아래라 첫 섹션의 위쪽 구분선은 겹쳐 보인다 — 빼고 간격만 둔다
.tab-panel > section:first-child { border-top: 0; padding-top: 6px; }

.muted { margin: 0; font-size: 13px; color: var(--sc-text-sub); line-height: 1.5; }
.card-empty { padding: 28px 0; text-align: center; }
.link-btn { margin-left: 6px; padding: 0; border: 0; background: none; color: var(--sc-point-ink); font: inherit; font-weight: 600; text-decoration: underline; cursor: pointer; }

/* ── 봉 모양: DayCandle 의 자체 테두리 박스는 이 화면에서만 걷어낸다(카드 최소화) ── */
// 루트 요소에는 부모 scope 속성이 붙으므로 :deep 없이 잡힌다. 섹션 클래스를 앞에 둬 DayCandle 자체 규칙보다 우선.
.ai-result-section .flat-candle { border: 0; border-radius: 0; padding: 0; background: transparent; }

/* ── 충족한 신호: 체크 + 이름 + 한 줄 설명 ── */
.sig-count {
    font-size: 14px;
    color: var(--sc-text-sub);
    b { font-size: 20px; font-weight: 700; color: var(--sc-point-ink); margin-right: 1px; }
}
.sig-list {
    margin: 0;
    padding: 0;
    list-style: none;

    li {
        display: grid;
        grid-template-columns: 24px minmax(0, 1fr);
        gap: 10px;
        padding: 10px 0;
        border-top: 1px solid var(--sc-border);
        &:first-child { border-top: 0; padding-top: 2px; }
    }
    .sig-mark {
        width: 22px; height: 22px; margin-top: 1px; border-radius: 11px;
        display: inline-flex; align-items: center; justify-content: center;
        background: var(--sc-point); color: var(--sc-on-point); font-size: 12px; font-weight: 700;
    }
    .sig-name { font-size: 15px; font-weight: 700; color: var(--sc-text); }
    .sig-desc { margin-top: 2px; font-size: 13px; line-height: 1.5; color: var(--sc-text-sub); }
}

/* ── 분석내용 탭 · 재무: 판별조건(.cond-list)과 같은 체크 목록. 한 줄에 "지표명 | 값 + 판정", 그 아래 작은 설명 ── */
.fin-list li { padding: 10px 0; align-items: start; }
.fin-body { display: flex; flex-direction: column; gap: 3px; min-width: 0; }
.fin-line { display: flex; align-items: center; justify-content: space-between; gap: 10px; min-height: 24px; }
.fin-label { font-size: 14px; font-weight: 700; color: var(--sc-text); }
.fin-right { display: inline-flex; align-items: center; gap: 8px; flex-shrink: 0; }
.fin-value { font-size: 16px; font-weight: 700; font-variant-numeric: tabular-nums; }
.fin-desc { font-size: 11px; line-height: 1.4; color: var(--sc-text-sub); }
// 판정은 색만이 아니라 글자("적합/높음/…")로도 구분한다
.verdict {
    flex-shrink: 0;
    padding: 2px 8px;
    border-radius: 999px;
    font-size: 12px;
    font-weight: 700;
    &.ok { background: var(--sc-surface-2); color: var(--sc-point-ink); border: 1px solid var(--sc-border-strong); }
    &.ng { background: var(--sc-up-bg); color: var(--sc-up); }
    &.na { background: var(--sc-surface-2); color: var(--sc-text-sub); }
}
.basis-note { margin: 0; font-size: 12px; line-height: 1.5; color: var(--sc-text-sub); }

/* ── 분석내용 탭 · 조건: 체크리스트 ── */
.cond-head {
    display: flex;
    flex-direction: column;
    gap: 8px;
    padding: 4px 0 2px;
    strong { font-size: 15px; }
}
.cond-list {
    margin: 0;
    padding: 0;
    list-style: none;
    border-top: 1px solid var(--sc-border);

    li { display: grid; grid-template-columns: 28px minmax(0, 1fr); gap: 10px; padding: 14px 0; border-bottom: 1px solid var(--sc-border); }
    .mark {
        width: 24px; height: 24px; border-radius: 12px; display: inline-flex; align-items: center; justify-content: center;
        background: var(--sc-surface-2); color: var(--sc-text-sub); font-weight: 700; font-size: 13px;
    }
    li.ok .mark { background: var(--sc-point); color: var(--sc-on-point); }
    .cond-name { font-size: 14px; font-weight: 600; display: flex; align-items: center; gap: 8px; }
    .cond-state { font-size: 12px; font-weight: 700; color: var(--sc-text-sub); }
    li.ok .cond-state { color: var(--sc-point-ink); }
    .cond-desc { margin-top: 3px; font-size: 12px; line-height: 1.5; color: var(--sc-text-sub); }
}

.disclaimer { margin: 4px 0 0; font-size: 11px; line-height: 1.5; color: var(--sc-text-sub); text-align: center; }

/* ── 하단 고정 버튼 (모바일에서는 하단 탭바 위) ── */
.action-bar {
    position: fixed;
    left: 0;
    right: 0;
    bottom: var(--lnb-total, 0px);
    z-index: 900;
    display: flex;
    gap: 8px;
    padding: 10px 16px;
    background: var(--sc-surface-2);
    border-top: 1px solid var(--sc-border-strong);

    .act {
        flex: 1;
        min-height: 48px;
        border-radius: 12px;
        font-size: 15px;
        font-weight: 700;
        font-family: inherit;
        cursor: pointer;
        &.primary { border: 0; background: var(--sc-point); color: var(--sc-on-point); }
    }

    // 데스크톱: 하단 탭바가 없으므로 화면 맨 아래, 내용 폭에 맞춘다
    @media (min-width: 640px) {
        bottom: 0;
        padding-left: calc(50% - 284px);
        padding-right: calc(50% - 284px);
    }
}
</style>
