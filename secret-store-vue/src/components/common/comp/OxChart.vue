<template>
    <div ref="box" class="ox-chart">
        <svg v-if="w && h" :width="w" :height="h" role="img" :aria-label="opened ? '기준일 전 120일과 뒤 20일 일봉 차트' : '종목명을 가린 최근 120일 일봉 차트'"
            @pointerdown="onDown" @pointermove="onMove">
            <rect v-if="opened" class="after" :x="g.st * bars" y="0" :width="g.st * (n - bars)" :height="g.base" />
            <g class="grid">
                <template v-for="k in [100, 80, 60, 40, 20]" :key="k">
                    <path :d="`M${g.x(bars - 1 - k)} 0V${g.base}`" />
                    <text :x="g.x(bars - 1 - k)" :y="h - 3" text-anchor="middle">{{ k }}</text>
                </template>
            </g>
            <template v-if="band">
                <path class="bb-area" :d="g.area" />
                <path class="bb-line" :d="g.line(chart.bbu)" />
                <path class="bb-line" :d="g.line(chart.bbl)" />
            </template>
            <g v-for="i in n" :key="i" :class="chart.c[i - 1] >= chart.o[i - 1] ? 'up' : 'down'">
                <path :d="`M${g.x(i - 1)} ${g.y(chart.h[i - 1])}V${g.y(chart.l[i - 1])}`" />
                <rect :x="g.x(i - 1) - g.bw / 2" :y="g.y(Math.max(chart.o[i - 1], chart.c[i - 1]))" :width="g.bw"
                    :height="Math.max(1, Math.abs(g.y(chart.o[i - 1]) - g.y(chart.c[i - 1])))" />
                <rect class="vol" :x="g.x(i - 1) - g.bw / 2" :y="g.base - g.v(chart.v[i - 1])" :width="g.bw" :height="g.v(chart.v[i - 1])" />
            </g>
            <template v-if="ma">
                <path class="ma20" :d="g.line(chart.ma20)" />
                <path class="ma60" :d="g.line(chart.ma60)" />
            </template>
            <path class="axis" :d="`M0 ${g.base}H${w}`" />
            <text v-if="!opened" :x="w" :y="h - 3" text-anchor="end">마지막 봉</text>
            <template v-else>
                <path class="base-day" :d="`M${g.st * bars} 0V${g.base}`" />
                <text :x="g.st * bars" :y="h - 3" text-anchor="end">기준일</text>
                <text :x="w" :y="h - 3" text-anchor="end">20일 뒤</text>
                <g v-for="p in levels" :key="p.t" :class="['level', p.k]">
                    <path :d="`M${g.st * bars} ${g.y(p.v)}H${w}`" />
                    <text :x="g.st * bars - 6" :y="g.y(p.v) + 4" text-anchor="end">{{ p.t }}</text>
                </g>
                <circle class="exit" :cx="g.x(bars - 1 + result.day)" :cy="g.y(exitPrice)" r="5" />
            </template>
            <path v-if="modelValue !== null" class="pick" :d="`M${g.x(modelValue)} 0V${g.base}`" />
        </svg>
    </div>
</template>

<script setup>
/**
 * 차트 O/X 전용 일봉(SVG). 답하기 전에는 값이 0~1000 으로 바뀐 120봉, 답한 뒤에는 실제 가격 140봉 + 매매 결과.
 * v-model 은 누른 봉의 순번(없으면 null). 봉 번호는 기준일 봉이 0, 왼쪽으로 갈수록 커진다.
 */
import { ref, computed, onMounted, onBeforeUnmount } from 'vue';

const props = defineProps({
    chart: { type: Object, required: true },
    result: { type: Object, default: null },
    ma: { type: Boolean, default: true },
    band: { type: Boolean, default: true },
    modelValue: { type: Number, default: null },
});
const emit = defineEmits(['update:modelValue']);

const box = ref(null);
const w = ref(0);
const h = ref(0);
const n = computed(() => props.chart.c.length);
const bars = computed(() => props.chart.bars);
const opened = computed(() => !!props.result && n.value > bars.value);

const levels = computed(() => {
    const e = props.result?.entry;
    return e ? [{ t: '+15%', v: e * 1.15, k: 'up' }, { t: '산 가격', v: e, k: 'entry' }, { t: '−10%', v: e * 0.9, k: 'down' }] : [];
});
const exitPrice = computed(() => {
    const r = props.result;
    return r.type === 'TAKE' ? r.entry * 1.15 : r.type === 'STOP' ? r.entry * 0.9 : props.chart.c[n.value - 1];
});

const g = computed(() => {
    const c = props.chart;
    const vh = h.value * 0.16, base = h.value - 18, ph = base - vh - 6;
    const vals = [...c.h, ...c.l, ...(props.band ? [...c.bbu, ...c.bbl] : []), ...levels.value.map(p => p.v)].filter(v => v !== null);
    const hi = Math.max(...vals), lo = Math.min(...vals), top = Math.max(...c.v) || 1;
    const st = (w.value - 5) / n.value;          // 오른쪽 5px 은 마지막 봉에 놓이는 청산 표시 자리
    const x = (i) => (i + 0.5) * st;
    const y = (p) => 6 + ((hi - p) / (hi - lo || 1)) * (ph - 6);
    const pts = (a) => a.map((v, i) => (v === null ? null : `${x(i)} ${y(v)}`)).filter(Boolean);
    const line = (a) => { const p = pts(a); return p.length ? 'M' + p.join('L') : ''; };
    const area = pts(c.bbu).length ? `${line(c.bbu)}L${pts(c.bbl).reverse().join('L')}Z` : '';
    return { st, base, x, y, line, area, bw: Math.max(1, st * 0.66), v: (q) => (q / top) * vh };
});

const pick = (e) => {
    const r = box.value.getBoundingClientRect();
    emit('update:modelValue', Math.max(0, Math.min(n.value - 1, Math.floor((e.clientX - r.left) / g.value.st))));
};
const onDown = (e) => {
    try { e.currentTarget.setPointerCapture(e.pointerId); } catch { /* 캡처 못 해도 누르기는 된다 */ }
    pick(e);
};
const onMove = (e) => { if (e.buttons) pick(e); };

let ro = null;
onMounted(() => {
    ro = new ResizeObserver(([e]) => { w.value = Math.floor(e.contentRect.width); h.value = Math.floor(e.contentRect.height); });
    ro.observe(box.value);
});
onBeforeUnmount(() => ro?.disconnect());
</script>

<style scoped lang="scss">
.ox-chart { position: relative; width: 100%; height: 100%; min-width: 0; }
svg { position: absolute; inset: 0; display: block; touch-action: pan-y; cursor: crosshair; user-select: none; -webkit-user-select: none; }
path { fill: none; }
text { font-size: 12px; fill: var(--sc-text-sub); }
.after { fill: var(--sc-surface-2); }
.grid path { stroke: var(--sc-border); stroke-dasharray: 2 4; }
.up { path { stroke: var(--sc-up); } rect { fill: var(--sc-up); } }
.down { path { stroke: var(--sc-down); } rect { fill: var(--sc-down); } }
.vol { opacity: .45; }
.ma20 { stroke: #efa55b; stroke-width: 1.5; }
.ma60 { stroke: #8bb400; stroke-width: 1.5; }
.bb-line { stroke: var(--sc-text-mute); stroke-width: 1.2; }
.bb-area { fill: var(--sc-text-mute); opacity: .1; }
.axis { stroke: var(--sc-border-strong); }
.base-day { stroke: var(--sc-text); }
.level {
    path { stroke-width: 1.5; stroke-dasharray: 5 3; }
    text { fill: var(--sc-text); paint-order: stroke; stroke: var(--sc-bg); stroke-width: 4px; }
    &.entry path { stroke: var(--sc-text); stroke-dasharray: none; }
}
.exit { fill: var(--sc-bg); stroke: var(--sc-text); stroke-width: 3; }
.pick { stroke: var(--sc-text-sub); }
</style>
