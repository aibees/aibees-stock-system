<template>
    <span class="count-up">{{ text }}</span>
</template>

<script setup>
/**
 * 숫자가 바뀌면 이전 값에서 새 값까지 촤라락 올라가며(내려가며) 바뀐다
 * (2026-12-20, "디자인은 그대로 움직임만" #3 숫자 카운트).
 *
 *   <CountUp :value="12" />                         → 0 에서 12 까지 (처음 뜰 때)
 *   <CountUp :value="total" :format="fmtWon" />     → 표시 형식은 format 으로
 *
 * · 값이 바뀔 때만 움직인다. 가만히 있는 숫자는 움직이지 않는다.
 * · 숫자가 아니면(null·'-' 등) 그대로 보여 주고 움직이지 않는다.
 * · 움직임 줄이기(prefers-reduced-motion)를 켠 사용자에게는 바로 새 값을 보여 준다.
 * · 글자 폭이 흔들리지 않게 tabular-nums 를 쓴다.
 */
const props = defineProps({
    value: { type: [Number, String], default: null },
    duration: { type: Number, default: 600 },          // ms
    format: { type: Function, default: null },          // (n) => string. 없으면 천 단위 쉼표 정수
    fromZero: { type: Boolean, default: true },         // 처음 뜰 때 0 부터 올라갈지
});

const toNum = (v) => {
    if (v === null || v === undefined || v === '') return null;
    const n = Number(v);
    return Number.isFinite(n) ? n : null;
};
const fmt = (n) => (props.format ? props.format(n) : Math.round(n).toLocaleString());

const reduced = typeof window !== 'undefined' && window.matchMedia
    ? window.matchMedia('(prefers-reduced-motion: reduce)').matches : false;

const shown = ref(toNum(props.value) === null ? null : (props.fromZero && !reduced ? 0 : toNum(props.value)));
let raf = 0;

const run = (from, to) => {
    cancelAnimationFrame(raf);
    if (reduced || from === null || from === to || props.duration <= 0) { shown.value = to; return; }
    const t0 = performance.now();
    const step = (now) => {
        const p = Math.min((now - t0) / props.duration, 1);
        const e = 1 - Math.pow(1 - p, 3);              // easeOutCubic — 빨리 올라가다 끝에서 천천히 멈춘다
        shown.value = from + (to - from) * e;
        if (p < 1) raf = requestAnimationFrame(step);
        else shown.value = to;
    };
    raf = requestAnimationFrame(step);
};

watch(() => props.value, (nv, ov) => {
    const to = toNum(nv);
    if (to === null) { cancelAnimationFrame(raf); shown.value = null; return; }
    const from = toNum(ov);
    run(from === null ? (props.fromZero ? 0 : to) : (shown.value ?? from), to);
});
onMounted(() => {
    const to = toNum(props.value);
    if (to !== null && shown.value !== to) run(shown.value, to);
});
onBeforeUnmount(() => cancelAnimationFrame(raf));

const text = computed(() => {
    if (shown.value === null) return props.value ?? '';
    // 정수 목표값이면 중간 값도 정수로(소수점이 깜빡이지 않게). 끝나면 정확한 목표값을 형식대로.
    return fmt(Number.isInteger(toNum(props.value)) ? Math.round(shown.value) : shown.value);
});
</script>

<style scoped>
.count-up { font-variant-numeric: tabular-nums; }
</style>
