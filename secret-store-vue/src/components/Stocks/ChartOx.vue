<template>
    <div id="chart-ox">
        <BrandHeader title="차트 O/X" back="/menu" />

        <div class="contents">
            <div ref="tabsEl" class="tabs" role="group" aria-label="화면">
                <button type="button" data-tab="play" :aria-pressed="tab === 'play'" @click="tab = 'play'">문제</button>
                <button type="button" data-tab="list" :aria-pressed="tab === 'list'" @click="tab = 'list'">내 결과 {{ items.length }}</button>
                <span class="ink" :style="inkStyle"></span>
            </div>

            <p v-if="loadError" class="empty">{{ loadError }} <button type="button" class="text-btn" @click="load">다시 불러오기</button></p>
            <p v-else-if="loading" class="empty">문제를 불러오는 중이에요.</p>

            <!-- ── 문제 ── -->
            <section v-else v-show="tab === 'play'" class="play">
                <div class="q-head">
                    <h2 v-if="!opened">20일 정도 지켜볼 만한 모양인가요?</h2>
                    <div v-else>
                        <h2>{{ q.stock_name }}</h2>
                        <p class="outcome" :class="tone(q.result.pct)">{{ outcomeText(q.result) }}</p>
                    </div>
                    <p class="seq">푼 문제 <b>{{ items.length }}</b></p>
                </div>

                <div class="legend">
                    <button type="button" :aria-pressed="ma" @click="ma = !ma"><i class="l20"></i>20일선 <i class="l60"></i>60일선</button>
                    <button type="button" :aria-pressed="band" @click="band = !band"><i class="lbb"></i>볼린저</button>
                </div>

                <div class="chart-box">
                    <OxChart v-if="q" v-model="sel" :chart="q.chart" :result="opened ? q.result : null" :ma="ma" :band="band" />
                    <p v-else class="empty">{{ qError || '차트를 불러오는 중이에요.' }}</p>
                </div>

                <div class="picked">
                    <span>{{ pickedText }}</span>
                    <button v-if="sel !== null && opened" type="button" class="text-btn" @click="insertPick">의견에 넣기</button>
                </div>

                <p v-if="opened" class="info">
                    {{ dot(q.base_date) }} 기준. 내 선택 <b>{{ LABEL[q.first_answer] }}</b><template v-if="q.answer !== q.first_answer"> (나중에 {{ LABEL[q.answer] }})</template>,
                    <template v-if="q.ai.answer">AI 판단 <b>{{ LABEL[q.ai.answer] }}</b></template>
                </p>

                <div v-if="!opened || again" class="ox">
                    <button type="button" :disabled="!q || saving" @click="answer('O')"><b>O</b>살 만함</button>
                    <button type="button" :disabled="!q || saving" @click="answer('X')"><b>X</b>아님</button>
                </div>
                <button v-else type="button" class="next" @click="goNext">다음 문제</button>

                <div class="nav">
                    <button type="button" class="text-btn" :disabled="pos <= 0" @click="goPrev">이전</button>
                    <button v-if="!opened || again" type="button" class="text-btn" :disabled="!q || saving" @click="answer('?')">모르겠음</button>
                    <button v-else type="button" class="text-btn" @click="again = true">다시 고르기</button>
                    <button type="button" class="text-btn" @click="goNext">{{ opened ? '다음' : '건너뛰기' }}</button>
                </div>

                <template v-if="opened">
                    <p v-if="q.ai.good" class="info sub">AI가 좋게 본 점: {{ q.ai.good }}</p>
                    <p v-if="q.ai.bad" class="info sub">AI가 걸린 점: {{ q.ai.bad }}</p>

                    <label class="memo"><span>고른 이유</span>
                        <textarea ref="noteEl" v-model="note" rows="1" maxlength="1000" placeholder="안 적어도 됩니다" @focus="noteField = 'note'" @blur="saveNote"></textarea>
                    </label>
                    <label class="memo"><span>결과를 본 뒤 의견</span>
                        <textarea ref="afterEl" v-model="afterNote" rows="1" maxlength="1000" placeholder="결과를 보고 나서 드는 생각" @focus="noteField = 'after_note'" @blur="saveNote"></textarea>
                    </label>
                    <p class="say" role="status">{{ noteState }}</p>
                </template>

            </section>

            <!-- ── 내 결과 ── -->
            <section v-if="!loading && !loadError" v-show="tab === 'list'" class="list">
                <p v-if="!items.length" class="empty">아직 푼 문제가 없어요.</p>
                <template v-else>
                    <table class="sum">
                        <thead><tr><th>고른 답</th><th>문제</th><th>익절</th><th>손절</th><th>평균 수익</th></tr></thead>
                        <tbody>
                            <tr v-for="s in summary" :key="s.k">
                                <td>{{ s.label }}</td><td>{{ s.n }}</td><td>{{ s.take }}</td><td>{{ s.stop }}</td>
                                <td :class="tone(s.avg)">{{ s.n ? pct(s.avg) : '-' }}</td>
                            </tr>
                        </tbody>
                    </table>
                    <p class="info sub">기준일 다음 날 시가에 사서 +15%면 익절, −10%면 손절, 아니면 20일 뒤에 판 결과예요. 처음 고른 답으로 셉니다.</p>

                    <div v-if="model" class="learn">
                        <h3>AI가 배운 것</h3>
                        <p class="info">O로 보는 모양: {{ model.lessons }}</p>
                        <p class="info sub">답 {{ model.count }}개로 {{ dot(model.trained_at) }}에 배웠어요. 처음 보는 차트 100개 중 {{ Math.round(model.match * 100) }}개에서 {{ model.mine ? '나와' : '사람과' }} 같은 답을 골라요. 한쪽 답만 찍으면 {{ Math.round(model.base * 100) }}개예요.</p>
                    </div>

                    <div class="filter" role="group" aria-label="골라 보기">
                        <button v-for="f in FILTERS" :key="f.k" type="button" :aria-pressed="filter === f.k" @click="filter = f.k">{{ f.t }}</button>
                    </div>
                    <ul>
                        <li v-for="r in rows.slice(0, shown)" :key="r.id">
                            <button type="button" @click="openRow(r)">
                                <span class="nm"><b>{{ r.stock_name }}</b><small>{{ dot(r.base_date) }}{{ r.has_note ? ', 의견 있음' : '' }}</small></span>
                                <span class="me">{{ LABEL[r.first_answer] }}</span>
                                <span class="rs" :class="tone(r.result.pct)">{{ TYPE[r.result.type] }}<b>{{ pct(r.result.pct) }}</b></span>
                            </button>
                        </li>
                    </ul>
                    <button v-if="rows.length > shown" type="button" class="text-btn more" @click="shown += PAGE">더 보기</button>
                    <p v-if="!rows.length" class="empty">해당하는 문제가 없어요.</p>
                </template>
            </section>
        </div>
    </div>
</template>

<script setup>
/**
 * 차트 O/X(/stock/chart-ox) — 종목명을 가린 120일 일봉을 보고 20일 정도 지켜볼 만한 모양인지 고른다.
 * 문제 수 제한은 없다. 풀지 않은 문제를 서버가 하나씩 무작위로 준다(배치가 계속 채운다).
 * 답을 고르면 서버가 종목명·이후 20일·AI 판단을 함께 내려준다(고르기 전 응답에는 없다). API: router_chart_ox.py
 */
import { ref, computed, watch, nextTick, onMounted, onBeforeUnmount } from 'vue';
import aibeesApi from '@scripts/aibeesApi.js';
import { useTabInk } from '@scripts/useTabInk.js';

const API = '/api/v1/chart-ox';
const LABEL = { O: 'O', X: 'X', '?': '모르겠음' };
const TYPE = { TAKE: '익절', STOP: '손절', HOLD: '만기' };
const FILTERS = [
    { k: 'all', t: '모두' }, { k: 'O', t: '내 O' }, { k: 'X', t: '내 X' }, { k: '?', t: '모르겠음' },
    { k: 'TAKE', t: '익절' }, { k: 'STOP', t: '손절' },
];

const items = ref([]);
const loading = ref(true);
const loadError = ref('');
const hist = ref([]);        // 이번에 본 문제 id(이전·다음)
const pos = ref(-1);
const PAGE = 100;
const shown = ref(PAGE);
const q = ref(null);
const qError = ref('');
const tab = ref('play');
const tabsEl = ref(null);
const { inkStyle } = useTabInk(tabsEl, () => tab.value);
const ma = ref(true);
const band = ref(true);
const sel = ref(null);
const again = ref(false);
const saving = ref(false);
const filter = ref('all');

const opened = computed(() => !!q.value?.answer);

const pct = (v) => (v > 0 ? '+' : v < 0 ? '−' : '') + Math.abs(v).toFixed(1) + '%';
const tone = (v) => (v > 0 ? 'up' : v < 0 ? 'down' : '');
const dot = (s) => (s || '').replaceAll('-', '.');
const outcomeText = (r) => (r.type === 'HOLD' ? `20일 만기 ${pct(r.pct)}` : `산 지 ${r.day}일째 ${TYPE[r.type]} ${pct(r.pct)}`);

/* ── 문제 불러오기 ── */
let reqNo = 0;
// id 가 없으면 아직 안 푼 문제를 하나 받는다
const loadQuestion = async (id) => {
    const no = ++reqNo;
    const skip = q.value && !q.value.answer ? q.value.id : 0;
    q.value = null; qError.value = ''; sel.value = null; again.value = false; noteState.value = '';
    try {
        const { data } = await aibeesApi.get(id ? `${API}/${id}` : `${API}/next?skip=${skip}`);
        if (no !== reqNo) return;
        if (!data.data) { qError.value = '준비된 문제를 다 풀었어요. 새 문제를 만들고 있으니 30분쯤 뒤에 다시 와 주세요.'; return; }
        if (!id) { hist.value.push(data.data.id); pos.value = hist.value.length - 1; }
        setQuestion(data.data);
    } catch (e) {
        if (no === reqNo) qError.value = '차트를 불러오지 못했어요. 다음을 눌러 주세요.';
    }
};
const setQuestion = (d) => {
    q.value = d;
    note.value = d.note ?? '';
    afterNote.value = d.after_note ?? '';
    nextTick(fit);
};
const load = async () => {
    loading.value = true; loadError.value = '';
    try {
        items.value = (await aibeesApi.get(API)).data.data ?? [];
    } catch (e) {
        loadError.value = '문제를 불러오지 못했어요.';
    } finally {
        loading.value = false;
    }
    if (!loadError.value) await loadQuestion();
};
const model = ref(null);
const loadModel = async () => {      // 학습 요약은 없어도 화면은 그대로 쓴다
    try { model.value = (await aibeesApi.get(`${API}/model`)).data.data; } catch { /* 다음에 결과 탭을 열 때 다시 부른다 */ }
};
watch(tab, (v) => { if (v === 'list') loadModel(); });
watch(filter, () => { shown.value = PAGE; });
const toTop = () => window.scrollTo(0, 0);
const go = (id) => { saveNote(); toTop(); return loadQuestion(id); };
const goPrev = () => { if (pos.value > 0) go(hist.value[--pos.value]); };
const goNext = () => (pos.value < hist.value.length - 1 ? go(hist.value[++pos.value]) : go());

/* ── 답 고르기 ── */
const answer = async (v) => {
    if (!q.value || saving.value) return;
    saving.value = true;
    const id = q.value.id;
    const no = reqNo;
    try {
        const { data } = await aibeesApi.put(`${API}/${id}`, { answer: v });
        const d = data.data;
        const row = {
            id, answer: d.answer, first_answer: d.first_answer, stock_name: d.stock_name, base_date: d.base_date,
            ai_answer: d.ai.answer, result: d.result, has_note: !!(d.note || d.after_note),
        };
        const at = items.value.findIndex(i => i.id === id);
        if (at < 0) items.value.unshift(row); else items.value[at] = row;
        if (no === reqNo) { setQuestion(d); again.value = false; sel.value = null; toTop(); }
    } catch (e) {
        noteState.value = '';
        alert('답을 저장하지 못했어요. 다시 눌러 주세요.');
    } finally {
        saving.value = false;
    }
};

/* ── 의견 ── */
const note = ref('');
const afterNote = ref('');
const noteEl = ref(null);
const afterEl = ref(null);
const noteField = ref('after_note');
const noteState = ref('');
const fit = () => [noteEl.value, afterEl.value].forEach(el => {
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${el.scrollHeight + 2}px`;
});
watch([note, afterNote], () => nextTick(fit));
const saveNote = async () => {
    const cur = q.value;
    if (!cur?.answer) return;
    const body = { note: note.value.trim(), after_note: afterNote.value.trim() };
    if (body.note === cur.note && body.after_note === cur.after_note) return;
    const target = items.value.find(i => i.id === cur.id);
    try {
        await aibeesApi.put(`${API}/${cur.id}/note`, body);
        Object.assign(cur, body);
        if (target) target.has_note = !!(body.note || body.after_note);
        if (q.value?.id === cur.id) noteState.value = '의견을 저장했어요.';
    } catch (e) {
        if (q.value?.id === cur.id) noteState.value = '의견을 저장하지 못했어요. 칸을 다시 눌렀다 나오면 다시 저장합니다.';
    }
};

/* ── 누른 봉 ── */
const barName = (i) => {
    const k = q.value.chart.bars - 1 - i;
    return k > 0 ? `${k}번 봉` : k === 0 ? '기준일' : `기준일 ${-k}일 뒤`;
};
const pickedText = computed(() => {
    if (!q.value || sel.value === null) return '봉을 누르면 번호가 나와요.';
    const c = q.value.chart;
    if (!c.d) return barName(sel.value);
    return `${barName(sel.value)}, ${dot(c.d[sel.value])}, 종가 ${c.c[sel.value].toLocaleString()}원`;
});
const insertPick = () => {
    const box = noteField.value === 'note' ? note : afterNote;
    const v = box.value.trimEnd();
    box.value = `${v ? v + ' ' : ''}${barName(sel.value)} `;
    nextTick(() => (noteField.value === 'note' ? noteEl : afterEl).value?.focus());
};

/* ── 내 결과 ── */
const summary = computed(() => ['O', 'X', '?'].map(k => {
    const l = items.value.filter(i => i.first_answer === k);
    const cnt = (t) => l.filter(i => i.result.type === t).length;
    return { k, label: LABEL[k], n: l.length, take: cnt('TAKE'), stop: cnt('STOP'), avg: l.length ? l.reduce((s, i) => s + i.result.pct, 0) / l.length : 0 };
}));
const rows = computed(() => items.value.filter(i => filter.value === 'all' || i.first_answer === filter.value || i.result.type === filter.value));
const openRow = async (r) => {
    tab.value = 'play';
    hist.value.push(r.id);
    pos.value = hist.value.length - 1;
    await go(r.id);
};

/* ── 키보드(PC): O / X / ← → ── */
const onKey = (e) => {
    if (tab.value !== 'play' || e.ctrlKey || e.metaKey || e.altKey || e.repeat || /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName)) return;
    const k = e.key.toLowerCase();
    const can = !opened.value || again.value;
    if (can && (k === 'o' || k === 'ㅐ')) answer('O');
    else if (can && (k === 'x' || k === 'ㅌ')) answer('X');
    else if (k === 'arrowleft') goPrev();
    else if (k === 'arrowright') goNext();
};
onMounted(() => { load(); window.addEventListener('keydown', onKey); });
onBeforeUnmount(() => { saveNote(); window.removeEventListener('keydown', onKey); });
</script>

<style scoped lang="scss">
#chart-ox { min-height: 100vh; background: var(--sc-bg); color: var(--sc-text); text-align: left; word-break: keep-all; }
.contents { max-width: 960px; margin: 0 auto; padding: 0 16px 96px; box-sizing: border-box; }
p, h2 { margin: 0; }
button { font: inherit; color: inherit; background: none; border: 0; padding: 0; cursor: pointer; touch-action: manipulation; }
button:disabled { opacity: .35; cursor: default; }
button:focus-visible { outline: 2px solid var(--sc-point); outline-offset: 2px; }
.up { color: var(--sc-up); }
.down { color: var(--sc-down); }

.tabs {
    position: relative; display: flex; gap: 20px; border-bottom: 1px solid var(--sc-border);
    button { min-height: 46px; font-size: .95rem; color: var(--sc-text-sub); }
    button[aria-pressed=true] { color: var(--sc-text); font-weight: 700; }
    .ink { position: absolute; left: 0; bottom: -1px; height: 2px; background: var(--sc-text); transition: transform .22s ease, width .22s ease; }
}
@media (prefers-reduced-motion: reduce) { .tabs .ink { transition: none; } }

.empty { padding: 48px 0; text-align: center; color: var(--sc-text-sub); font-size: .9rem; }
.text-btn { min-height: 44px; padding: 0 4px; font-size: .9rem; text-decoration: underline; text-underline-offset: 4px; }

.q-head {
    display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; padding: 16px 0 8px; min-height: 48px;
    h2 { font-size: 1.2rem; line-height: 1.35; font-weight: 700; }
    .outcome { margin-top: 2px; font-size: 1rem; font-weight: 700; }
    .seq { flex: none; font-size: .9rem; line-height: 1.7rem; color: var(--sc-text-sub); font-variant-numeric: tabular-nums; b { color: var(--sc-text); } }
}
.legend {
    display: flex; gap: 14px;
    button { display: inline-flex; align-items: center; min-height: 36px; gap: 5px; font-size: .8rem; color: var(--sc-text-sub); }
    button[aria-pressed=false] { opacity: .45; text-decoration: line-through; }
    i { width: 14px; height: 3px; }
    .l20 { background: #efa55b; } .l60 { background: #8bb400; margin-left: 6px; } .lbb { background: var(--sc-text-mute); }
}
.chart-box { height: clamp(260px, 46vh, 460px); }
.picked {
    display: flex; justify-content: space-between; align-items: center; gap: 8px; min-height: 44px;
    font-size: .85rem; color: var(--sc-text-sub); font-variant-numeric: tabular-nums;
    .text-btn { flex: none; color: var(--sc-text); }
}
.info { font-size: .9rem; line-height: 1.55; &.sub { color: var(--sc-text-sub); font-size: .85rem; } }
.memo {
    display: block; margin-top: 14px;
    span { font-size: .85rem; font-weight: 700; }
    textarea {
        display: block; width: 100%; box-sizing: border-box; padding: 8px 0; resize: none; overflow: hidden; min-height: 42px;
        font: inherit; font-size: 16px; line-height: 1.5; color: var(--sc-text); background: transparent;
        border: 0; border-bottom: 1px solid var(--sc-border-strong); border-radius: 0;
        &::placeholder { color: var(--sc-text-mute); }
        &:focus { outline: 0; border-bottom-color: var(--sc-text); }
    }
}
.say { min-height: 1.5rem; margin-top: 4px; font-size: .8rem; color: var(--sc-text-sub); }

.ox {
    display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-top: 6px;
    button { min-height: 60px; border: 1.5px solid var(--sc-text); border-radius: 8px; font-size: 1rem; b { margin-right: 8px; font-size: 1.3rem; } }
}
.next { width: 100%; min-height: 54px; margin-top: 12px; border-radius: 8px; font-weight: 700; background: var(--sc-strong-bg); color: var(--sc-strong-text); }
.nav { display: flex; justify-content: space-between; margin: 6px 0 8px; }

.sum {
    width: 100%; margin: 12px 0 10px; border-collapse: collapse; font-size: .9rem; font-variant-numeric: tabular-nums;
    th { font-weight: 500; font-size: .8rem; color: var(--sc-text-sub); }
    th, td { padding: 9px 0; text-align: right; border-bottom: 1px solid var(--sc-border); &:first-child { text-align: left; } }
}
.learn { margin-top: 20px; h3 { margin: 0 0 4px; font-size: .95rem; font-weight: 700; } }
.filter {
    display: flex; flex-wrap: wrap; gap: 0 16px; margin-top: 12px;
    button { min-height: 44px; font-size: .9rem; color: var(--sc-text-sub); }
    button[aria-pressed=true] { color: var(--sc-text); font-weight: 700; text-decoration: underline; text-underline-offset: 6px; text-decoration-thickness: 2px; }
}
.more { display: block; margin: 8px auto 0; }
.list ul {
    list-style: none; margin: 0; padding: 0;
    li { border-top: 1px solid var(--sc-border); }
    li button { display: grid; grid-template-columns: minmax(0, 1fr) auto 92px; align-items: center; gap: 12px; width: 100%; min-height: 58px; text-align: left; }
    .nm { b { display: block; font-size: .95rem; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; } small { font-size: .78rem; color: var(--sc-text-sub); } }
    .me { font-size: .9rem; }
    .rs { text-align: right; font-size: .8rem; font-variant-numeric: tabular-nums; b { display: block; font-size: .95rem; } }
}
</style>
