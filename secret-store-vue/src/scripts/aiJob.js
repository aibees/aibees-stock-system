/*
 * AI 분석 작업(stock_ai_job) 기다리기 — 양봉(2026-11-18)·비밀(2026-12-07) 공통 큐 방식.
 *   서버는 새로고침(POST)·뉴스·재무 요청을 작업으로 받아 202(job)를 돌려주고, AI 워커가 처리한다.
 *   화면은 GET /api/v1/anthropic/stock-analysis/jobs/<id> 를 몇 초마다 물어 끝나면 내용을 다시 부른다.
 *   비밀상회(secret-store-vue)와 양봉상회(yangbong-store-vue)의 src/scripts/aiJob.js 는 같은 파일이다 — 고치면 둘 다.
 */
import aibeesApi from './aibeesApi.js';

const POLL_MS = 3000;
const GIVE_UP_MS = 6 * 60 * 1000;   // 워커는 10분 넘게 걸린 작업을 다시 줄 세운다. 화면은 6분까지만 기다린다.

export const isActiveJob = (job) => !!job && (job.status === 'QUEUED' || job.status === 'RUNNING');

/** 버튼·안내 문구 — 대기 중이면 몇 번째인지, 돌고 있으면 만드는 중. */
export const jobLabel = (job) => {
    if (!isActiveJob(job)) return '';
    if (job.status === 'QUEUED' && job.queue_position > 1) return `대기 중 (${job.queue_position}번째)`;
    return '만드는 중…';
};

/**
 * 작업이 끝날 때까지 물어본다. 끝난 작업(DONE·FAILED)을 돌려주고, 그만두면(isCancelled) null.
 * onUpdate(job) 는 상태가 올 때마다 부른다(대기 순번 갱신용).
 */
export async function waitForJob(job, { onUpdate, isCancelled } = {}) {
    let cur = job;
    const started = Date.now();
    while (isActiveJob(cur)) {
        await new Promise(r => setTimeout(r, POLL_MS));
        if (isCancelled?.()) return null;
        if (Date.now() - started > GIVE_UP_MS) {
            return { ...cur, status: 'FAILED', error_message: '시간이 오래 걸리고 있어요. 잠시 뒤 다시 열어 보세요.' };
        }
        try {
            const { data } = await aibeesApi.get(`/api/v1/anthropic/stock-analysis/jobs/${cur.job_id}`);
            if (data?.data) cur = data.data;
        } catch (e) {
            if (e?.response?.status === 404) return null;
            // 잠깐의 네트워크 오류는 다음 차례에 다시 묻는다
        }
        if (isCancelled?.()) return null;
        onUpdate?.(cur);
    }
    return cur;
}

/** 이 종목에서 내가 기다리는(24시간 안에 요청한) 작업 — 화면을 다시 열었을 때 이어서 기다리려고. */
export async function myActiveJobs(stockCode) {
    try {
        const { data } = await aibeesApi.get('/api/v1/anthropic/stock-analysis/jobs', { params: { stock_code: stockCode } });
        return (data?.data ?? []).filter(isActiveJob);
    } catch {
        return [];
    }
}
