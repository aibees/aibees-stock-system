<template>
    <div id="sell-param-setting">
        <BrandHeader :title="title" back="/trade" />

        <div class="contents">

            <!-- ── 상단 타이틀 ── -->
            <section class="head-desc">
                <div class="head-right">
                    <button class="btn-refresh" @click="fetchOptions" :disabled="isLoading">
                        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor"
                            stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round">
                            <path d="M23 4v6h-6" /><path d="M1 20v-6h6" />
                            <path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10" />
                            <path d="M20.49 15a9 9 0 0 1-14.85 3.36L1 14" />
                        </svg>
                        초기화
                    </button>
                </div>
            </section>

            <!-- ── 모드 탭 ── -->
            <nav class="mode-tab-nav">
                <button v-for="m in MODE_TABS" :key="m.code" type="button"
                    :class="['mode-tab-btn', { active: activeMode === m.code }]"
                    @click="activeMode = m.code">
                    <span class="mt-code">{{ m.code }}</span>
                    <span class="mt-name">{{ m.name }}</span>
                </button>
            </nav>

            <!-- ══════════ RECO(추천매수) : 현행 설정 ══════════ -->
            <template v-if="activeMode === 'RECO'">

            <!-- ── 매도 판정 우선순위: 한 줄 (손절 › 익절 › 트레일링 › 타임스탑) ── -->
            <section class="priority-bar" aria-label="매도 판정 우선순위">
                <span class="pb-title">판정 순서</span>
                <ol class="pb-steps">
                    <template v-for="(st, i) in PRIORITY_STEPS" :key="st.id">
                        <li v-if="i > 0" class="pb-sep" aria-hidden="true">›</li>
                        <li class="pb-step"><b>{{ st.n }}</b>{{ st.name }}</li>
                    </template>
                </ol>
            </section>

            <!-- ── 로딩 스켈레톤 ── -->
            <div v-if="isLoading" class="loader-rows">
                <div v-for="n in 5" :key="n" class="skeleton-row"></div>
            </div>

            <form v-else class="setting-form" @submit.prevent="save">

                <!-- ════════ A ~ D 그룹 카드 ════════ -->
                <section v-for="g in GROUPS" :key="g.id" class="setting-card">
                    <header class="card-head">
                        <div class="ch-left">
                            <span class="prio-badge">{{ g.priority }}</span>
                            <h3>{{ g.title }}</h3>
                        </div>

                        <!-- 그룹 마스터 토글 -->
                        <button v-if="g.master" type="button"
                            :class="['toggle-btn', isOn(g.master) ? 'active' : 'inactive']"
                            role="switch" :aria-checked="isOn(g.master)"
                            @click="toggleBool(g.master)">
                            <span class="toggle-knob"></span>
                        </button>
                    </header>

                    <div class="field-list">
                        <div v-for="f in g.fields" :key="f.k"
                            :class="['field-row', { disabled: isDisabled(f.k) }]">

                            <!-- 라벨 줄 -->
                            <div class="fr-head">
                                <label :for="f.k">
                                    {{ f.label }}
                                    <span v-if="f.unit" class="fr-unit">({{ f.unit }})</span>
                                </label>
                                <div class="fr-right">
                                    <span class="fr-def">
                                        기본 {{ defDisplay(f) }}<template v-if="f.unit === '%' && f.def !== null">%</template>
                                    </span>
                                    <button v-if="f.type !== 'bool' && f.type !== 'enum'" type="button"
                                        class="btn-null" :title="f.def === null ? '비워서 미사용(null)' : '기본값 따름(null)'"
                                        :disabled="isDisabled(f.k)"
                                        @click="form[f.k] = ''">{{ f.nullLabel ?? '기본값' }}</button>
                                </div>
                            </div>

                            <!-- 컨트롤 -->
                            <!-- bool -->
                            <div v-if="f.type === 'bool'" class="fr-ctrl bool-ctrl">
                                <button type="button"
                                    :class="['toggle-btn', isOn(f.k) ? 'active' : 'inactive']"
                                    role="switch" :aria-checked="isOn(f.k)"
                                    :disabled="isDisabled(f.k)"
                                    @click="toggleBool(f.k)">
                                    <span class="toggle-knob"></span>
                                </button>
                                <span class="bool-text">{{ isOn(f.k) ? '사용' : '미사용' }}</span>
                            </div>

                            <!-- enum(radio) -->
                            <div v-else-if="f.type === 'enum'" class="fr-ctrl enum-ctrl">
                                <label v-for="o in f.options" :key="o.v"
                                    :class="['radio-chip', { on: form[f.k] === o.v, off: isDisabled(f.k) }]">
                                    <input type="radio" :name="f.k" :value="o.v"
                                        v-model="form[f.k]" :disabled="isDisabled(f.k)" />
                                    {{ o.label }}
                                </label>
                            </div>

                            <!-- stepper (정수 소범위) -->
                            <div v-else-if="f.ui === 'stepper'" class="fr-ctrl stepper-ctrl">
                                <button type="button" class="st-btn" :disabled="isDisabled(f.k)"
                                    @click="bump(f, -1)">−</button>
                                <input :id="f.k" type="number" class="st-input"
                                    :value="form[f.k]" @input="onNumInput(f, $event)"
                                    :min="f.min" :max="f.max" :step="f.step"
                                    :placeholder="String(defDisplay(f))"
                                    :disabled="isDisabled(f.k)" inputmode="numeric" />
                                <button type="button" class="st-btn" :disabled="isDisabled(f.k)"
                                    @click="bump(f, 1)">+</button>
                                <span class="st-unit">{{ f.unit }}</span>
                            </div>

                            <!-- slider + number (양방향 동기화) -->
                            <div v-else class="fr-ctrl slider-ctrl">
                                <input type="range" class="sl-range"
                                    :value="sliderVal(f)" @input="onNumInput(f, $event)"
                                    :min="f.min" :max="sliderMax(f)" :step="f.step"
                                    :disabled="isDisabled(f.k)" />
                                <div class="sl-num">
                                    <input :id="f.k" type="number"
                                        :value="form[f.k]" @input="onNumInput(f, $event)"
                                        :min="f.min" :max="f.max" :step="f.step"
                                        :placeholder="String(defDisplay(f))"
                                        :disabled="isDisabled(f.k)" inputmode="decimal" />
                                    <span class="sl-unit">{{ f.unit }}</span>
                                </div>
                            </div>

                            <span v-if="errors[f.k]" class="field-error">{{ errors[f.k] }}</span>
                        </div>

                        <!-- 백엔드 미지원 항목(변수화 예정) -->
                        <!-- <div v-if="g.id === 'A'" class="field-row disabled pending">
                            <div class="fr-head">
                                <label>ema20 위면 손절 보류</label>
                                <span class="fr-def">기본 ON</span>
                            </div>
                            <div class="fr-ctrl bool-ctrl">
                                <button type="button" class="toggle-btn active" disabled>
                                    <span class="toggle-knob"></span>
                                </button>
                                <span class="bool-text">사용</span>
                            </div>
                            <span class="field-hint">
                                현재 전략 코드에 고정되어 있습니다. 조정하려면 백엔드
                                <code>stop_require_below_ema20</code> 컬럼 신설이 필요합니다.
                            </span>
                        </div> -->
                    </div>
                </section>

                <!-- ════════ E. 실행·안전 (read-only) ════════ -->
                <section class="setting-card exec-card">
                    <header class="card-head">
                        <div class="ch-left">
                            <span class="prio-badge exec">ENV</span>
                            <h3>실행 · 안전</h3>
                        </div>
                    </header>

                    <div class="exec-list">
                        <div v-for="e in EXEC_FIELDS" :key="e.k" class="exec-row">
                            <div class="ex-left">
                                <span class="ex-label">{{ e.label }}</span>
                            </div>
                            <div class="ex-right">
                                <span class="ex-value">{{ e.def }}<i>{{ e.unit }}</i></span>
                                <span class="ex-key">{{ e.k }}</span>
                            </div>
                        </div>
                    </div>
                </section>

                <!-- ════════ 저장 바 ════════ -->
                <div class="save-bar">
                    <span class="dirty-note" v-if="isDirty">변경된 항목 {{ dirtyCount }}건</span>
                    <span class="dirty-note clean" v-else>변경 사항 없음</span>
                    <button type="button" class="btn-reset" @click="resetForm" :disabled="!isDirty || isSaving">되돌리기</button>
                    <button type="submit" class="btn-save" :disabled="!isDirty || isSaving || hasError">
                        {{ isSaving ? '저장 중…' : '저장' }}
                    </button>
                </div>
            </form>
            </template>

            <!-- ══════════ ETF_SWITCH(ETF 교대) : 준비중 ══════════ -->
            <section v-else class="mode-empty">
                <span class="me-code">{{ activeMode }}</span>
                <h3>{{ currentModeName }}</h3>
                <p>이 모드의 매도조건 설정은 아직 준비중입니다.</p>
            </section>
        </div>
    </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted } from 'vue';
import aibeesApi from '@scripts/aibeesApi.js';
import mariaToast from '@scripts/mariaToast.js';

const title = ref('매도 설정');

/* ═══════════════════════════════════════════════════════════
 * 운용 모드 탭 (RECO 만 현행 설정, ETF_SWITCH 는 준비중)
 * ═══════════════════════════════════════════════════════════ */
const MODE_TABS = [
    { code: 'RECO', name: '추천매수' },
    { code: 'ETF_SWITCH', name: 'ETF 교대' },
];
const activeMode = ref('RECO');
const currentModeName = computed(
    () => MODE_TABS.find(m => m.code === activeMode.value)?.name ?? ''
);

/* ═══════════════════════════════════════════════════════════
 * 필드 메타
 *  - def  : 전략 클래스 기본값(내부 저장 단위. % 계열은 소수)
 *  - unit : '%' 이면 화면 표시는 ×100, 전송은 ÷100
 *  - min/max/step 은 화면 표시 단위 기준
 * ═══════════════════════════════════════════════════════════ */
const GROUPS = [
    {
        id: 'A', priority: 1, short: '손절', title: '손실 감수매도 기준',
        fields: [
            {
                k: 'stop_loss_pct',
                label: '손실',
                unit: '%',
                type: 'pct',
                def: 0.05,
                min: 2,
                max: 15,
                step: 0.5,
            },
        ],
    },
    {
        id: 'B', priority: 2, short: '익절', title: '이익 실현매도 기준',
        fields: [
            {
                k: 'take_profit_pct', label: '이익', unit: '%', type: 'pct', def: 0.30,
                min: 5, max: 100, step: 5,
            },
            { k: 'trail_step_use', label: '계단식 익절', type: 'bool', def: 0 },
            {
                k: 'trail_step_start_pct', label: '첫 계단', unit: '%', type: 'pct', def: 0.10,
                min: 3, max: 50, step: 1,
            },
            {
                k: 'trail_step_pct', label: '계단 간격', unit: '%', type: 'pct', def: 0.05,
                min: 1, max: 20, step: 1,
            },
            {
                k: 'trail_step_max_pct', label: '마지막 계단(도달하면 바로 매도)', unit: '%', type: 'pct', def: 0.50,
                min: 10, max: 100, step: 5,
            },
        ],
    },
    {
        id: 'C', priority: 3, short: '트레일링', title: '트레일링 스탑',
        master: 'use_trailing',
        fields: [
            {
                k: 'trail_activate_pct', 
                label: '활성화 기준', 
                unit: '%', 
                type: 'pct', 
                def: 0.08,
                min: 0, 
                max: 50, 
                step: 1,
            },
            {
                k: 'k_trail_atr', 
                label: 'ATR 배수 (k)', 
                unit: '배', 
                type: 'float', 
                def: 3.0,
                min: 1, 
                max: 6, 
                step: 0.5,
            },
            {
                k: 'trail_drawdown_pct', 
                label: '고점 대비 하락', 
                unit: '%', 
                type: 'pct',
                def: 0.04, 
                nullLabel: '미사용', 
                nullSlider: 5,
                min: 1, 
                max: 30, 
                step: 0.5,
            },
            {
                k: 'trail_dual',
                label: 'ATR 라인과 이중 감시',
                type: 'bool',
                def: 1,
            },
            {
                k: 'trail_fib_use',
                label: '피보나치 되돌림 허용',
                type: 'bool',
                def: 0,
            },
            {
                k: 'trail_fib_level',
                label: '되돌림 비율',
                type: 'enum',
                def: '0.382',
                options: [
                    { v: '0.382', label: '38.2%' },
                    { v: '0.5',   label: '50%' },
                    { v: '0.618', label: '61.8%' },
                ],
            },
        ],
    },
    {
        id: 'D', priority: 4, short: '타임스탑', title: '동적 타임스탑',
        fields: [
            {
                k: 'max_hold_bars', label: '보유 한도', unit: '봉', type: 'int', def: 12,
                min: 3, max: 60, step: 1,
            },
            {
                k: 'time_stop_extend', label: '추세 생존 시 연장', type: 'bool', def: 1,
            },
            {
                k: 'time_stop_band', label: '정체 판정 수익밴드', unit: '%', type: 'pct', def: 0.02,
                min: 0, max: 10, step: 0.5,
            },
            {
                k: 'time_stop_grace', label: '신고가 grace 봉수', unit: '봉', type: 'int', def: 3,
                min: 0, max: 10, step: 1, ui: 'stepper',
            },
            {
                k: 'max_hold_bars_hard', label: '절대 보유 한도', unit: '봉', type: 'int', def: 20,
                min: 3, max: 120, step: 1,
            },
        ],
    },
];

/* 매도 판정 우선순위(화면의 한 줄 표시). GROUPS 의 priority 순서를 그대로 쓴다 — 최대 4개 */
const PRIORITY_STEPS = GROUPS
    .filter(g => g.short)
    .sort((a, b) => a.priority - b.priority)
    .slice(0, 4)
    .map(g => ({ id: g.id, n: g.priority, name: g.short }));

/* E 그룹 — worker env (read-only) */
const EXEC_FIELDS = [
    {
        k: 'SELL_RETRY_COOLDOWN_SEC', label: '매도 실패 재시도 쿨다운', def: 60, unit: '초',
    },
    {
        k: 'SELL_MAX_FAILS', label: '연속 실패 자동 비활성 임계', def: 5, unit: '회',
    },
];

/* 마스터 토글은 폼 필드로도 관리해야 하므로 별도 등록 */
const MASTER_FIELDS = [{ k: 'use_trailing', type: 'bool', def: 1 }];

const ALL_FIELDS = [
    ...MASTER_FIELDS,
    ...GROUPS.flatMap(g => g.fields),
];
const FIELD_MAP = Object.fromEntries(ALL_FIELDS.map(f => [f.k, f]));
const ALL_KEYS = ALL_FIELDS.map(f => f.k);

/* 조건부 비활성화 규칙
 *  - 값이 문자열이면 "해당 bool 필드가 OFF일 때 비활성"
 *  - 값이 함수면 true 반환 시 비활성 (복합 조건용)
 */
const DISABLE_RULES = {
    // 계단식 익절을 켜면 고정 익절과 트레일링 대신 계단만 쓴다(RecoStrategy._apply_trail_step)
    take_profit_pct: () => isOn('trail_step_use'),
    trail_step_start_pct: 'trail_step_use',
    trail_step_pct: 'trail_step_use',
    trail_step_max_pct: 'trail_step_use',
    trail_activate_pct: 'use_trailing',
    k_trail_atr: 'use_trailing',
    trail_floor_pct: 'use_trailing',
    trail_drawdown_pct: 'use_trailing',
    // 이중감시 스위치는 하락폭이 실제로 설정됐을 때만 의미가 있다
    trail_dual: () => !isOn('use_trailing') || isBlank('trail_drawdown_pct'),
    trail_fib_use: 'use_trailing',
    // 되돌림 비율 선택은 트레일링 + 피보나치 사용 둘 다 켜졌을 때만 의미가 있다
    trail_fib_level: () => !isOn('use_trailing') || !isOn('trail_fib_use'),
    time_stop_band: 'time_stop_extend',
    time_stop_grace: 'time_stop_extend',
};

/* ═══════════════ 폼 상태 ═══════════════
 * form[k] 는 "화면 표시 단위" 문자열/숫자.
 *  - pct  : 5   (=0.05)
 *  - bool : 1 / 0
 *  - enum : 'close'
 *  - ''   : null (기본값 따름)
 */
const form = reactive({});
let original = {};
const isLoading = ref(true);
const isSaving = ref(false);

const blankForm = () => {
    const o = {};
    ALL_KEYS.forEach(k => { o[k] = ''; });
    // bool / enum 은 null 개념을 쓰지 않고 기본값으로 시작
    ALL_FIELDS.forEach(f => {
        if (f.type === 'bool' || f.type === 'enum') o[f.k] = f.def;
    });
    return o;
};

/* 표시 단위 ↔ 저장 단위 */
// 라벨/placeholder 용 — def 가 null 인 필드는 '미사용' 같은 텍스트로 표기
const defDisplay = (f) => {
    if (f.def === null || f.def === undefined) return f.nullLabel ?? '없음';
    return f.type === 'pct' ? +(f.def * 100).toFixed(4) : f.def;
};
// slider/stepper 의 숫자 fallback — def 가 null 이면 nullSlider(없으면 min)
const defNum = (f) => {
    if (f.def === null || f.def === undefined) return f.nullSlider ?? f.min ?? 0;
    return f.type === 'pct' ? +(f.def * 100).toFixed(4) : f.def;
};
const toDisplay = (f, raw) => {
    if (raw === null || raw === undefined || raw === '') return f.type === 'bool' || f.type === 'enum' ? f.def : '';
    if (f.type === 'pct') return +(Number(raw) * 100).toFixed(4);
    if (f.type === 'bool') return Number(raw) ? 1 : 0;
    if (f.type === 'enum') return String(raw);
    return Number(raw);
};
const toApi = (f, disp) => {
    if (f.type === 'enum') return disp === '' || disp === null ? null : String(disp);
    if (f.type === 'bool') return Number(disp) ? 1 : 0;
    if (disp === '' || disp === null || disp === undefined) return null;
    if (f.type === 'pct') return +(Number(disp) / 100).toFixed(6);
    if (f.type === 'int') return parseInt(disp, 10);
    return Number(disp);
};

/* ═══════════════ 조회 ═══════════════ */
const fetchOptions = async () => {
    isLoading.value = true;
    Object.assign(form, blankForm());
    try {
        const { data } = await aibeesApi.get('/api/v1/strategy/options');
        const d = data.data ?? {};
        ALL_FIELDS.forEach(f => {
            if (d[f.k] !== undefined) form[f.k] = toDisplay(f, d[f.k]);
        });
    } catch (e) {
        console.error('[SellParamSetting] 조회 실패', e);
    } finally {
        original = JSON.parse(JSON.stringify(form));
        isLoading.value = false;
    }
};
onMounted(fetchOptions);

/* ═══════════════ 컨트롤 헬퍼 ═══════════════ */
const isOn = (k) => Number(form[k]) === 1;
const toggleBool = (k) => {
    if (isDisabled(k)) return;
    form[k] = isOn(k) ? 0 : 1;
};
const isBlank = (k) => form[k] === '' || form[k] === null || form[k] === undefined;
const isDisabled = (k) => {
    const dep = DISABLE_RULES[k];
    if (!dep) return false;
    return typeof dep === 'function' ? dep() : !isOn(dep);
};

const clamp = (f, v) => Math.min(f.max, Math.max(f.min, v));

const onNumInput = (f, ev) => {
    const raw = ev.target.value;
    if (raw === '') { form[f.k] = ''; return; }
    const n = Number(raw);
    if (Number.isNaN(n)) return;
    form[f.k] = f.type === 'int' ? Math.round(n) : n;
};

const bump = (f, dir) => {
    if (isDisabled(f.k)) return;
    const cur = isBlank(f.k) ? defNum(f) : Number(form[f.k]);
    form[f.k] = clamp(f, cur + dir * f.step);
};

const sliderVal = (f) => (isBlank(f.k) ? defNum(f) : Number(form[f.k]));
// 절대 보유 한도는 보유 한도보다 작을 수 없으므로 슬라이더 상한은 메타 그대로 두고 검증으로 처리
const sliderMax = (f) => f.max;

/* ═══════════════ 검증 ═══════════════ */
const errors = computed(() => {
    const e = {};
    ALL_FIELDS.forEach(f => {
        if (f.type === 'bool' || f.type === 'enum') return;
        const v = form[f.k];
        if (v === '' || v === null) return;
        if (Number(v) < f.min || Number(v) > f.max) {
            e[f.k] = `허용 범위: ${f.min} ~ ${f.max}${f.unit === '%' ? '%' : ''}`;
        }
    });

    const hold = form.max_hold_bars === '' ? FIELD_MAP.max_hold_bars.def : Number(form.max_hold_bars);
    const hard = form.max_hold_bars_hard === '' ? FIELD_MAP.max_hold_bars_hard.def : Number(form.max_hold_bars_hard);
    if (hard < hold) {
        e.max_hold_bars_hard = `절대 보유 한도(${hard}봉)는 보유 한도(${hold}봉) 이상이어야 합니다.`;
    }
    if (isOn('trail_step_use')) {
        const stepVal = (k) => (form[k] === '' ? defNum(FIELD_MAP[k]) : Number(form[k]));
        if (stepVal('trail_step_max_pct') <= stepVal('trail_step_start_pct')) {
            e.trail_step_max_pct = '마지막 계단은 첫 계단보다 커야 합니다.';
        }
    }
    return e;
});
const hasError = computed(() => Object.keys(errors.value).length > 0);

/* ═══════════════ diff / 저장 ═══════════════ */
const buildDiff = () => {
    const diff = {};
    ALL_FIELDS.forEach(f => {
        if (String(form[f.k]) !== String(original[f.k])) {
            diff[f.k] = toApi(f, form[f.k]);
        }
    });
    return diff;
};
const isDirty = computed(() => Object.keys(buildDiff()).length > 0);
const dirtyCount = computed(() => Object.keys(buildDiff()).length);

const resetForm = () => Object.assign(form, JSON.parse(JSON.stringify(original)));

const save = async () => {
    if (hasError.value) {
        mariaToast.error('입력값을 확인해 주세요.');
        return;
    }
    const payload = buildDiff();
    if (Object.keys(payload).length === 0) {
        mariaToast.info('변경된 항목이 없습니다.');
        return;
    }
    isSaving.value = true;
    try {
        await aibeesApi.patch('/api/v1/strategy/options', payload);
        original = JSON.parse(JSON.stringify(form));
        mariaToast.success('저장되었습니다. 다음 daily 평가부터 라인에 반영됩니다.');
    } catch (e) {
        console.error('[SellParamSetting] 저장 실패', e);
    } finally {
        isSaving.value = false;
    }
};
</script>

<style scoped>
#sell-param-setting {
    min-height: 100vh;
    background: var(--sc-bg);
}

.contents {
    max-width: 760px;
    margin: 0 auto;
    padding: 16px 14px 96px;
    box-sizing: border-box;
}

/* ── 상단 ── */
/* ── 모드 탭 ── */
.mode-tab-nav {
    display: flex;
    gap: 4px;
    border-bottom: 1px solid var(--sc-border);
    margin: 0 0 16px;
    overflow-x: auto;
}

.mode-tab-btn {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 2px;
    padding: 8px 14px;
    border: none;
    background: none;
    color: var(--sc-text-sub);
    cursor: pointer;
    font-family: inherit;
    white-space: nowrap;
    border-bottom: 2px solid transparent;
    margin-bottom: -1px;
    transition: color .12s, border-color .12s;
}

.mode-tab-btn .mt-code {
    font-size: 0.72rem;
    font-weight: 700;
    letter-spacing: .04em;
}

.mode-tab-btn .mt-name {
    font-size: 0.82rem;
    font-weight: 600;
}

.mode-tab-btn:hover { color: var(--sc-text); }

.mode-tab-btn.active {
    color: var(--sc-text);
    border-bottom-color: var(--sc-text);
}

/* ── 준비중 영역 ── */
.mode-empty {
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 8px;
    min-height: 320px;
    background: var(--sc-surface);
    border: 1px dashed var(--sc-border);
    border-radius: 10px;
    color: var(--sc-text-sub);
}

.mode-empty .me-code {
    font-size: 0.72rem;
    font-weight: 700;
    letter-spacing: .06em;
    padding: 3px 9px;
    border-radius: 10px;
    background: var(--sc-surface-2);
    color: var(--sc-text-sub);
}

.mode-empty h3 {
    margin: 0;
    font-size: 1rem;
    font-weight: 700;
    color: var(--sc-text);
}

.mode-empty p {
    margin: 0;
    font-size: 0.85rem;
}

.head-desc {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 12px;
    padding: 8px 4px 16px;
}

.head-desc h2 {
    margin: 0;
    font-size: 1.25rem;
    font-weight: 700;
    color: var(--sc-text);
}

.head-desc .sub-text {
    margin: 6px 0 0;
    font-size: 0.85rem;
    color: var(--sc-text-sub);
    line-height: 1.4;
}

.btn-refresh {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    height: 32px;
    padding: 0 12px;
    border: 1px solid var(--sc-border);
    border-radius: 10px;
    background: var(--sc-surface);
    color: var(--sc-text);
    font-size: 0.78rem;
    font-weight: 600;
    cursor: pointer;
    white-space: nowrap;
}

.btn-refresh:hover:not(:disabled) {
    border-color: var(--sc-text);
    color: var(--sc-text);
}

/* ── 매도 판정 우선순위: 한 줄 ── */
.priority-bar {
    display: flex;
    align-items: center;
    gap: 10px;
    background: var(--sc-surface);
    border: 1px solid var(--sc-border);
    border-radius: 14px;
    padding: 12px 14px;
    margin-bottom: 14px;
}
.pb-title {
    flex-shrink: 0;
    font-size: 0.74rem;
    font-weight: 700;
    color: var(--sc-text-sub);
}
.pb-steps {
    flex: 1;
    min-width: 0;
    display: flex;
    align-items: center;
    justify-content: space-between;
    flex-wrap: nowrap;
    list-style: none;
    margin: 0;
    padding: 0;
}
.pb-step {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    white-space: nowrap;
    font-size: 0.82rem;
    font-weight: 700;
    color: var(--sc-text);
}
.pb-step b {
    display: grid;
    place-items: center;
    width: 16px;
    height: 16px;
    border-radius: 8px;
    background: var(--sc-strong-bg);
    color: var(--sc-strong-text);
    font-size: 0.62rem;
}
.pb-sep { color: var(--sc-text-sub); font-size: 0.9rem; }
@media (max-width: 380px) {
    .priority-bar { padding: 10px; gap: 6px; }
    .pb-title { display: none; }
    .pb-step { font-size: 0.76rem; gap: 3px; }
}

/* ── 스켈레톤 ── */
.loader-rows {
    display: flex;
    flex-direction: column;
    gap: 12px;
}

.skeleton-row {
    height: 96px;
    border-radius: 10px;
    background: linear-gradient(90deg, var(--sc-surface-2) 25%, var(--sc-bg) 37%, var(--sc-surface-2) 63%);
    background-size: 400% 100%;
    animation: shimmer 1.2s ease-in-out infinite;
}

@keyframes shimmer {
    0% { background-position: 100% 50%; }
    100% { background-position: 0 50%; }
}

/* ── 카드 ── */
.setting-card {
    background: var(--sc-surface);
    border: 1px solid var(--sc-border);
    border-radius: 10px;
    padding: 18px 18px 20px;
    margin-bottom: 14px;
    box-shadow: 0 1px 2px rgba(0, 0, 0, 0.03);
}

.card-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
}

.ch-left {
    display: flex;
    align-items: center;
    gap: 8px;
}

.card-head h3 {
    margin: 0;
    font-size: 1rem;
    font-weight: 700;
    color: var(--sc-text);
}

.prio-badge {
    display: grid;
    place-items: center;
    min-width: 22px;
    height: 22px;
    padding: 0 6px;
    border-radius: 10px;
    background: var(--sc-strong-bg);
    color: var(--sc-strong-text);
    font-size: 0.72rem;
    font-weight: 700;
}
.prio-badge.exec { background: var(--sc-strong-bg); }

/* ── 필드 ── */
.field-list {
    display: flex;
    flex-direction: column;
    gap: 6px;
    margin-top: 14px;
}

.field-row {
    display: flex;
    flex-direction: column;
    gap: 8px;
    padding: 12px 0;
    border-top: 1px solid var(--sc-border);
}

.field-row:first-child {
    border-top: 0;
    padding-top: 4px;
}

.field-row.disabled {
    opacity: 0.45;
}

.field-row.pending {
    background: var(--sc-bg);
    border-radius: 10px;
    padding: 12px;
}

.fr-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
}

.fr-head label {
    font-size: 0.88rem;
    font-weight: 600;
    color: var(--sc-text);
}

.fr-unit {
    font-weight: 500;
    color: var(--sc-text-sub);
    font-size: 0.8rem;
}

.fr-right {
    display: flex;
    align-items: center;
    gap: 8px;
}

.fr-def {
    font-size: 0.72rem;
    color: var(--sc-text-sub);
    white-space: nowrap;
}

.btn-null {
    height: 22px;
    padding: 0 8px;
    border: 1px solid var(--sc-border);
    border-radius: 10px;
    background: var(--sc-surface);
    color: var(--sc-text-sub);
    font-size: 0.68rem;
    cursor: pointer;
}

.btn-null:hover:not(:disabled) {
    border-color: var(--sc-text);
    color: var(--sc-text);
}

/* slider */
.slider-ctrl {
    display: flex;
    align-items: center;
    gap: 12px;
}

.sl-range {
    flex: 1 1 auto;
    -webkit-appearance: none;
    appearance: none;
    height: 4px;
    border-radius: 10px;
    background: var(--sc-surface-2);
    outline: none;
}

.sl-range::-webkit-slider-thumb {
    -webkit-appearance: none;
    appearance: none;
    width: 18px;
    height: 18px;
    border-radius: 10px;
    background: var(--sc-strong-bg);
    border: 2px solid var(--sc-border);
    box-shadow: 0 1px 3px rgba(0, 0, 0, 0.25);
    cursor: pointer;
}

.sl-range::-moz-range-thumb {
    width: 16px;
    height: 16px;
    border-radius: 10px;
    background: var(--sc-strong-bg);
    border: 2px solid var(--sc-border);
    cursor: pointer;
}

.sl-range:disabled::-webkit-slider-thumb { background: var(--sc-text-sub); }

.sl-num {
    flex: 0 0 auto;
    display: flex;
    align-items: center;
    gap: 4px;
}

.sl-num input {
    width: 76px;
    height: 34px;
    box-sizing: border-box;
    padding: 0 8px;
    border: 1px solid var(--sc-border);
    border-radius: 10px;
    font-size: 0.88rem;
    text-align: right;
    color: var(--sc-text);
    background: var(--sc-surface);
}

.sl-num input:focus {
    outline: none;
    border-color: var(--sc-text);
    box-shadow: 0 0 0 3px rgba(43, 29, 20, 0.12);
}

.sl-unit,
.st-unit {
    font-size: 0.78rem;
    color: var(--sc-text-sub);
    min-width: 16px;
}

/* stepper */
.stepper-ctrl {
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 6px;
}

.st-btn {
    width: 34px;
    height: 34px;
    border: 1px solid var(--sc-border);
    border-radius: 10px;
    background: var(--sc-surface);
    color: var(--sc-text);
    font-size: 1rem;
    cursor: pointer;
}

.st-btn:hover:not(:disabled) {
    border-color: var(--sc-text);
    color: var(--sc-text);
}

.st-input {
    width: 68px;
    height: 34px;
    box-sizing: border-box;
    padding: 0 8px;
    border: 1px solid var(--sc-border);
    border-radius: 10px;
    text-align: center;
    font-size: 0.88rem;
    color: var(--sc-text);
}

.st-input:focus {
    outline: none;
    border-color: var(--sc-text);
}

/* bool */
.bool-ctrl {
    display: flex;
    align-items: center;
    gap: 10px;
}

.bool-text {
    font-size: 0.8rem;
    color: var(--sc-text-sub);
}

.toggle-btn {
    flex: 0 0 auto;
    width: 46px;
    height: 26px;
    border-radius: 10px;
    border: 0;
    position: relative;
    cursor: pointer;
    transition: background 0.18s;
    background: var(--sc-border-strong);
}

.toggle-btn.active { background: var(--sc-point); }

.toggle-knob {
    position: absolute;
    top: 3px;
    left: 3px;
    width: 20px;
    height: 20px;
    background: var(--sc-surface);
    border-radius: 10px;
    transition: transform 0.18s;
    box-shadow: 0 1px 2px rgba(0, 0, 0, 0.2);
}

.toggle-btn.active .toggle-knob { transform: translateX(20px); }

/* enum */
.enum-ctrl {
    display: flex;
    gap: 8px;
}

.radio-chip {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 7px 14px;
    border: 1px solid var(--sc-border);
    border-radius: 10px;
    font-size: 0.82rem;
    color: var(--sc-text);
    cursor: pointer;
    background: var(--sc-surface);
}

.radio-chip input { accent-color: var(--sc-text); }

.radio-chip.on {
    border-color: var(--sc-point);
    background: color-mix(in srgb, var(--sc-strong-bg) 6%, transparent);
    color: var(--sc-text);
    font-weight: 600;
}

.radio-chip.off { cursor: not-allowed; }

.field-error {
    font-size: 0.74rem;
    color: var(--sc-text);
    font-weight: 600;
}

/* ── E 실행·안전 ── */
.exec-card {
    border-color: var(--sc-border);
    background: var(--sc-bg);
}

.exec-card .card-head h3 { color: var(--sc-text); }

.exec-list {
    display: flex;
    flex-direction: column;
    gap: 8px;
    margin-top: 14px;
}

.exec-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    background: var(--sc-surface);
    border: 1px solid var(--sc-border);
    border-radius: 10px;
    padding: 11px 13px;
}

.ex-left {
    display: flex;
    flex-direction: column;
    gap: 3px;
}

.ex-label {
    font-size: 0.85rem;
    font-weight: 600;
    color: var(--sc-text);
}

.ex-right {
    display: flex;
    flex-direction: column;
    align-items: flex-end;
    gap: 2px;
}

.ex-value {
    font-size: 1rem;
    font-weight: 700;
    color: var(--sc-text);
}

.ex-value i {
    font-style: normal;
    font-size: 0.75rem;
    font-weight: 500;
    color: var(--sc-text-sub);
    margin-left: 2px;
}

.ex-key {
    font-size: 0.66rem;
    color: var(--sc-text-sub);
    font-family: ui-monospace, Menlo, monospace;
}

/* ── 저장 바 ── */
.save-bar {
    position: sticky;
    bottom: 0;
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 12px 14px;
    margin: 4px -14px 0;
    background: rgba(255, 255, 255, 0.92);
    backdrop-filter: blur(6px);
    border-top: 1px solid var(--sc-border);
}

.dirty-note {
    flex: 1 1 auto;
    font-size: 0.78rem;
    color: var(--sc-text);
    font-weight: 600;
}

.dirty-note.clean {
    color: var(--sc-text-sub);
    font-weight: 500;
}

.btn-reset,
.btn-save {
    height: 40px;
    padding: 0 18px;
    border-radius: 10px;
    font-size: 0.88rem;
    font-weight: 700;
    cursor: pointer;
}

.btn-reset {
    border-radius: 12px;
    border: 1px solid var(--sc-border);
    background: var(--sc-surface);
    color: var(--sc-text-sub);
}

.btn-save {
    border: 0;
    background: var(--sc-strong-bg);
    color: var(--sc-strong-text);
}

.btn-save:disabled,
.btn-reset:disabled {
    opacity: 0.45;
    cursor: not-allowed;
}

/* ── 모바일 ── */
@media (max-width: 520px) {
    .slider-ctrl {
        flex-direction: column;
        align-items: stretch;
        gap: 8px;
    }

    .sl-num { justify-content: flex-end; }
}

/* 안쪽 제목을 걷어내고 버튼만 남았으므로 오른쪽 끝에 둔다(헤더에 이미 제목이 있다) */
.head-desc .head-right { margin-left: auto; }
</style>
