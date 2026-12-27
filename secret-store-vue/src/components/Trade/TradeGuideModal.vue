<template>
    <Teleport to="body">
        <div v-if="visible" class="guide-overlay" @click.self="close">
            <section class="guide-panel" role="dialog" aria-modal="true" aria-labelledby="guide-title">

                <header class="guide-head">
                    <div>
                        <h2 id="guide-title">자동매매 안내</h2>
                        <p class="sub">언제, 어떤 조건으로 사고 파는지 알려드려요</p>
                    </div>
                    <button type="button" class="btn-close" aria-label="닫기" @click="close">✕</button>
                </header>

                <nav class="guide-tabs" role="tablist">
                    <button v-for="t in TABS" :key="t.key" type="button" role="tab"
                        :aria-selected="tab === t.key" :class="{ on: tab === t.key }"
                        @click="tab = t.key">{{ t.label }}</button>
                </nav>

                <div ref="bodyRef" class="guide-body">

                    <!-- ═════════ 하루 흐름 ═════════ -->
                    <template v-if="tab === 'flow'">
                        <p class="lead">
                            <b>전날 저녁에 고른 종목을 다음 날 아침에 사고</b>, 그 뒤로는
                            장이 열려 있는 동안 가격을 계속 지켜보다가 조건에 닿으면 팝니다.
                        </p>

                        <ol class="timeline">
                            <li>
                                <span class="t-time">전날 10~20시</span>
                                <div class="t-body">
                                    <b class="t-title">매수추천 목록 갱신</b>
                                    <p>매시 정각에 추천 목록이 바뀝니다. 장중 목록은 참고용이에요.</p>
                                </div>
                            </li>
                            <li class="key">
                                <span class="t-time">전날 20:30</span>
                                <div class="t-body">
                                    <b class="t-title">다음 날 살 종목 확정</b>
                                    <p>마지막 배치가 '프리미엄' 목록을 확정합니다. 다음 날 아침 매수는 이 목록으로 해요.</p>
                                </div>
                            </li>
                            <li>
                                <span class="t-time">08:00</span>
                                <div class="t-body">
                                    <b class="t-title">프리마켓 선매수</b>
                                    <p>살 종목이 넥스트레이드(NXT) 거래 종목이면 <b>전날 종가 +2%</b> 이하 가격으로 먼저 사 둡니다.
                                        NXT 종목이 아니면 9시까지 기다려요.</p>
                                </div>
                            </li>
                            <li class="key">
                                <span class="t-time">09:00</span>
                                <div class="t-body">
                                    <b class="t-title">정리 → 매수</b>
                                    <p>먼저 보유 기간({{ holdDays }}거래일)이 다 찬 종목을 팔고, 이어서 오늘 살 종목을 시장가로 삽니다.</p>
                                </div>
                            </li>
                            <li v-if="realtimeOn">
                                <span class="t-time">09:05~15:20</span>
                                <div class="t-body">
                                    <b class="t-title">장중 실시간 매수 <em class="tag">켜짐</em></b>
                                    <p>장중에 팔고 나서 계좌가 비면, 그 시점 최신 추천 목록에서 다시 삽니다.</p>
                                </div>
                            </li>
                            <li>
                                <span class="t-time">08:00~20:00</span>
                                <div class="t-body">
                                    <b class="t-title">매도 감시</b>
                                    <p>가격이 손절선(-{{ sl }}%)에 닿거나 {{ stepOn ? '계단식 익절 조건이 되면' : `익절선(+${tp}%)에 닿으면` }} 바로 팝니다.
                                        산 날에도 바로 감시가 시작돼요.</p>
                                </div>
                            </li>
                        </ol>

                        <p class="note">주말·공휴일(휴장일)에는 아무것도 하지 않습니다.</p>
                    </template>

                    <!-- ═════════ 매수 ═════════ -->
                    <template v-else-if="tab === 'buy'">
                        <div class="rule">
                            <h3>무엇을 사나요?</h3>
                            <p>
                                매수추천의 <b>'프리미엄'</b> 종목만 삽니다. 큰 바닥에서 한 번 오르고 눌린 뒤
                                하락 추세선을 다시 넘어선 종목이에요. 정렬 순서대로 위에서부터 시도합니다.
                            </p>
                            <ul>
                                <li>프리미엄 종목이 없는 날은 <b>사지 않습니다</b>. 다른 종목으로 대신 채우지 않아요.</li>
                                <li>'눌림목'·'베이직' 탭은 참고용입니다. 사고 싶으면 아래 <b>최우선 타겟</b>으로 지정하세요.</li>
                            </ul>
                        </div>

                        <div class="rule">
                            <h3>몇 종목, 얼마나 사나요?</h3>
                            <template v-if="slots > 1">
                                <p>지금 설정은 <b>최대 {{ slots }}종목 분산 매수</b>입니다.</p>
                                <ul>
                                    <li>보유 종목이 {{ slots }}개보다 적으면 빈 자리 수만큼 위에서부터 삽니다.</li>
                                    <li>한 종목에 쓰는 돈은 <b>총자산 ÷ {{ slots }}</b>입니다.</li>
                                    <li>이미 가진 종목은 다시 사지 않아요.</li>
                                </ul>
                            </template>
                            <template v-else>
                                <p>지금 설정은 <b>한 번에 1종목</b>입니다.</p>
                                <ul>
                                    <li>계좌에 <b>보유 종목이 하나도 없을 때만</b> 삽니다. 들고 있는 종목이 있으면 그날은 쉬어요.</li>
                                    <li>주문 가능 현금의 <b>98%</b>를 씁니다(수수료·호가 여유분 2%).</li>
                                </ul>
                            </template>
                        </div>

                        <div class="rule">
                            <h3>9시에 가격이 너무 뛰었다면?</h3>
                            <p>
                                9시 현재가가 전날 종가보다 <b>{{ gap }}% 넘게 올라</b> 있으면 그 종목은 건너뛰고
                                다음 순위 종목을 봅니다. 전날보다 떨어져서 시작한 종목은 그대로 삽니다.
                            </p>
                            <p class="ex">예) 전날 종가 10,000원 → 9시 가격이 {{ won(10000 * (1 + gapRatio)) }}원보다 높으면 건너뜀</p>
                        </div>

                        <div class="rule">
                            <h3>최우선 타겟 (홈 화면에서 지정)</h3>
                            <p>내가 직접 고른 종목을 <b>그날 꼭 사고 싶을 때</b> 씁니다. 프리미엄·눌림목·베이직 중에서 고를 수 있어요.</p>
                            <ul>
                                <li>목록 맨 앞으로 올라가고, 위의 ±{{ gap }}% 제한을 받지 않습니다.</li>
                                <li v-if="slots > 1">빈 자리가 있을 때만 삽니다.</li>
                                <li v-else>다른 종목을 들고 있어도 그 종목만은 삽니다.</li>
                                <li><b>하루짜리</b>입니다. 9시 매수가 끝나면 지정이 풀려요.</li>
                            </ul>
                        </div>

                        <div class="rule">
                            <h3>장중 실시간 매수 <em class="tag" :class="{ off: !realtimeOn }">{{ realtimeOn ? '켜짐' : '꺼짐' }}</em></h3>
                            <p>
                                켜 두면 09:05~15:20 사이 계좌가 비었을 때 최신 추천 목록에서 다시 삽니다.
                                오늘 <b>손해 보고 판 종목은 다시 사지 않아요</b>.
                            </p>
                        </div>
                    </template>

                    <!-- ═════════ 매도 ═════════ -->
                    <template v-else-if="tab === 'sell'">
                        <p class="lead">아래 조건 중 <b>먼저 닿는 것</b>으로 전량 팝니다. 숫자는 내 현재 설정이에요.</p>

                        <div class="sell-cards">
                            <div class="s-card down">
                                <span class="s-label">손절</span>
                                <span class="s-val">-{{ sl }}%</span>
                                <p>산 가격보다 {{ sl }}% 내려가는 순간</p>
                            </div>
                            <div v-if="stepOn" class="s-card up">
                                <span class="s-label">계단식 익절</span>
                                <span class="s-val">+{{ stepStart }}%부터</span>
                                <p>+{{ stepStart }}%에 닿으면 매도선이 +{{ stepStart }}%에 생기고, {{ stepPct }}% 더 오를 때마다 매도선도 따라 올라가요.
                                    매도선 아래로 되밀리거나 +{{ stepMax }}%에 닿으면 팝니다</p>
                            </div>
                            <div v-else class="s-card up">
                                <span class="s-label">익절</span>
                                <span class="s-val">+{{ tp }}%</span>
                                <p>산 가격보다 {{ tp }}% 오르는 순간</p>
                            </div>
                            <div class="s-card">
                                <span class="s-label">보유 기간</span>
                                <span class="s-val">{{ holdDays }}거래일</span>
                                <p>손절·익절 없이 {{ holdDays }}거래일이 지나면 그날 아침 9시에 정리</p>
                            </div>
                            <div v-if="!stepOn" class="s-card" :class="{ dim: !trailOn }">
                                <span class="s-label">트레일링</span>
                                <span class="s-val">{{ trailOn ? '사용' : '미사용' }}</span>
                                <p v-if="trailOn">+{{ trailAct }}% 이상 오른 뒤, 최고가에서 일정 폭 밀리면</p>
                                <p v-else>꺼져 있어요</p>
                            </div>
                        </div>

                        <p class="ex">
                            예) 10,000원에 샀다면 → {{ won(10000 * (1 - sl / 100)) }}원 이하 손절 ·
                            <template v-if="stepOn">{{ won(10000 * (1 + stepStart / 100)) }}원에 닿은 뒤 그 아래로 되밀리면 익절</template>
                            <template v-else>{{ won(10000 * (1 + tp / 100)) }}원 이상 익절</template>
                        </p>

                        <div v-if="holdExtend" class="rule">
                            <h3>보유 기간 연장</h3>
                            <p>
                                {{ holdDays }}거래일이 됐어도 수익이 +2%를 넘고, 20일 평균선 위에 있고, 최근 3일 안에
                                최고가를 새로 썼다면 계속 들고 갑니다. 단 최대 {{ holdHard }}거래일까지만이에요.
                            </p>
                        </div>

                        <div class="rule">
                            <h3>언제 팔 수 있나요?</h3>
                            <ul>
                                <li><b>NXT 거래 종목</b>: 08:00~20:00 (08:50~09:00·15:30~15:40 제외)</li>
                                <li><b>KRX 전용 종목</b>: 09:00~15:30, 16:00~20:00</li>
                                <li>이 시간 밖에서 선에 닿으면 다음 거래 시간이 열릴 때 팝니다.</li>
                            </ul>
                        </div>

                        <div class="rule">
                            <h3>어떤 주문으로 파나요?</h3>
                            <p>
                                정규장(09:00~15:30)에는 <b>시장가</b>로 바로 팝니다.
                                프리마켓·애프터마켓은 시장가가 없어 현재가보다 조금 낮은 <b>지정가</b>로 내고,
                                안 팔리면 가격을 더 낮춰 다시 냅니다.
                            </p>
                        </div>
                    </template>

                    <!-- ═════════ 자주 묻는 질문 ═════════ -->
                    <template v-else>
                        <details v-for="(f, i) in faqs" :key="i" class="faq" :open="i === 0">
                            <summary>{{ f.q }}</summary>
                            <div class="faq-a">
                                <p v-if="f.a">{{ f.a }}</p>
                                <ul v-if="f.list"><li v-for="(l, j) in f.list" :key="j">{{ l }}</li></ul>
                            </div>
                        </details>
                    </template>
                </div>

                <footer class="guide-foot">
                    <button v-if="settingLink" type="button" class="btn-sub" @click="goSetting">내 설정 바꾸기</button>
                    <button type="button" class="btn-main" @click="close">확인</button>
                </footer>
            </section>
        </div>
    </Teleport>
</template>

<script setup>
/**
 * 트레이드 대시보드의 "자동매매 안내" 팝업.
 *
 * 매수·매도가 언제, 어떤 조건으로 되는지 사용자 문의가 반복돼서 만든 안내문이다(2026-12-20).
 * 숫자(손절·익절·보유기간·갭·분산 칸 수·실시간 매수)는 내 설정(GET /strategy/options)으로 채운다.
 *
 * ⚠ 문구는 워커 동작을 그대로 옮긴 것이다. 아래가 바뀌면 이 안내문도 같이 고칠 것:
 *   · 매수: py-stock-batch/app/trade_worker/modes/reco/buy_executor.py (갭 기본 1%, 프리미엄·최우선타겟만)
 *           buy_executor.py (예산 98%·분산 칸당 = 총자산÷N), main.py (08:00·09:00·09:05~15:20)
 *           config.py (NXT 지정가 +2%)
 *   · 매도: modes/reco/sell_executor.py (손절>익절>트레일링), shared/stock_shared/strategy/reco.py (타임스탑·연장)
 *           sell_executor.py (세션 창·지정가 재호가·수기 지정가 매도)
 *   · 일정: StockBuyCheckJob (10:00~20:00 매시 갱신 · 20:30 최종)
 */
const props = defineProps({
    visible: { type: Boolean, default: false },
    options: { type: Object, default: null },        // user_option_reco (대시보드가 이미 조회한 값)
    settingLink: { type: String, default: null },    // 매수·매도 설정 화면 경로
});
const emit = defineEmits(['close', 'go']);

const TABS = [
    { key: 'flow', label: '하루 흐름' },
    { key: 'buy',  label: '매수' },
    { key: 'sell', label: '매도' },
    { key: 'faq',  label: '자주 묻는 질문' },
];
const tab = ref('flow');
const bodyRef = ref(null);

watch(tab, () => { if (bodyRef.value) bodyRef.value.scrollTop = 0; });
watch(() => props.visible, (v) => {
    if (v) tab.value = 'flow';
    document.body.style.overflow = v ? 'hidden' : '';
});
onBeforeUnmount(() => { document.body.style.overflow = ''; });

const onKey = (e) => { if (e.key === 'Escape' && props.visible) close(); };
onMounted(() => window.addEventListener('keydown', onKey));
onBeforeUnmount(() => window.removeEventListener('keydown', onKey));

const close = () => emit('close');
const goSetting = () => emit('go', props.settingLink);

/* ── 내 설정값 (없으면 워커 기본값) ── */
const o = computed(() => props.options ?? {});
const num = (v, def) => {
    const n = Number(v);
    return v === null || v === undefined || v === '' || Number.isNaN(n) ? def : n;
};
const pctStr = (ratio) => (Math.round(ratio * 1000) / 10).toString();   // 0.1 → "10", 0.015 → "1.5"

const sl        = computed(() => pctStr(num(o.value.stop_loss_pct, 0.05)));
const tp        = computed(() => pctStr(num(o.value.take_profit_pct, 0.30)));
const stepOn    = computed(() => num(o.value.trail_step_use, 0) === 1);
const stepStart = computed(() => pctStr(num(o.value.trail_step_start_pct, 0.10)));
const stepPct   = computed(() => pctStr(num(o.value.trail_step_pct, 0.05)));
const stepMax   = computed(() => pctStr(num(o.value.trail_step_max_pct, 0.50)));
const trailOn   = computed(() => num(o.value.use_trailing, 1) === 1);
const trailAct  = computed(() => pctStr(num(o.value.trail_activate_pct, 0.08)));
const holdDays  = computed(() => num(o.value.max_hold_bars, 12));
const holdHard  = computed(() => num(o.value.max_hold_bars_hard, 20));
const holdExtend = computed(() => holdHard.value > holdDays.value);
// 갭 차단: 유저 값이 없거나 0 이하면 워커 기본 1%
const gapRatio  = computed(() => { const g = num(o.value.gap_block_pct, 0.01); return g > 0 ? g : 0.01; });
const gap       = computed(() => pctStr(gapRatio.value));
const slots     = computed(() => Math.min(Math.max(Math.trunc(num(o.value.max_slots, 1)), 1), 20));
const realtimeOn = computed(() => num(o.value.realtime_buy, 0) === 1);

const won = (v) => Math.round(v).toLocaleString();

const faqs = computed(() => [
    {
        q: '오늘 왜 안 샀나요?',
        list: [
            '프리미엄(2파 돌파 신호) 종목이 하나도 없는 날이었어요.',
            slots.value > 1
                ? `이미 ${slots.value}종목을 들고 있어서 빈 자리가 없었어요.`
                : '이미 들고 있는 종목이 있었어요(한 번에 1종목만 보유).',
            `9시 가격이 전날 종가보다 ±${gap.value}% 넘게 벌어져 후보가 모두 건너뛰어졌어요.`,
            '주문 가능 현금이 1주 가격보다 적었어요.',
            '자동매매가 정지 상태이거나 휴장일이었어요.',
        ],
    },
    {
        q: '산 날 바로 팔릴 수도 있나요?',
        a: `네. 사자마자 손절(-${sl.value}%)·익절(${stepOn.value ? `+${stepStart.value}%부터 계단식` : `+${tp.value}%`}) 감시가 시작됩니다. 장중에 크게 움직이면 그날 팔릴 수 있어요.`,
    },
    {
        q: '추천 목록이 낮에 계속 바뀌는데, 어떤 걸 사나요?',
        a: '낮 목록은 참고용입니다. 다음 날 아침에는 전날 20:30에 확정된 목록으로 삽니다. (장중 실시간 매수를 켜 두었다면, 장중에는 그 시점 최신 목록을 씁니다.)',
    },
    {
        q: '보유 기간은 어떻게 세나요?',
        a: `산 날은 빼고, 다음 거래일부터 하루씩 셉니다. 주말·공휴일은 세지 않아요. ${holdDays.value}일째 되는 날 아침 9시에 정리합니다.`,
    },
    {
        q: '제가 HTS·MTS로 직접 산 종목은요?',
        a: '계좌에 있는 종목은 자동으로 감시 대상에 들어갑니다. 그래서 직접 산 종목도 손절·익절·보유 기간 조건에 닿으면 팔릴 수 있어요. 원하는 가격에만 팔고 싶다면 수기 지정가 매도를 등록하세요.',
    },
    {
        q: '수기 지정가 매도를 등록하면 어떻게 되나요?',
        a: '그 종목은 자동 손절·익절 대신 등록한 가격만 봅니다. 손절용으로 낮은 가격을 걸 때는 꼭 "이하로 떨어지면" 방향으로 등록하세요. "이상" 으로 걸면 내려갈 때 팔리지 않습니다.',
    },
    {
        q: '자동매매를 정지하면 들고 있는 종목은요?',
        a: '새로 사지만 않고, 들고 있는 종목의 손절·익절 감시는 계속됩니다.',
    },
    {
        q: '조건을 바꾸고 싶어요.',
        a: '손절·익절·보유 기간·갭 기준·분산 칸 수·실시간 매수는 내 설정에서 바꿀 수 있고, 다음 매매부터 바로 반영됩니다. 추천 종목을 고르는 기준은 모든 사용자 공통이라 바꿀 수 없어요.',
    },
]);
</script>

<style scoped lang="scss">
.guide-overlay {
    position: fixed;
    inset: 0;
    z-index: 1200;
    background: rgba(0, 0, 0, .45);
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 16px;
}

.guide-panel {
    width: min(560px, 100%);
    max-height: min(86vh, 760px);
    display: flex;
    flex-direction: column;
    background: var(--sc-surface);
    color: var(--sc-text);
    border: 1px solid var(--sc-border);
    border-radius: 16px;
    overflow: hidden;
    text-align: left;
    font-family: 'Pretendard', -apple-system, sans-serif;
    font-variant-numeric: tabular-nums;
}

/* 모바일: 아래에서 올라오는 시트 */
@media (max-width: 600px) {
    .guide-overlay { align-items: flex-end; padding: 0; }
    .guide-panel {
        max-height: 92vh;
        border-radius: 18px 18px 0 0;
        border-bottom: 0;
        padding-bottom: env(safe-area-inset-bottom, 0px);
    }
}

// 머리·탭·하단은 줄어들지 않게 고정하고, 본문만 스크롤한다(본문이 길면 탭 줄이 눌려 잘리던 문제).
.guide-head, .guide-tabs, .guide-foot { flex: none; }

.guide-head {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 12px;
    padding: 18px 16px 10px 20px;

    h2 { margin: 0; font-size: 19px; font-weight: 700; }
    .sub { margin: 4px 0 0; font-size: 13px; color: var(--sc-text-sub); }
}
.btn-close {
    flex: none;
    width: 36px; height: 36px;
    border: 0; border-radius: 10px;
    background: transparent;
    color: var(--sc-text-sub);
    font-size: 16px;
    cursor: pointer;
    &:hover { background: var(--sc-surface-2); }
}

.guide-tabs {
    display: flex;
    gap: 6px;
    padding: 0 16px 12px;
    border-bottom: 1px solid var(--sc-border);
    overflow-x: auto;
    scrollbar-width: none;
    &::-webkit-scrollbar { display: none; }

    button {
        flex: none;
        padding: 8px 14px;
        border: 1px solid var(--sc-border);
        border-radius: 999px;
        background: var(--sc-surface);
        color: var(--sc-text-sub);
        font-size: 14px;
        font-weight: 600;
        cursor: pointer;
        &.on {
            background: var(--sc-point);
            border-color: var(--sc-point);
            color: var(--sc-on-point);
        }
    }
}

.guide-body {
    flex: 1;
    overflow-y: auto;
    overscroll-behavior: contain;
    padding: 16px 20px 20px;
    font-size: 14px;
    line-height: 1.6;

    p { margin: 0; }
    b { font-weight: 700; color: var(--sc-text); }
    ul { margin: 6px 0 0; padding-left: 18px; }
    li + li { margin-top: 4px; }
}

.lead { margin-bottom: 14px !important; color: var(--sc-text); }
.note { margin-top: 14px !important; font-size: 13px; color: var(--sc-text-sub); }
.ex {
    margin-top: 8px !important;
    padding: 8px 12px;
    border-radius: 10px;
    background: var(--sc-surface-2);
    font-size: 13px;
    color: var(--sc-text-sub);
}

.tag {
    display: inline-block;
    margin-left: 4px;
    padding: 1px 8px;
    border-radius: 999px;
    background: var(--sc-point);
    color: var(--sc-on-point);
    font-size: 11px;
    font-style: normal;
    font-weight: 700;
    vertical-align: 2px;
    &.off { background: var(--sc-surface-2); color: var(--sc-text-sub); }
}

/* ── 하루 흐름 타임라인 ── */
.timeline {
    list-style: none;
    margin: 0;
    padding: 0;

    li {
        position: relative;
        display: grid;
        grid-template-columns: 92px 1fr;
        gap: 12px;
        padding: 0 0 16px;
        margin: 0;

        // 세로 선
        &::before {
            content: '';
            position: absolute;
            left: 99px; top: 8px; bottom: -8px;
            width: 2px;
            background: var(--sc-border);
        }
        &:last-child::before { display: none; }
        // 점
        &::after {
            content: '';
            position: absolute;
            left: 95px; top: 6px;
            width: 10px; height: 10px;
            border-radius: 50%;
            background: var(--sc-surface);
            border: 2px solid var(--sc-border-strong);
        }
        &.key::after { background: var(--sc-point); border-color: var(--sc-point-ink); }
    }
    .t-time { font-size: 13px; font-weight: 700; color: var(--sc-text-sub); text-align: right; padding-top: 1px; }
    .t-body {
        padding-left: 12px;
        .t-title { display: block; font-size: 15px; }
        p { margin-top: 2px; font-size: 13px; color: var(--sc-text-sub); }
    }
}

/* ── 규칙 블록 ── */
.rule {
    padding: 14px 0;
    border-top: 1px solid var(--sc-border);
    &:first-child { border-top: 0; padding-top: 0; }

    h3 { margin: 0 0 6px; font-size: 15px; font-weight: 700; }
    p + p { margin-top: 6px; }
}

/* ── 매도 카드 ── */
.sell-cards {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 8px;
}
.s-card {
    display: flex;
    flex-direction: column;
    gap: 2px;
    padding: 12px;
    border: 1px solid var(--sc-border);
    border-radius: 12px;
    background: var(--sc-surface);

    .s-label { font-size: 12px; font-weight: 600; color: var(--sc-text-sub); }
    .s-val { font-size: 20px; font-weight: 700; }
    p { font-size: 12px; color: var(--sc-text-sub); line-height: 1.45; }

    &.up .s-val { color: var(--sc-up); }
    &.down .s-val { color: var(--sc-down); }
    &.dim .s-val { color: var(--sc-text-mute); }
}
.sell-cards + .ex { margin-bottom: 4px !important; }
.sell-cards ~ .rule:first-of-type { margin-top: 10px; }

/* ── FAQ ── */
.faq {
    border-bottom: 1px solid var(--sc-border);

    summary {
        list-style: none;
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 12px;
        padding: 14px 0;
        font-size: 15px;
        font-weight: 600;
        cursor: pointer;
        &::-webkit-details-marker { display: none; }
        &::after {
            content: '›';
            flex: none;
            color: var(--sc-text-sub);
            font-size: 18px;
            transition: transform .15s ease;
        }
    }
    &[open] summary::after { transform: rotate(90deg); }
    .faq-a { padding: 0 0 14px; color: var(--sc-text-sub); }
}

/* ── 하단 버튼 ── */
.guide-foot {
    display: flex;
    gap: 8px;
    padding: 12px 16px;
    border-top: 1px solid var(--sc-border);

    button {
        flex: 1;
        min-height: 46px;
        border-radius: 12px;
        font-size: 15px;
        font-weight: 700;
        cursor: pointer;
    }
    .btn-sub { border: 1px solid var(--sc-border); background: var(--sc-surface); color: var(--sc-text); }
    .btn-main { border: 0; background: var(--sc-point); color: var(--sc-on-point); }
}

@media (prefers-reduced-motion: reduce) {
    .faq summary::after { transition: none; }
}
</style>
