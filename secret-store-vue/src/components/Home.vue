<template>
    <div id="home">

        <!-- ════════ 상단(v2 경량화): 로고 + 계정 ════════
             칩/띠 대신 같은 색 한 장. 맨 위에서는 아래쪽에 물결 가장자리, 스크롤하면 1px 구분선.
             모바일에서는 sticky(+세이프 에어리어), 데스크톱은 상단 내비(Lnb)가 브랜드를 보여준다. -->
        <header class="home-header" :class="{ scrolled }" data-ad-anchor>
            <div class="hh-row">
                <button type="button" class="brand" @click="router.push('/home')" aria-label="비밀상회 홈">
                    <img class="brand-logo" src="/favicon.svg" alt="" aria-hidden="true" />
                    <span class="brand-name">비밀상회</span>
                </button>

                <div class="hh-actions">

                    <div class="account" ref="accountRef">
                        <button v-if="isLoggedIn" type="button" class="icon-btn" :aria-label="`내 계정 · ${userName} 님`"
                            aria-haspopup="menu" :aria-expanded="menuOpen ? 'true' : 'false'" @click.stop="menuOpen = !menuOpen">
                            <span class="avatar">{{ userInitial }}</span>
                        </button>
                        <button v-else type="button" class="login-btn" @click="router.push('/login')">로그인</button>

                        <ul v-if="menuOpen" class="account-menu" role="menu">
                            <li class="am-name" aria-hidden="true">{{ userName }} 님</li>
                            <li role="menuitem"><button type="button" @click="goTo('/user-option')">개인설정</button></li>
                            <li role="menuitem"><button type="button" @click="goTo('/menu')">전체 메뉴</button></li>
                            <li role="menuitem"><button type="button" class="danger" @click="logout">로그아웃</button></li>
                        </ul>
                    </div>
                </div>
            </div>
            <div class="header-edge" aria-hidden="true"></div>
        </header>

        <main class="home-main">

            <!-- ── 시장 요약: 코스피 / 코스닥 카드(현재가 + 5일·20일 수익률 + 20일 스파크라인) + 원달러 한 줄 ──
                 선택 날짜와 무관하게 '지금' 값. 야후 시세라 수 분 지연될 수 있다. -->
            <section class="market" aria-label="시장 요약">
                <div class="mk-cards">
                    <article v-for="m in indexCards" :key="m.key" class="mk-card">
                        <div class="mk-top">
                            <span class="mk-code">{{ m.code }}</span>
                            <svg v-if="m.sparkPoints" class="mk-spark" :class="m.sparkCls" viewBox="0 0 64 24" preserveAspectRatio="none" aria-hidden="true">
                                <polyline :points="m.sparkPoints" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke" />
                            </svg>
                        </div>
                        <div class="mk-price">{{ m.priceText }}</div>
                        <div class="mk-rates">
                            <span v-for="p in m.periods" :key="p.label" class="mk-rate">
                                {{ p.label }} <b :class="p.cls">{{ p.text }}</b>
                            </span>
                        </div>
                    </article>
                </div>
                <div v-if="fxItem" class="mk-fx">
                    <span class="mk-fx-label">원/달러</span>
                    <b class="mk-fx-price">{{ fxItem.priceText }}</b>
                    <span class="mk-fx-chg" :class="fxItem.cls">{{ fxItem.chgText }}</span>
                </div>
            </section>

            <!-- 광고(WORKER_USER 가 아닌 사용자): 시장 요약 아래, 추천 성과 위.
                 AD_FREE 면 자리째 비어 있고, 앱은 하단 배너가 맡는다. -->


            <!-- ── 공지사항: 최근 3건. 누르면 상세, '전체'는 목록. 공지가 없거나 실패하면 섹션째 숨긴다 ── -->
            <section v-if="notices.length" class="notice" aria-label="공지사항">
                <div class="list-head">
                    <h2>공지사항</h2>
                    <button type="button" class="notice-all" @click="router.push(NOTICE_LIST_PATH)">전체</button>
                </div>
                <ul class="notice-list">
                    <li v-for="n in notices" :key="n.notice_id">
                        <button type="button" class="notice-row" @click="goToNotice(n)">
                            <span class="notice-title">{{ n.title }}</span>
                            <span :class="['notice-cat', noticeCategoryClass(n.category)]">{{ n.category }}</span>
                            <span class="notice-date">{{ noticeDateText(n.created_date).slice(5) }}</span>
                        </button>
                    </li>
                </ul>
            </section>

            <!-- ── 전월 추천 성과: 종목당 첫 추천 기준, 추천일 종가 → 5거래일 내 최고가 ── -->
            <section v-if="perf && perf.evaluated_count" class="perf" aria-label="전월 추천 성과">
                <div class="list-head">
                    <h2>{{ perfMonthLabel }} 추천 성과</h2>
                    <span class="perf-basis">{{ perf.hold_days }}거래일 내 최고가 기준</span>
                </div>

                <div class="perf-kpi">
                    <div class="kpi">
                        <span class="kpi-label">상위 {{ perf.top_pct }}% 평균</span>
                        <b class="kpi-val" :class="clsOf(perf.top_avg_return)">{{ pctText(perf.top_avg_return) }}</b>
                        <span class="kpi-sub">{{ perf.top_count }}종목</span>
                    </div>
                    <div class="kpi">
                        <span class="kpi-label">전체 평균</span>
                        <b class="kpi-val" :class="clsOf(perf.avg_return)">{{ pctText(perf.avg_return) }}</b>
                        <span class="kpi-sub">{{ perf.evaluated_count }}종목</span>
                    </div>
                </div>

                <ol class="perf-list">
                    <li v-for="(p, i) in perf.top_list" :key="p.stock_code">
                        <!-- 종목 상세(개별종목 메뉴)로. ymd 는 그 종목이 추천된 날 — 상세가 그날 매수타겟 행(근거·조건)을 찾는다 -->
                        <button type="button" class="perf-row" @click="goToPerfStock(p)">
                            <span class="who">
                                <span class="name-line">
                                    <span class="rank">{{ String(i + 1).padStart(2, '0') }}</span>
                                    <span class="name">{{ p.stock_name }}</span>
                                </span>
                                <span class="perf-meta">{{ mdText(p.ymd) }} 추천 {{ formatNumber(p.entry_price) }} → {{ mdText(p.peak_ymd) }} {{ formatNumber(p.peak_price) }}</span>
                            </span>
                            <b class="perf-ret" :class="clsOf(p.max_return)">{{ pctText(p.max_return) }}</b>
                        </button>
                    </li>
                </ol>
                <p class="perf-note">추천일 종가 대비 이후 {{ perf.hold_days }}거래일 중 가장 높았던 가격 기준이며, 실제 매도 수익과 다를 수 있습니다. 같은 종목은 그 달 첫 추천 1건만 셉니다.</p>
            </section>

            <!-- 두 번째 광고 띠(추천 성과 아래, 날짜·추천 종목 위). 조건은 첫 번째 광고와 같다. -->


            <!-- ── 날짜 네비게이터: ‹ 날짜(요일) › + 장 상태 ── -->
            <div class="date-nav">
                <button type="button" class="nav-btn" aria-label="이전 영업일" @click="stepSelectedDate(-1)">‹</button>
                <div class="date-center">
                    <button type="button" class="date-btn" aria-label="날짜 선택" @click="openDatePicker">
                        <span class="date-main">{{ dateLabel }}
                            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" style="stroke: var(--sc-point-ink)" stroke-width="2.4" stroke-linecap="round" aria-hidden="true"><path d="m6 9 6 6 6-6"></path></svg>
                        </span>
                        <span class="date-status" :class="marketState"><i class="dot"></i>{{ statusLabel }}</span>
                    </button>
                    <input type="date" ref="dateInput" class="hidden-input" v-model="selectedDate"
                        @change="handleDateChange" tabindex="-1" aria-hidden="true" />
                </div>
                <button type="button" class="nav-btn" aria-label="다음 영업일" @click="stepSelectedDate(1)">›</button>
            </div>

            <!-- ── 최우선 타겟 히어로: WORKER_USER(매매 사용자)에게만 ──
                 그 외 사용자는 위쪽(시장 요약 아래·추천 성과 아래) 광고 띠 두 개를 본다. -->
            <section v-if="isWorker" class="priority-hero" aria-label="오늘의 최우선 타겟">
                <div class="ph-top">
                    <span class="ph-label">오늘의 최우선 타겟</span>
                    <button v-if="isLoggedIn && pickData.length" type="button" class="ph-change" @click="sheetOpen = true">
                        {{ priorityTarget ? '다른 타겟' : '타겟 고르기' }} ▾
                    </button>
                </div>

                <template v-if="priorityItem">
                    <div class="ph-body" :class="{ stack: (priorityItem.stock_name || '').length > 8 }">
                        <div class="ph-who">
                            <span class="ph-name">{{ priorityItem.stock_name }}</span>
                            <span class="ph-code">{{ priorityItem.stock_code }}</span>
                        </div>
                        <div class="ph-px">
                            <span class="ph-price">{{ formatNumber(priorityItem.close) }}</span>
                            <span class="ph-chg" :class="changeInfo(priorityItem).cls">{{ changeInfo(priorityItem).text }}</span>
                        </div>
                    </div>
                    <div class="ph-chips">
                        <span class="ph-chip strong">{{ heroChips(priorityItem).cond }}</span>
                        <span v-for="c in heroChips(priorityItem).signals" :key="c" class="ph-chip">{{ c }}</span>
                    </div>
                </template>

                <!-- 다른 날짜에서 지정해 지금 목록에는 없는 경우: 이름만 -->
                <template v-else-if="priorityTarget">
                    <div class="ph-body">
                        <div class="ph-who">
                            <span class="ph-name">{{ priorityTargetName || priorityTarget }}</span>
                            <span class="ph-code">{{ priorityTarget }}</span>
                        </div>
                    </div>
                    <p class="ph-reason">다른 날짜에서 지정한 타겟이에요. 이 날짜의 추천 목록에는 없습니다.</p>
                </template>

                <template v-else-if="isLoading">
                    <div class="ph-skeleton"></div>
                </template>

                <template v-else>
                    <p class="ph-empty">
                        {{ isLoggedIn ? '추천 종목 중 하나를 최우선 타겟으로 정해 두면 여기에 보여드려요.' : '로그인하면 추천 종목 중 최우선 타겟을 직접 정할 수 있어요.' }}
                    </p>
                    <button v-if="isLoggedIn && pickData.length" type="button" class="ph-cta" @click="sheetOpen = true">타겟 고르기</button>
                    <button v-else-if="!isLoggedIn" type="button" class="ph-cta" @click="router.push('/login')">로그인</button>
                </template>
            </section>


            <!-- ── 추천 종목 리스트 ── -->
            <section class="reco" aria-label="추천 종목">
                <div class="list-head">
                    <h2>추천 종목 <span class="count">{{ sortedData.length }}</span></h2>
                    <div v-if="homeSource !== 'wave2'" class="list-tools">
                        <button type="button" class="dir-btn" @click="toggleSortDir"
                            :aria-label="`정렬 방향: ${sortDir === 'desc' ? currentSort.descLabel : currentSort.ascLabel}`"
                            :title="sortDir === 'desc' ? currentSort.descLabel : currentSort.ascLabel">
                            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"
                                :style="{ transform: sortDir === 'desc' ? 'rotate(180deg)' : 'none' }" aria-hidden="true"><path d="M12 19V5M6 11l6-6 6 6"></path></svg>
                        </button>
                    </div>
                </div>
                <!-- 정렬 기준: 가로로 넘기는 칩(방향은 위 ↑ 버튼) -->
                <!-- 베이직 · 프리미엄 · 눌림목 구간종목(로그인 사용자, 매수추천 화면과 같은 탭 — 2026-12-14) -->
                <div v-if="HOME_TABS.length > 1" class="src-tabs" role="tablist" aria-label="추천 종류">
                    <button v-for="t in HOME_TABS" :key="t.key" type="button" role="tab" class="src-tab"
                        :class="{ on: homeSource === t.key }" :aria-selected="homeSource === t.key ? 'true' : 'false'"
                        @click="selectHomeSource(t.key)">{{ t.label }}<span v-if="homeTabCount(t.key) !== null"
                            class="count">{{ homeTabCount(t.key) }}</span></button>
                </div>
                <SortChips v-if="homeSource !== 'wave2'" v-model="sortKey" :options="SORT_OPTIONS" @change="onSortKeyChange" />

                <div v-if="!isLoading && rows.length" class="reco-list">
                    <div v-for="(r, idx) in rows" :key="r.item.stock_code ?? idx" class="reco-item">
                        <button type="button" class="reco-row" :class="{ open: expandedCode === r.item.stock_code }"
                            :aria-expanded="expandedCode === r.item.stock_code ? 'true' : 'false'"
                            @click="toggleRow(r.item.stock_code)">
                            <span class="who">
                                <span class="name-line">
                                    <span class="rank">{{ String(idx + 1).padStart(2, '0') }}</span>
                                    <span class="name">{{ r.item.stock_name }}</span>
                                    <span class="code">{{ r.item.stock_code }}</span>
                                    <span v-if="r.item.sector_name" class="sector">{{ r.item.sector_name }}</span>
                                    <span v-if="r.item.stock_code === priorityTarget" class="pri-mark">· 최우선</span>
                                </span>
                            </span>
                            <span class="px">
                                <span class="price">{{ formatNumber(r.item.close) }}</span>
                                <span class="chg" :class="r.chg.cls">{{ r.chg.text }}</span>
                            </span>
                        </button>

                        <div v-if="expandedCode === r.item.stock_code" class="reco-detail">
                            <!-- 조건 요약: 7개 조건 목록(거래량 두 줄은 실제 수치) -->
                            <div class="cond-sum">
                                <ul v-if="homeSource === 'wave2'" class="cs-list">
                                    <li class="cs-row" :class="{ off: r.item.gate_pass !== 'Y' }">
                                        <span class="cs-mark" aria-hidden="true">{{ r.item.gate_pass === 'Y' ? '✓' : '–' }}</span>
                                        <span class="cs-label">{{ String(r.item.gate_note || '').startsWith('빠짐') ? '빠진 이유' : '게이트' }}</span>
                                        <span class="cs-value">{{ String(r.item.gate_note || '–').replace(/^빠짐\s*·\s*/, '') }}<template v-if="r.item.composite_rank_no"> · 프리미엄 {{ r.item.composite_rank_no }}위</template></span>
                                    </li>
                                    <li v-for="f in w2Facts(r.item)" :key="f.name" class="cs-row">
                                        <span class="cs-mark" aria-hidden="true">·</span>
                                        <span class="cs-label">{{ f.name }}</span>
                                        <span class="cs-value">{{ f.value }}</span>
                                    </li>
                                </ul>
                                <ul v-else class="cs-list">
                                    <li v-for="c in r.summary.rows" :key="c.label" class="cs-row" :class="{ off: !c.pass }">
                                        <span class="cs-mark" aria-hidden="true">{{ c.pass ? '✓' : '–' }}</span>
                                        <span class="cs-label">{{ c.label }}</span>
                                        <span class="cs-value">{{ c.value }}</span>
                                    </li>
                                </ul>
                            </div>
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

                    <!-- 홈에는 상위 3개만. 전체 목록은 매수추천 메뉴에서 본다. -->
                    <button type="button" class="more-btn" @click="goToBuyTarget">
                        전체 {{ sortedData.length }}개 자세히보기 ›
                    </button>
                </div>

                <div v-else-if="isLoading" class="reco-list">
                    <div class="skeleton-row" v-for="n in 4" :key="n"></div>
                </div>

                <div v-else class="empty-box">
                    <p v-if="homeSource === 'premium'">이 날짜에는 프리미엄 추천이 없어요. 시장 상황에 따라 매수를 쉬는 날일 수 있어요.</p>
                    <p v-else-if="homeSource === 'wave2'">이 날짜에는 눌림목 구간종목(2파 신호)이 없어요.</p>
                    <p v-else>분석된 데이터가 없습니다. 날짜를 변경해 보세요.</p>
                </div>
            </section>


            <p class="disclaimer">본 정보는 투자 권유가 아니며, 투자 판단의 책임은 투자자 본인에게 있습니다.</p>
        </main>

        <!-- ── 최우선 타겟 선택 시트 ── -->
        <teleport to="body">
            <transition name="sheet">
                <div v-if="sheetOpen" class="sheet-overlay" @click.self="sheetOpen = false">
                    <div class="sheet" role="dialog" aria-modal="true" aria-label="최우선 타겟 선택">
                        <div class="sheet-head">
                            <strong>최우선 타겟 선택</strong>
                            <button type="button" class="sheet-close" aria-label="닫기" @click="sheetOpen = false">✕</button>
                        </div>
                        <!-- '선택 안 함'은 종목이 아니라 해제 동작이다. 목록 첫 행에 두면 제목처럼 보이고 스크롤하면 사라져서
                             목록 밖에 고정한다. 앱은 하단에 네이티브 광고가 겹칠 수 있어 위쪽에 둔다. -->
                        <div class="sheet-none-wrap">
                            <button type="button" class="sheet-none" :class="{ on: !priorityTarget }" @click="selectPriority(null)">
                                <span class="sn-label"><template v-if="!priorityTarget">✓ </template>선택 안 함</span>
                                <span v-if="priorityTarget" class="sn-sub">{{ priorityTargetName || priorityTarget }} 해제</span>
                            </button>
                        </div>
                        <!-- 프리미엄 → 눌림목 구간종목 → 베이직 묶음(2026-12-20). 묶음 제목은 목록 안 머리글 -->
                        <ul class="sheet-list">
                            <template v-for="g in pickGroups" :key="g.key">
                                <li class="sheet-grp">{{ g.title }} <span>{{ g.items.length }}</span></li>
                                <li v-for="(item, i) in g.items" :key="g.key + item.stock_code">
                                    <button type="button" class="sheet-item" :class="{ on: item.stock_code === priorityTarget }" @click="selectPriority(item.stock_code)">
                                        <span class="si-rank">{{ String(i + 1).padStart(2, '0') }}</span>
                                        <span class="si-name">{{ item.stock_name }} <em>{{ item.stock_code }}</em></span>
                                        <span class="si-chg" :class="changeInfo(item).cls">{{ changeInfo(item).text }}</span>
                                        <span v-if="item.stock_code === priorityTarget" class="si-check" aria-label="선택됨">✓</span>
                                    </button>
                                </li>
                            </template>
                            <li v-if="!pickGroups.length" class="sheet-grp empty">이 날짜에는 고를 수 있는 추천 종목이 없어요.</li>
                        </ul>
                    </div>
                </div>
            </transition>
        </teleport>
    </div>
</template>

<script setup>
// 미니 봉차트는 chart.js·luxon·hammer 묶음(수백 KB)을 쓴다 → 비동기 컴포넌트로 받아 목록 글자가 먼저 뜨게 한다.
const CandlestickChart = defineAsyncComponent(() => import('./common/comp/CandlestickChart.vue'));
import { buyTargetCandleData, miniCandleOptions } from '@scripts/miniCandle.js';
import aibeesApi from '@scripts/aibeesApi.js';
import { assUserSession } from '@scripts/stores/user-stores.js';
import { hasRole, WORKER_ROLE, recoLevel } from '@scripts/useAccess.js';
import { NOTICE_LIST_PATH, NOTICE_DETAIL_PATH, noticeCategoryClass, noticeDateText } from '@scripts/notice.js';
import {
    numOrNull, formatNumber, hasValue, changeInfo,
    kstNowParts, isMarketOpenNow, weekdayKo, toYmdString, shiftDate, getLatestBatchDate,
    technicalRows, conditionCount, conditionSummary,
} from '@scripts/stockSignals.js';

const router = useRouter();
const userSession = assUserSession();
// 홈은 비로그인도 열린다. 최우선타겟처럼 계정에 묶인 기능은 로그인했을 때만 쓴다.
const isLoggedIn = computed(() => !!userSession.user.accessToken);
const userName = computed(() => userSession.getUserInfo || '');
const userInitial = computed(() => (userName.value?.[0] ?? '?').toUpperCase());

/* ── 최우선 타겟은 WORKER_USER(매매 사용자) 전용 ──
 * 권한은 서버(/master/menus/my 의 roles)가 준 값을 쓴다.
 * ※ 이건 화면 노출 정책이다. 최우선타겟 API(/stocks/buy-target/priority)는 로그인 사용자 본인 것만 다루며
 *   WORKER_USER 인지는 서버가 따로 검사하지 않는다(TODO: 필요하면 서버에서도 막는다). */
const isWorker = computed(() => hasRole(WORKER_ROLE));

/* ── 이동 ── */
const goToStockInfo = (stock_code, stock_name) => {
    // ymd: 상세 화면이 같은 날짜의 매수타겟 행(근거·재무·조건)을 찾는 데 쓴다.
    router.push({ path: '/stock/info', query: { stock_code, stock_name, ymd: selectedDate.value.replaceAll('-', '') } });
};
// 추천 성과 종목 → 종목 상세. 선택된 날짜가 아니라 그 종목이 추천된 날(p.ymd) 기준으로 연다.
const goToPerfStock = (p) => {
    router.push({ path: '/stock/info', query: { stock_code: p.stock_code, stock_name: p.stock_name, ymd: String(p.ymd).replaceAll('-', '') } });
};
const goToChart = (stock_code) => {
    router.push({ path: '/stock/chart', query: { code: stock_code } });
};
const goTo = (path) => { menuOpen.value = false; router.push(path); };

/* ── 계정 메뉴 ── */
const menuOpen = ref(false);
const accountRef = ref(null);
const onDocClick = (e) => {
    if (menuOpen.value && accountRef.value && !accountRef.value.contains(e.target)) menuOpen.value = false;
};
/* ── 헤더: 맨 위에서는 물결 가장자리, 스크롤하면 1px 구분선 ── */
const scrolled = ref(false);
const onScroll = () => {
    const next = window.scrollY > 8;
    if (next !== scrolled.value) scrolled.value = next;
};

// 히어로 칩: 조건 n/m + 충족한 신호 최대 2개 (기존 기술 플래그에서 뽑는다)
const heroChips = (item) => {
    // 눌림목 구간종목에서 고른 종목은 7개 조건 값이 없다 → 2파 신호 수치로 보여준다(2026-12-20)
    if (item && 'gate_pass' in item) {
        const vr = numOrNull(item.vol_ratio);
        return { cond: '눌림목 구간종목', signals: vr === null ? [] : [`거래량 ${vr.toFixed(1)}배`] };
    }
    const { pass, total } = conditionCount(item);
    return {
        cond: `조건 ${pass}/${total}`,
        signals: technicalRows(item).filter(r => r.pass).slice(0, 2).map(r => r.short),
    };
};

const onKeyDown = (e) => { if (e.key === 'Escape') { menuOpen.value = false; sheetOpen.value = false; } };
const logout = () => {
    menuOpen.value = false;
    userSession.logoutUser();      // pinia + sessionStorage + localStorage 초기화
    router.push('/login');
};

const resultData = ref([]);
const isLoading = ref(true);

/* ── 장 상태 ──
 * 선택한 날짜가 오늘(KST)이고 정규장(평일 09:00~15:30)이면 "장중". 그 외에는 마감 데이터다.
 * ※ 공휴일은 반영하지 않는다(TODO: 휴장일 데이터가 생기면 연동). */
const nowKst = ref(kstNowParts());
let clock = null;

const selectedDate = ref(getLatestBatchDate());
const dateInput = ref(null);

const todayDash = computed(() => toYmdString(nowKst.value.year, nowKst.value.month, nowKst.value.day));
const marketState = computed(() =>
    selectedDate.value === todayDash.value && isMarketOpenNow(nowKst.value) ? 'live' : 'closed');

const dateLabel = computed(() => {
    const [, m, d] = selectedDate.value.split('-');
    return `${m}.${d} (${weekdayKo(selectedDate.value)})`;
});
// 장중: '종가'라는 말을 쓰지 않는다(현재가와 같은 값이라 오해를 부른다). 마감 후: 종가 · MM/DD 마감.
const statusLabel = computed(() => {
    if (marketState.value === 'live') {
        const hh = String(nowKst.value.hour).padStart(2, '0');
        const mm = String(nowKst.value.minute).padStart(2, '0');
        return `장중 · ${hh}:${mm} 기준`;
    }
    const [, m, d] = selectedDate.value.split('-');
    return `종가 · ${m}/${d} 마감`;
});

onMounted(async () => {
    clock = setInterval(() => { nowKst.value = kstNowParts(); }, 30 * 1000);
    document.addEventListener('click', onDocClick, true);
    document.addEventListener('keydown', onKeyDown);
    window.addEventListener('scroll', onScroll, { passive: true });
    onScroll();
    loadMarketSnapshot();
    marketTimer = setInterval(loadMarketSnapshot, 60 * 1000);
    loadNotices();
    loadPerformance();
    await getStockMainData();
    loadPriorityTarget();
});
onBeforeUnmount(() => {
    clearInterval(clock);
    clearInterval(marketTimer);
    document.removeEventListener('click', onDocClick, true);
    document.removeEventListener('keydown', onKeyDown);
    window.removeEventListener('scroll', onScroll);
});

/* ── 시장 요약(코스피·코스닥·환율) ──
 * 서버가 1분 캐시하므로 화면도 1분마다 다시 부른다. 실패하면 직전 값을 그대로 둔다. */
const MARKET_PLACEHOLDER = [
    { key: 'kospi', label: '코스피', code: 'KOSPI' },
    { key: 'kosdaq', label: '코스닥', code: 'KOSDAQ' },
    { key: 'usdkrw', label: '원/달러', code: 'USD/KRW' },
];
const marketData = ref(MARKET_PLACEHOLDER);
let marketTimer = null;

const loadMarketSnapshot = async () => {
    try {
        const { data } = await aibeesApi.get('/api/v1/indicators/market-snapshot');
        if (Array.isArray(data?.data) && data.data.length) marketData.value = data.data;
    } catch (e) {
        // 홈 본문과 무관한 보조 정보라 조용히 무시.
    }
};

const dirOf = (n) => (n > 0 ? 1 : (n < 0 ? -1 : 0));
const clsOf = (n) => ['down', 'flat', 'up'][dirOf(n) + 1];
const signed = (n, digits) => `${n > 0 ? '+' : (n < 0 ? '−' : '')}${Math.abs(n).toFixed(digits)}`;
const priceText = (v) => {
    const n = numOrNull(v);
    return n === null ? '–' : n.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
};

// 스파크라인: viewBox 64×24 안에 최근 종가를 꺾은선으로. 위아래 2px 여백.
const sparkPoints = (values) => {
    const vs = (values || []).map(numOrNull).filter(v => v !== null);
    if (vs.length < 2) return null;
    const min = Math.min(...vs);
    const span = Math.max(...vs) - min || 1;
    return vs.map((v, i) => `${(i / (vs.length - 1) * 64).toFixed(1)},${(22 - (v - min) / span * 20).toFixed(1)}`).join(' ');
};

const indexCards = computed(() => marketData.value.filter(m => m.key !== 'usdkrw').map(m => {
    const r5 = numOrNull(m.rate_5d);
    const r20 = numOrNull(m.rate_20d);
    return {
        key: m.key,
        code: m.code ?? m.label,
        priceText: priceText(m.price),
        sparkPoints: sparkPoints(m.spark),
        sparkCls: clsOf(r20 ?? 0),
        periods: [
            { label: '5D', text: r5 === null ? '–' : `${signed(r5, 1)}%`, cls: clsOf(r5 ?? 0) },
            { label: '20D', text: r20 === null ? '–' : `${signed(r20, 1)}%`, cls: clsOf(r20 ?? 0) },
        ],
    };
}));

const fxItem = computed(() => {
    const m = marketData.value.find(x => x.key === 'usdkrw');
    if (!m) return null;
    const rate = numOrNull(m.rate);
    const change = numOrNull(m.change);
    const dir = dirOf(rate ?? 0);
    const mark = dir > 0 ? '▲' : (dir < 0 ? '▼' : '–');
    return {
        priceText: priceText(m.price),
        chgText: rate === null ? '' : `${mark}${change !== null && dir !== 0 ? ` ${Math.abs(change).toFixed(2)}` : ''} ${signed(rate, 2)}%`,
        cls: clsOf(rate ?? 0),
    };
});

/* ── 공지사항(최근 3건) ──
 * 보조 정보라 실패하면 섹션째 숨긴다. 상세에서 ‹ 를 누르면 홈으로 돌아오게 from=home 을 붙인다. */
const notices = ref([]);
const loadNotices = async () => {
    try {
        const { data } = await aibeesApi.get('/api/v1/notices', { params: { page: 0, size: 3 } });
        notices.value = Array.isArray(data?.data) ? data.data : [];
    } catch (e) {
        notices.value = [];
    }
};
const goToNotice = (n) => router.push({ path: NOTICE_DETAIL_PATH, query: { id: n.notice_id, from: 'home' } });

/* ── 전월 추천 성과 ──
 * 서버가 지난달 추천 종목의 "추천일 종가 → 5거래일 내 최고가" 수익률을 계산해 준다(6시간 캐시).
 * 보조 정보라 실패하면 섹션째 숨긴다. */
const perf = ref(null);
const loadPerformance = async () => {
    try {
        const { data } = await aibeesApi.get('/api/v1/stocks/buy-target/performance');
        perf.value = data?.data ?? null;
    } catch (e) {
        perf.value = null;
    }
};
const perfMonthLabel = computed(() => (perf.value ? `${Number(perf.value.ym.slice(4, 6))}월` : ''));
const pctText = (v) => {
    const n = numOrNull(v);
    return n === null ? '–' : `${signed(n, 1)}%`;
};
const mdText = (ymd) => `${Number(String(ymd).slice(4, 6))}/${Number(String(ymd).slice(6, 8))}`;

/* ── 홈 추천 목록: 베이직 · 프리미엄 · 눌림목 구간종목 탭(2026-12-14) ──
 * 예전엔 합친 목록(/buy-target)에서 고급 이상이면 reco_stages 2(프리미엄 + 모델 확률 + 외국인·기관 순매수)만 남겨
 * 프리미엄이 없는 날(대부분)은 목록이 비었고 베이직은 아예 안 보였다. 이제 로그인 사용자는 매수추천 화면처럼
 * 테이블별 API(/buy-target/table)로 탭마다 따로 읽는다. 비로그인은 그 API 를 못 쓰므로 예전 경로(서버가 베이직만 준다).
 * 최우선타겟 시트·히어로는 탭과 무관하게 프리미엄 → 눌림목 구간종목 → 베이직 목록에서 고른다(2026-12-20).
 * 워커는 프리미엄을 먼저 보고, 없으면 같은 순서로 다른 목록에서 그 종목을 찾아 산다. */
const HOME_TABS = computed(() => (isLoggedIn.value ? [
    { key: 'basic', label: '베이직' },
    ...(recoLv >= 2 ? [{ key: 'premium', label: '프리미엄' }, { key: 'wave2', label: '눌림목 구간종목' }] : []),
] : []));
const homeSource = ref('basic');
const premiumData = ref([]);
const wave2PickData = ref([]);    // 최우선타겟 시트용(눌림목 구간종목)
const basicPickData = ref([]);    // 최우선타겟 시트용(베이직)
const DEFAULT_SORT = { basic: 'rank_no', premium: 'composite_rank_no' };
const selectHomeSource = (key) => {
    if (homeSource.value === key) return;
    homeSource.value = key;
    if (DEFAULT_SORT[key] && SORT_OPTIONS.some(o => o.key === DEFAULT_SORT[key])) {
        sortKey.value = DEFAULT_SORT[key];
        sortDir.value = 'asc';
    }
    getStockMainData();
};

const fetchTable = async (source, ymd) => {
    const { data } = await aibeesApi.get('/api/v1/stocks/buy-target/table', { params: { ymd, source } });
    return Array.isArray(data?.data) ? data.data : [];
};

const getStockMainData = async () => {
    isLoading.value = true;
    const ymd = selectedDate.value.replaceAll('-', '');
    try {
        if (!isLoggedIn.value) {
            const { data } = await aibeesApi.get('/api/v1/stocks/buy-target', { params: { ymd } });
            resultData.value = Array.isArray(data?.data) ? data.data : [];
        } else {
            resultData.value = await fetchTable(homeSource.value, ymd);
        }
    } catch (e) {
        console.error(e);
        resultData.value = [];
    }
    finally {
        isLoading.value = false;
    }
    // 최우선타겟 후보 = 프리미엄 → 눌림목 구간종목 → 베이직(2026-12-20). 매매 사용자만 읽는다.
    //   워커는 프리미엄에 없으면 같은 순서로 다른 목록에서 찾아 산다(trade_worker repository.get_priority_fallback).
    const pickTable = async (src) => {
        if (homeSource.value === src && isLoggedIn.value) return resultData.value;
        try { return await fetchTable(src, ymd); } catch (e) { return []; }
    };
    if (isWorker.value && recoLv >= 2) {
        const [p, w, b] = await Promise.all(['premium', 'wave2', 'basic'].map(pickTable));
        premiumData.value = p; wave2PickData.value = w; basicPickData.value = b;
        // 탭 종목 수 — 이미 세 목록을 다 읽었으니 그 길이를 쓴다
        if (ymd === selectedDate.value.replaceAll('-', '')) {
            homeTabCounts.value = { premium: p.length, wave2: w.length, basic: b.length };
            homeCountsYmd = ymd;
        }
    } else {
        premiumData.value = []; wave2PickData.value = []; basicPickData.value = [];
        await loadHomeTabCounts(ymd);
    }
};

/* ── 탭 옆 종목 수(2026-12-20, 매수추천 화면과 같은 규칙): 선택 안 된 탭도 그 날짜 종목 수를 보여준다 ──
 * 매매 사용자는 최우선타겟 시트용으로 세 목록을 이미 읽으므로 그 길이를 쓰고(위),
 * 그 밖의 로그인 사용자는 다른 탭을 가벼운 목록(lite=1)으로 날짜당 한 번만 읽어 센다. */
const homeTabCounts = ref({});
let homeCountsYmd = null;
const loadHomeTabCounts = async (ymd) => {
    if (!isLoggedIn.value || HOME_TABS.value.length < 2) return;
    const cur = homeSource.value;
    const base = homeCountsYmd === ymd ? { ...homeTabCounts.value } : {};
    base[cur] = resultData.value.length;
    const todo = HOME_TABS.value.map(t => t.key).filter(k => k !== cur && base[k] === undefined);
    await Promise.all(todo.map(async (k) => {
        try {
            const { data } = await aibeesApi.get('/api/v1/stocks/buy-target/table', { params: { ymd, source: k, lite: 1 } });
            base[k] = Array.isArray(data?.data) ? data.data.length : null;
        } catch (e) {
            base[k] = null;
        }
    }));
    if (ymd !== selectedDate.value.replaceAll('-', '')) return;   // 그사이 날짜가 바뀌었으면 버린다
    homeTabCounts.value = base;
    homeCountsYmd = ymd;
};
const homeTabCount = (key) => {
    if (key === homeSource.value && !isLoading.value) return resultData.value.length;
    const n = homeTabCounts.value[key];
    return n === undefined || homeCountsYmd !== selectedDate.value.replaceAll('-', '') ? null : n;
};

const handleDateChange = () => getStockMainData();
const openDatePicker = () => dateInput.value?.showPicker?.();

/* ── 날짜 ±1 이동 (주말은 건너뛴다: 금요일에서 +1 → 바로 월요일, 월요일에서 -1 → 바로 금요일) ── */
const stepSelectedDate = (deltaDays) => {
    const [y, m, d] = selectedDate.value.split('-').map(Number);
    let next = shiftDate(y, m, d, deltaDays);
    while (next.weekday === 0 || next.weekday === 6) {
        next = shiftDate(next.year, next.month, next.day, deltaDays > 0 ? 1 : -1);
    }
    selectedDate.value = toYmdString(next.year, next.month, next.day);
    getStockMainData();
};

/* ══════════════ 매수타겟 정렬 ══════════════ */
// 고급 단계 이상에서만 값이 내려오는 기준(기본 단계·비로그인은 서버가 필드를 주지 않는다 — 매수추천 단계 참고)
const ADVANCED_SORT_KEYS = ['composite_rank_no', 'shape_proba'];
const SORT_ALL = [
    { key: 'composite_rank_no', label: '종합 순위', dir: 'asc',  ascLabel: '높은 순위 먼저', descLabel: '낮은 순위 먼저' },
    { key: 'rank_no',     label: '추천순위',     dir: 'asc',  ascLabel: '높은 순위 먼저', descLabel: '낮은 순위 먼저' },
    { key: 'score',       label: '점수',         dir: 'desc', ascLabel: '낮은 점수 먼저', descLabel: '높은 점수 먼저' },
    { key: 'volume',      label: '거래량',       dir: 'desc', ascLabel: '적은 순',        descLabel: '많은 순' },
    { key: 'shape_proba', label: '급등패턴 순위', dir: 'desc', ascLabel: '낮은 확률 먼저', descLabel: '높은 확률 먼저' },
];
const recoLv = recoLevel();
const SORT_OPTIONS = recoLv >= 2 ? SORT_ALL : SORT_ALL.filter(o => !ADVANCED_SORT_KEYS.includes(o.key));

// 2026-09 세션 후속: watch 게이트와 병행하는 2단계(top10→모멘텀 재정렬) 방식이 실전
// 시뮬레이션에서 재현성 있게 우수해 기본 정렬을 composite_rank_no 로 승격(고급 이상). 기본 단계는 추천순위.
const sortKey = ref('rank_no');   // 첫 탭은 베이직(추천순위). 프리미엄 탭으로 바꾸면 종합 순위(selectHomeSource)
const sortDir = ref('asc');

const currentSort = computed(
    () => SORT_OPTIONS.find(o => o.key === sortKey.value) ?? SORT_OPTIONS[0]);

// select 의 v-model 이 sortKey 를 이미 바꿔 놓은 뒤에 불린다. 정렬 기준이 바뀌면 방향을 그 기준의
// 기본값으로 되돌린다(예: 점수는 높은 순, 순위는 낮은 번호 먼저). 빼먹으면 "점수 ↑" 상태가
// 다른 기준으로 넘어가 의도와 반대로 정렬된다.
const onSortKeyChange = () => {
    sortDir.value = SORT_OPTIONS.find(o => o.key === sortKey.value)?.dir ?? 'desc';
};
const toggleSortDir = () => { sortDir.value = sortDir.value === 'desc' ? 'asc' : 'desc'; };

const sortNum = (v) => {
    if (v === null || v === undefined || v === '') return null;
    const n = Number(v);
    return Number.isNaN(n) ? null : n;
};

const sortedData = computed(() => {
    if (homeSource.value === 'wave2') return [...resultData.value];   // 서버 순서(게이트 통과 → 거래량 배수)
    const key = sortKey.value;
    const desc = sortDir.value === 'desc';
    return [...resultData.value].sort((a, b) => {
        const va = sortNum(a[key]);
        const vb = sortNum(b[key]);
        if (va === null && vb === null) return 0;
        if (va === null) return 1;      // null 은 방향 무관 항상 뒤
        if (vb === null) return -1;
        if (va !== vb) return desc ? vb - va : va - vb;
        return String(a.stock_code ?? '').localeCompare(String(b.stock_code ?? ''));
    });
});

/* ── 목록: 홈은 상위 3개만 보여준다. 전체는 "자세히보기" → 매수추천 메뉴(/stock/buy-target) ── */
const HOME_COUNT = 3;
const goToBuyTarget = () => router.push({ path: '/stock/buy-target' });

const rows = computed(() =>
    sortedData.value.slice(0, HOME_COUNT).map(item => ({
        item,
        chg: changeInfo(item),
        summary: conditionSummary(item),
    })));

// 정렬 기준·날짜가 바뀌면 처음 상태로. (최우선타겟은 서버 저장값이라 날짜를 넘나들어도 유지된다)
watch([sortKey, sortDir, selectedDate], () => {
    expandedCode.value = null;
});

/* ── 아코디언: 한 번에 하나만 펼침 ── */
const expandedCode = ref(null);
const toggleRow = (code) => { expandedCode.value = expandedCode.value === code ? null : code; };

/* ── 최우선타겟: 사용자가 매수추천 항목 중 하나를 직접 지정 ──
 * 서버(trade_buy_target_priority, 유저당 1건·날짜 무관 전역값)에 저장된다.
 * 다음 영업일 09:00 정규장 매수 라운드에서 worker(RecoBuyExecutor)가 이 값을 읽어
 * 그 날 매수타겟 1순위로 승격시키고, 라운드가 끝나면(매수 성공·스킵 무관) 1회성으로
 * 초기화한다 — 그래서 프론트도 "선택 즉시 서버에 반영"만 하고 별도 유효기간은 두지 않는다.
 */
const priorityTarget = ref(null);     // 현재 지정된 stock_code (없으면 null)
const priorityTargetName = ref('');   // 위 종목명 — 다른 날짜에서 지정된 경우 표시용
const sheetOpen = ref(false);

// 최우선타겟 시트 목록 = 프리미엄(종합순위 순) → 눌림목 구간종목(서버 순서) → 베이직(추천순위 순).
//   같은 종목이 여러 목록에 있으면 앞 묶음에만 둔다(워커도 프리미엄 → 눌림목 → 베이직 순으로 찾는다).
const pickGroups = computed(() => {
    const seen = new Set();
    const uniq = (list) => list.filter(i => !seen.has(i.stock_code) && seen.add(i.stock_code));
    const byRank = (key) => (a, b) => (sortNum(a[key]) ?? 999) - (sortNum(b[key]) ?? 999);
    return [
        { key: 'premium', title: '프리미엄', items: uniq([...premiumData.value].sort(byRank('composite_rank_no'))) },
        { key: 'wave2', title: '눌림목 구간종목', items: uniq([...wave2PickData.value]) },
        { key: 'basic', title: '베이직', items: uniq([...basicPickData.value].sort(byRank('rank_no'))) },
    ].filter(g => g.items.length);
});
const pickData = computed(() => pickGroups.value.flatMap(g => g.items));

/* ── 눌림목 구간종목 상세 수치(매수추천 화면과 같은 표기) ── */
const w2Num = (v, d) => (numOrNull(v) === null ? '–' : Number(v).toFixed(d));
const w2Facts = (it) => [
    { name: '거래량', value: numOrNull(it.vol_ratio) === null ? '–' : `${w2Num(it.vol_ratio, 1)}배 (20일 평균 대비)` },
    { name: '되돌림', value: w2Num(it.retr, 2) },
    { name: '1파 고점까지', value: numOrNull(it.to_h1) === null ? '–' : `+${(Number(it.to_h1) * 100).toFixed(0)}%` },
    { name: '변동성', value: numOrNull(it.vol_pct) === null ? '–' : `상위 ${Math.max(1, Math.round((1 - Number(it.vol_pct)) * 100))}%` },
];

const priorityItem = computed(() =>
    priorityTarget.value ? pickData.value.find(i => i.stock_code === priorityTarget.value) ?? null : null);

const loadPriorityTarget = async () => {
    if (!isLoggedIn.value || !isWorker.value) return;   // 게스트·비대상 사용자는 부르지 않는다
    try {
        const { data } = await aibeesApi.get('/api/v1/stocks/buy-target/priority');
        priorityTarget.value = data?.data?.stock_code ?? null;
        priorityTargetName.value = data?.data?.stock_name ?? '';
    } catch (e) {
        // 조회가 안 돼도 화면 자체는 정상 동작해야 하므로 조용히 무시.
        priorityTarget.value = null;
        priorityTargetName.value = '';
    }
};

const selectPriority = async (code) => {
    sheetOpen.value = false;
    if (!isWorker.value) return;
    const prevCode = priorityTarget.value;
    const prevName = priorityTargetName.value;
    try {
        if (!code) {
            await aibeesApi.delete('/api/v1/stocks/buy-target/priority');
            priorityTarget.value = null;
            priorityTargetName.value = '';
            return;
        }
        // 서버가 "그 ymd 매수타겟 목록에 실제 존재하는 종목인지"를 검증하므로
        // 지금 화면에 표시 중인 기준일(selectedDate)을 함께 보낸다.
        const ymd = selectedDate.value.replaceAll('-', '');
        const { data } = await aibeesApi.put('/api/v1/stocks/buy-target/priority', { ymd, stock_code: code });
        priorityTarget.value = code;
        priorityTargetName.value = data?.data?.stock_name ?? '';
    } catch (e) {
        alert(e?.response?.data?.error?.message || '최우선타겟 저장에 실패했습니다.');
        priorityTarget.value = prevCode;   // 실패했으니 선택 상태를 되돌린다
        priorityTargetName.value = prevName;
    }
};

/* ── 간이차트 (최근 120영업일 봉차트 + 20/60/120일선) ──
 * 기본 숨김 — "차트" 버튼으로 종목별 개별 토글. ChartStock.vue(전체 차트 페이지)와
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
// 비밀상회 — 색은 테마 토큰(var(--sc-*), sass/theme.css)

#home {
    min-height: 100vh;
    background: var(--sc-surface);
    color: var(--sc-text);
    text-align: left;
    font-family: 'Pretendard', 'IBM Plex Sans KR', -apple-system, 'Apple SD Gothic Neo', sans-serif;
    font-variant-numeric: tabular-nums;
}

/* ── 헤더 (v2 경량화) ── */
.home-header {
    background: var(--sc-surface);
    // 모바일: 스크롤해도 상단에 붙는다. top 은 노치/상태바(env) 아래 — 상태바 영역 자체는
    // App.vue 의 고정 덮개가 불투명하게 가린다(콘텐츠가 상태바 뒤로 비치지 않게).
    position: sticky;
    top: env(safe-area-inset-top, 0px);
    z-index: 50;
}

.hh-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 2px 8px 6px 16px;
}

.brand {
    display: inline-flex;
    align-items: center;
    gap: 7px;
    min-height: 44px;
    padding: 0;
    border: 0;
    background: transparent;
    cursor: pointer;

    .brand-logo { width: 28px; height: 28px; }
    .brand-name {
        font-family: 'Do Hyeon', 'Pretendard', sans-serif;
        font-size: 22px;
        color: var(--sc-text);
        letter-spacing: .3px;
    }
}

.hh-actions { display: flex; align-items: center; }

.icon-btn {
    width: 44px;
    height: 44px;
    border: 0;
    background: transparent;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    color: var(--sc-point-ink);
    cursor: pointer;
}

.avatar {
    width: 30px;
    height: 30px;
    border-radius: 15px;
    background: var(--sc-border);
    color: var(--sc-point-ink);
    font-weight: 700;
    font-size: 13px;
    display: inline-flex;
    align-items: center;
    justify-content: center;
}

.login-btn {
    min-height: 44px;
    padding: 0 12px;
    border: 0;
    background: transparent;
    color: var(--sc-point-ink);
    font-size: 14px;
    font-weight: 700;
    cursor: pointer;
}

// 맨 위: 같은 색의 물결 가장자리가 본문 위로 8px 늘어진다 / 스크롤: 1px 구분선으로 교체
.header-edge { position: relative; height: 0; }
.header-edge::after {
    content: '';
    position: absolute;
    left: 0;
    right: 0;
    top: 0;
    height: 8px;
    height: 1px;
    background: var(--sc-border);   // 양봉상회의 꿀 물결 대신 1px 구분선
    transition: opacity .15s ease;
}
.home-header.scrolled {
    .header-edge::after { opacity: 0; }
    .hh-row { box-shadow: 0 1px 0 var(--sc-border); }
}

.account { position: relative; }
.account-menu {
    position: absolute;
    right: 0;
    top: 46px;
    z-index: 60;
    min-width: 160px;
    margin: 0;
    padding: 6px;
    list-style: none;
    background: var(--sc-surface);
    border: 1px solid var(--sc-border-strong);
    border-radius: 12px;
    box-shadow: 0 10px 24px rgba(74, 40, 20, .16);

    .am-name { padding: 8px 10px 6px; font-size: 12px; color: var(--sc-text-sub); }
    button {
        width: 100%;
        min-height: 44px;
        padding: 0 10px;
        border: 0;
        border-radius: 8px;
        background: transparent;
        text-align: left;
        font-size: 14px;
        color: var(--sc-text);
        cursor: pointer;
        &:hover { background: var(--sc-bg); }
        &.danger { color: var(--sc-up); }
    }
}

/* ── 본문 ── */
.home-main {
    max-width: 640px;
    margin: 0 auto;
    padding: 14px 16px 24px;
    display: flex;
    flex-direction: column;
    gap: 16px;

    // 블록 구분: 블록의 첫 요소 위에 옅은 선 + 위아래 20px(위 = gap 16 + margin 4, 아래 = padding 20).
    //   시장 요약 | 광고 | 공지 | 추천 성과 | 광고 | 날짜·최우선 타겟·추천 종목(한 묶음) | 면책 문구
    > .hero-ad, > .notice, > .perf, > .date-nav, > .disclaimer {
        margin-top: 4px;
        padding-top: 20px;
        border-top: 1px solid var(--sc-border);
    }
}

/* ── 날짜 네비게이터 ── */
.date-nav {
    display: flex;
    align-items: center;
    justify-content: space-between;
}

.nav-btn {
    width: 44px;
    height: 44px;
    border: 0;
    background: transparent;
    color: var(--sc-point-ink);
    font-size: 22px;
    cursor: pointer;
}

.date-center { position: relative; }
.date-btn {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 2px;
    min-height: 44px;
    padding: 4px 12px;
    border: 0;
    background: transparent;
    color: var(--sc-text);
    cursor: pointer;
}
.date-main { display: inline-flex; align-items: center; gap: 6px; font-size: 17px; font-weight: 700; }
.date-status {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-size: 12px;
    color: var(--sc-text-sub);

    .dot { width: 6px; height: 6px; border-radius: 3px; background: var(--sc-text-sub); }
    &.live .dot { background: #E07A00; }
}
.hidden-input {
    position: absolute;
    left: 50%;
    bottom: 0;
    width: 1px;
    height: 1px;
    opacity: 0;
    pointer-events: none;
}

/* ── 시장 요약: 지수 카드 2장 + 원달러 한 줄 ── */
.market { display: flex; flex-direction: column; gap: 8px; }
.mk-cards { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
.mk-card {
    min-width: 0;
    padding: 12px 12px 10px;
    background: var(--sc-surface);
    border: 1px solid var(--sc-border);
    border-radius: 12px;
    display: flex;
    flex-direction: column;
    gap: 4px;
}
.mk-top { display: flex; align-items: center; justify-content: space-between; gap: 6px; }
.mk-code { font-size: 12px; font-weight: 600; letter-spacing: 1px; color: var(--sc-text-sub); }
.mk-spark {
    width: 64px;
    height: 24px;
    flex: none;
    &.up   { color: var(--sc-up); }
    &.down { color: var(--sc-down); }
    &.flat { color: var(--sc-text-sub); }
}
.mk-price { font-size: 22px; font-weight: 700; color: var(--sc-text); letter-spacing: -.3px; font-variant-numeric: tabular-nums; }
.mk-rates { display: flex; flex-wrap: wrap; column-gap: 12px; row-gap: 2px; }
.mk-rate {
    font-size: 11px;
    color: var(--sc-text-sub);
    white-space: nowrap;
    b { margin-left: 2px; font-size: 13px; font-weight: 600; font-variant-numeric: tabular-nums; }
    .up   { color: var(--sc-up); }
    .down { color: var(--sc-down); }
    .flat { color: var(--sc-text-sub); }
}
.mk-fx {
    display: flex;
    align-items: baseline;
    gap: 8px;
    padding: 0 4px;
    font-size: 12px;
    color: var(--sc-text-sub);
    font-variant-numeric: tabular-nums;
    .mk-fx-price { font-size: 14px; color: var(--sc-text); }
    .mk-fx-chg { font-weight: 600; }
    .up   { color: var(--sc-up); }
    .down { color: var(--sc-down); }
    .flat { color: var(--sc-text-sub); }
}

/* ── 최우선 타겟 히어로 ── */

.priority-hero {
    background: var(--sc-strong-bg);
    border-radius: 20px;
    padding: 18px 18px 16px;
    color: var(--sc-strong-text);
    display: flex;
    flex-direction: column;
    gap: 14px;

    .ph-top { display: flex; align-items: center; justify-content: space-between; }
    .ph-label {
        color: var(--sc-strong-text);
        font-size: 13px;
        font-weight: 600;
        letter-spacing: .2px;
    }
    .ph-change {
        border: 0;
        background: transparent;
        color: var(--sc-strong-text);
        font-size: 13px;
        min-height: 36px;
        padding: 0 2px;
        cursor: pointer;
    }

    .ph-body { display: flex; align-items: flex-end; justify-content: space-between; gap: 12px; }
    .ph-who { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
    // 긴 종목명은 2줄까지(말줄임 대신) — 가격 쪽 폭을 침범하지 않게 줄바꿈 허용
    .ph-name { font-size: 26px; font-weight: 700; line-height: 1.2; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; word-break: keep-all; overflow-wrap: anywhere; }
    .ph-code { font-size: 13px; color: var(--sc-text-mute); }
    .ph-px { display: flex; flex-direction: column; align-items: flex-end; gap: 2px; flex-shrink: 0; }
    // 이름이 길면(9자↑) 이름은 한 줄 전체 폭, 가격·등락은 그 아래 한 줄로
    .ph-body.stack {
        flex-direction: column;
        align-items: stretch;
        gap: 6px;
        .ph-px { flex-direction: row; align-items: baseline; justify-content: space-between; }
    }
    .ph-price { font-size: 26px; font-weight: 700; }
    .ph-chg {
        font-size: 14px;
        font-weight: 600;
        &.up   { color: var(--sc-strong-text); }
        &.down { color: var(--sc-strong-text); }
        &.flat { color: var(--sc-text-mute); }
    }

    // 근거: 조건 n/m(강조 칩) + 충족한 신호 칩
    .ph-chips { display: flex; flex-wrap: wrap; gap: 6px; }
    .ph-chip {
        border: 1px solid color-mix(in srgb, var(--sc-border) 32%, transparent);
        color: var(--sc-strong-text);
        font-size: 12px;
        padding: 5px 10px;
        border-radius: 999px;

        &.strong { border-color: var(--sc-point); color: var(--sc-point-ink); font-weight: 700; }
    }

    .ph-reason {
        margin: 0;
        font-size: 14px;
        line-height: 1.5;
        color: var(--sc-strong-text);
        background: rgba(0, 0, 0, .18);
        border-radius: 10px;
        padding: 10px 12px;
    }
    .ph-empty { margin: 0; font-size: 14px; line-height: 1.5; color: var(--sc-strong-text); }
    .ph-skeleton { height: 96px; border-radius: 12px; background: rgba(255, 255, 255, .12); animation: pulse 1.6s infinite ease-in-out; }

    .ph-cta {
        min-height: 50px;
        border: 0;
        border-radius: 14px;
        background: var(--sc-point);
        color: var(--sc-on-point);
        font-weight: 700;
        font-size: 16px;
        cursor: pointer;
    }
}

/* ── 리스트 헤더 ── */
.list-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin-bottom: 12px;

    h2 { margin: 0; font-size: 18px; font-weight: 700; }
    .count { color: var(--sc-point-ink); }
}
.list-tools { display: flex; align-items: center; gap: 4px; }
/* ── 베이직 · 프리미엄 · 눌림목 구간종목 탭(매수추천 화면과 같은 모양, 2026-12-14) ── */
.src-tabs {
    display: flex;
    gap: 18px;
    margin-bottom: 10px;
    border-bottom: 1px solid var(--sc-border);
    overflow-x: auto;
    white-space: nowrap;
    scrollbar-width: none;
}
.src-tab {
    position: relative;
    height: 40px;
    padding: 0;
    border: 0;
    background: none;
    color: var(--sc-text-sub);
    font: inherit;
    font-size: 15px;
    font-weight: 600;
    cursor: pointer;
    -webkit-tap-highlight-color: transparent;
    .count { margin-left: 5px; color: var(--sc-point-ink); }   // 탭 옆 종목 수(매수추천 화면과 같은 색)
    &.on {
        color: var(--sc-text);
        font-weight: 700;
        &::after { content: ''; position: absolute; left: 0; right: 0; bottom: -1px; height: 2px; background: var(--sc-text); }
    }
}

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

/* ── 컴팩트 리스트: 카드 없이 페이지 배경 위에 구분선으로만 나열 ── */
.reco-list {
    border-top: 1px solid var(--sc-border);
    display: flex;
    flex-direction: column;
}
.reco-item { border-bottom: 1px solid var(--sc-border); }

.reco-row {
    width: 100%;
    border: 0;
    background: transparent;
    padding: 16px 0;
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto;   // 순위는 종목명 줄 안에(아래 공백 없음)
    gap: 10px;
    align-items: center;
    text-align: left;
    cursor: pointer;
    color: var(--sc-text);
    font-family: inherit;

    .rank { font-family: 'Do Hyeon', 'Pretendard', sans-serif; font-size: 20px; line-height: 1; color: var(--sc-point-ink); flex-shrink: 0; margin-right: 2px; }
    .who { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
    .name-line { display: flex; flex-wrap: wrap; align-items: baseline; gap: 2px 6px; min-width: 0; }
    .name { font-size: 16px; font-weight: 600; max-width: 100%; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; flex-shrink: 0; }
    .code { font-size: 12px; color: var(--sc-text-sub); flex-shrink: 0; }
    .sector { font-size: 12px; color: var(--sc-text-sub); flex-shrink: 0; white-space: nowrap; }   // 업종(지수업종 중분류)
    .pri-mark { flex-shrink: 0; font-size: 12px; font-weight: 700; color: var(--sc-point-ink); }
    .px { display: flex; flex-direction: column; align-items: flex-end; gap: 4px; }
    .price { font-size: 17px; font-weight: 700; }
}

// 등락: 색뿐 아니라 ▲/▼ 기호와 절대값을 함께 쓴다
.chg {
    font-size: 13px;
    font-weight: 600;
    white-space: nowrap;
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

// 조건 요약
.cond-sum { display: flex; flex-direction: column; gap: 10px; }
.cs-list {
    margin: 0;
    padding: 0;
    list-style: none;
    border-top: 1px solid var(--sc-border);
}
.cs-row {
    display: grid;
    grid-template-columns: 16px auto minmax(0, 1fr);
    align-items: baseline;
    column-gap: 6px;
    padding: 9px 0;
    border-bottom: 1px solid var(--sc-border);
    font-size: 13px;

    .cs-mark { font-weight: 700; color: var(--sc-up); }
    .cs-label { font-weight: 600; color: var(--sc-text); white-space: nowrap; }
    .cs-value {
        justify-self: end;
        text-align: right;
        font-size: 12px;
        color: var(--sc-text);
        font-variant-numeric: tabular-nums;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
        max-width: 100%;
    }
    // 미충족: 기호·라벨·값 모두 회색으로 가라앉힌다
    &.off { .cs-mark, .cs-label, .cs-value { color: var(--sc-text-sub); font-weight: 400; } }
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

/* ── 공지사항 ── */
.notice {
    .list-head { margin-bottom: 4px; }
    .notice-all {
        border: 0;
        background: transparent;
        padding: 4px 0;
        font: inherit;
        font-size: 13px;
        color: var(--sc-text-sub);
        cursor: pointer;
    }
}
.notice-list { margin: 0; padding: 0; list-style: none; }
.notice-row {
    width: 100%;
    display: flex;
    align-items: baseline;
    gap: 8px;
    padding: 11px 0;
    border: 0;
    border-bottom: 1px solid var(--sc-border);
    background: transparent;
    color: var(--sc-text);
    text-align: left;
    font: inherit;
    cursor: pointer;

    .notice-cat { flex-shrink: 0; font-size: 12px; font-weight: 600; }
    .notice-title { flex: 1; min-width: 0; font-size: 14px; font-weight: 500; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .notice-date { flex-shrink: 0; font-size: 12px; color: var(--sc-text-sub); font-variant-numeric: tabular-nums; }
    // 카테고리 글자색 (NoticeList 와 같음)
    .cat-notice { color: var(--sc-point-ink); }
    .cat-maint  { color: var(--sc-up); }
    .cat-update { color: var(--sc-down); }
    .cat-event  { color: var(--sc-point-ink); }
    .cat-etc    { color: var(--sc-text-sub); }
}

/* ── 전월 추천 성과 ── */
.perf {
    .perf-basis { font-size: 12px; color: var(--sc-text-sub); }
}
.perf-kpi {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    padding: 4px 0 14px;
    border-bottom: 1px solid var(--sc-border);
}
.kpi {
    display: flex;
    flex-direction: column;
    gap: 2px;
    & + & { padding-left: 16px; border-left: 1px solid var(--sc-border); }
    .kpi-label { font-size: 12px; color: var(--sc-text-sub); }
    .kpi-val { font-size: 24px; font-weight: 700; letter-spacing: -.3px; font-variant-numeric: tabular-nums; color: var(--sc-text); }
    .kpi-sub { font-size: 11px; color: var(--sc-text-sub); }
    .up { color: var(--sc-up); }
    .down { color: var(--sc-down); }
}
.perf-list { margin: 0; padding: 0; list-style: none; }
.perf-row {
    width: 100%;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    min-height: 56px;
    padding: 10px 0;
    border: 0;
    border-bottom: 1px solid var(--sc-border);
    background: transparent;
    color: var(--sc-text);
    text-align: left;
    cursor: pointer;

    .who { display: flex; flex-direction: column; gap: 3px; min-width: 0; }
    .name-line { display: flex; align-items: baseline; gap: 6px; min-width: 0; }
    .rank { font-family: 'Do Hyeon', 'Pretendard', sans-serif; font-size: 18px; line-height: 1; color: var(--sc-point-ink); flex-shrink: 0; }
    .name { font-size: 15px; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
}
.perf-meta { font-size: 12px; color: var(--sc-text-sub); font-variant-numeric: tabular-nums; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.perf-ret {
    flex-shrink: 0;
    font-size: 16px;
    font-variant-numeric: tabular-nums;
    &.up { color: var(--sc-up); }
    &.down { color: var(--sc-down); }
}
.perf-note { margin: 10px 0 0; font-size: 11px; line-height: 1.5; color: var(--sc-text-sub); }

.disclaimer { margin: 0; font-size: 11px; line-height: 1.5; color: var(--sc-text-sub); text-align: center; }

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

/* ── 최우선 타겟 선택 시트 ── */
.sheet-overlay {
    position: fixed;
    inset: 0;
    z-index: 3000;
    background: color-mix(in srgb, var(--sc-strong-bg) 45%, transparent);
    display: flex;
    align-items: flex-end;
    justify-content: center;
}
.sheet {
    width: 100%;
    max-width: 640px;
    max-height: 72vh;
    display: flex;
    flex-direction: column;
    background: var(--sc-surface);
    border-radius: 18px 18px 0 0;
    padding-bottom: env(safe-area-inset-bottom, 0px);
    color: var(--sc-text);
    text-align: left;
}
.sheet-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 6px 8px 6px 18px;
    border-bottom: 1px solid var(--sc-border);
    strong { font-size: 16px; }
}
.sheet-close { width: 44px; height: 44px; border: 0; background: transparent; color: var(--sc-text-sub); font-size: 16px; cursor: pointer; }
.sheet-none-wrap { flex-shrink: 0; padding: 10px 16px; border-bottom: 1px solid var(--sc-border); }
.sheet-none {
    width: 100%;
    min-height: 48px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    padding: 0 14px;
    border: 1.5px solid var(--sc-point);
    border-radius: 10px;
    background: var(--sc-surface);
    color: var(--sc-point-ink);
    font-family: inherit;
    text-align: left;
    cursor: pointer;

    &.on { background: var(--sc-surface-2); }
    .sn-label { flex-shrink: 0; font-size: 15px; font-weight: 700; }
    .sn-sub { min-width: 0; font-size: 13px; color: var(--sc-text-sub); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
}
.sheet-list { flex: 1; min-height: 0; margin: 0; padding: 4px 8px 12px; list-style: none; overflow-y: auto; }
/* 최우선 타겟 시트 묶음 머리글(프리미엄 · 눌림목 구간종목 · 베이직) */
.sheet-grp {
    padding: 14px 10px 6px;
    font-size: 12px;
    font-weight: 700;
    color: var(--sc-text-sub);
    span { color: var(--sc-point-ink); margin-left: 2px; }
    &:first-child { padding-top: 6px; }
    &.empty { font-weight: 400; padding: 16px 10px; }
}
.sheet-item {
    width: 100%;
    min-height: 48px;
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 0 10px;
    border: 0;
    border-radius: 10px;
    background: transparent;
    text-align: left;
    cursor: pointer;
    font-family: inherit;
    color: var(--sc-text);

    &.on { background: var(--sc-surface-2); font-weight: 700; }
    .si-rank { font-family: 'Do Hyeon', 'Pretendard', sans-serif; font-size: 16px; color: var(--sc-point-ink); width: 24px; }
    .si-name { flex: 1; min-width: 0; font-size: 15px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
        em { font-style: normal; font-size: 12px; color: var(--sc-text-sub); margin-left: 4px; } }
    .si-chg { font-size: 12px; font-weight: 600; &.up { color: var(--sc-up); } &.down { color: var(--sc-down); } &.flat { color: var(--sc-text-sub); } }
    .si-check { flex-shrink: 0; font-size: 15px; font-weight: 700; color: var(--sc-point-ink); }
}
.sheet-enter-active, .sheet-leave-active { transition: opacity .18s ease; .sheet { transition: transform .22s ease; } }
.sheet-enter-from, .sheet-leave-to { opacity: 0; .sheet { transform: translateY(24px); } }

@keyframes pulse {
    0%, 100% { opacity: 1; }
    50% { opacity: .5; }
}

/* ── 데스크톱: 상단 내비(Lnb)가 브랜드를 보여주므로 로고 칩은 숨기고 헤더는 흐름에 둔다 ── */
@media (min-width: 640px) {
    .home-header { position: static; }
    .hh-row { justify-content: flex-end; }
    .brand { display: none; }
    .home-main { max-width: 720px; padding-top: 20px; }
}
</style>
