/**
 * 종목 심층 분석(/stock/info) '최근 검색' — 계정에 저장(sql/yangbong/018 · /api/v1/stocks/search-history), 최근 순 20개.
 * 화면 목록을 먼저 바꾸고(누르자마자 반영) 서버 응답이 오면 그 목록으로 맞춘다. 서버가 실패해도 종목 조회에는 영향이 없다.
 * 로그인 전에는 아무것도 하지 않는다(이 화면은 로그인 사용자 전용).
 *
 * 주식분석 대시보드의 '최근 본 회사'(recentStocks.js, 이 기기에만 10개)와는 따로 간다.
 * 비밀상회 secret-store-vue/src/scripts/stockSearchHistory.js 에 같은 내용이 있다 — 고치면 함께 고친다.
 */
import { ref } from 'vue';
import aibeesApi from '@scripts/aibeesApi.js';
import { assUserSession } from '@scripts/stores/user-stores';

const API_PATH = '/api/v1/stocks/search-history';
const MAX = 20;

/** [{ stock_code, stock_name }] — 여러 화면이 같은 목록을 본다 */
export const searchHistory = ref([]);
export const searchHistoryLoaded = ref(false);

const loggedIn = () => {
    try { return assUserSession().isUserSession(); } catch { return false; }
};

// 늦게 도착한 응답이 새 목록을 덮지 않게, 마지막 요청의 응답만 반영한다
let seq = 0;
const apply = (mySeq, data) => {
    if (mySeq === seq && Array.isArray(data?.data)) searchHistory.value = data.data.slice(0, MAX);
};

export const loadSearchHistory = async () => {
    if (!loggedIn()) return;
    const mySeq = ++seq;
    try {
        const { data } = await aibeesApi.get(API_PATH);
        apply(mySeq, data);
    } catch { /* 목록을 못 불러와도 검색은 된다 */ }
    finally { searchHistoryLoaded.value = true; }
};

export const addSearchHistory = async (code, name) => {
    const c = String(code ?? '').trim();
    if (!c || !loggedIn()) return;
    const old = searchHistory.value.find(r => r.stock_code === c);
    const n = String(name || old?.stock_name || c);
    searchHistory.value = [{ stock_code: c, stock_name: n }, ...searchHistory.value.filter(r => r.stock_code !== c)].slice(0, MAX);
    const mySeq = ++seq;
    try {
        const { data } = await aibeesApi.post(API_PATH, { stock_code: c, stock_name: n });
        apply(mySeq, data);
    } catch { /* 기록 못 해도 조회에는 영향 없다 */ }
};

export const removeSearchHistory = async (code) => {
    searchHistory.value = searchHistory.value.filter(r => r.stock_code !== code);
    const mySeq = ++seq;
    try {
        const { data } = await aibeesApi.delete(`${API_PATH}/${encodeURIComponent(code)}`);
        apply(mySeq, data);
    } catch { /* 다음에 불러올 때 다시 보일 수 있다 */ }
};

export const clearSearchHistory = async () => {
    searchHistory.value = [];
    ++seq;
    try { await aibeesApi.delete(API_PATH); } catch { /* 다음에 불러올 때 다시 보일 수 있다 */ }
};
