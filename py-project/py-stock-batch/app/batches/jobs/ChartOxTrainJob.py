"""차트 O/X — 풀 문제를 채우고, 새 답이 충분히 쌓이면 다시 배운다.

실행
    30분마다. batch_job_master 등록은 sql/stock/016_chart_ox_register.sql. 할 일이 없으면 배치 기록도 남기지 않는다.

문제 채우기
    학습 사용자 중 누구든 안 푼 문제가 REFILL_BELOW 개보다 적으면 REFILL_ADD 개를 만든다. 사용자는 하고 싶은 만큼 푼다.
    종목마다 무작위로 한 날만 뽑고, 같은 종목의 다른 문제와는 GAP_DAYS 일 이상 떨어뜨린다. 결과(20거래일)가 끝난 날만 쓴다.

학습
    공통코드 stock/setting/batch/CHART_OX_TRAIN_USERS(기본 1,2) 사용자들의 지금 답(O/X)을 함께 배운다. '모르겠음'은 쓰지 않는다.
    마지막 학습 뒤 새로 고르거나 바꾼 답이 MIN_NEW 개 이상이고 배운 답의 NEW_RATIO 이상일 때 돈다.
    의견 글은 숫자 모델이 읽지 못한다 — 의견에서 나온 기준은 stock_shared.ml.chart_ox.FEATURES 에 사람이 옮기고 VERSION 을 올린다(그러면 바로 다시 배운다).

⚠ 여기서 새로 배운 모델은 다음 StockBuyCheckJob 부터 실전 매수 후보의 순서를 정한다(공통코드 WAVE2_RANK=EYE_SCORE). 사는 조건은 바꾸지 않는다.
"""
import json
import random

import numpy as np
from sqlalchemy import bindparam, text

from app.batches.jobs.job import Job
from stock_shared.db.database import dbConn
from stock_shared.ml import chart_ox

BARS = chart_ox.BARS + chart_ox.LEAD
AUTO_SET = 2
REFILL_BELOW, REFILL_ADD, GAP_DAYS = 200, 300, 90
MIN_NEW, NEW_RATIO = 20, 0.1
TRAIN_USERS_DEFAULT = [1, 2]
OHLCV = ('open_price', 'high_price', 'low_price', 'close_price', 'volume')


def train_users(session) -> list:
    r = session.execute(text("SELECT `desc` AS v FROM master_codes WHERE `system` = 'stock' AND source = 'setting' "
                             "AND category = 'batch' AND code = 'CHART_OX_TRAIN_USERS'")).mappings().first()
    ids = [int(x) for x in str(r['v']).split(',') if x.strip().isdigit()] if r else []
    return ids or TRAIN_USERS_DEFAULT


def need_refill(session, users: list) -> bool:
    total = session.execute(text("SELECT COUNT(*) AS n FROM chart_ox_question WHERE enabled_flag = 'Y'")).mappings().first()['n']
    done = {r['user_id']: r['n'] for r in session.execute(text("""
        SELECT a.user_id, COUNT(*) AS n FROM chart_ox_answer a JOIN chart_ox_question q ON q.question_id = a.question_id
         WHERE q.enabled_flag = 'Y' GROUP BY a.user_id""")).mappings().all()}
    return any(total - done.get(u, 0) < REFILL_BELOW for u in users)


def need_train(session, users: list) -> list:
    """배울 답 전체. 아직 배울 만큼 쌓이지 않았으면 빈 목록."""
    rows = session.execute(text("""
        SELECT a.user_id, a.answer, a.answer_changed_at, q.stock_code, q.base_date
          FROM chart_ox_answer a JOIN chart_ox_question q ON q.question_id = a.question_id
         WHERE a.answer IN ('O', 'X') AND a.user_id IN :u ORDER BY a.user_id, a.question_id""")
        .bindparams(bindparam('u', expanding=True)), {'u': users}).mappings().all()
    n_o = sum(r['answer'] == 'O' for r in rows)
    if min(n_o, len(rows) - n_o) < chart_ox.MIN_EACH:
        return []
    last = session.execute(text("SELECT n_o + n_x AS n, learned_until, feature_version FROM chart_ox_model ORDER BY model_id DESC LIMIT 1")).mappings().first()
    if not last or last['feature_version'] != chart_ox.VERSION:
        return rows
    new = sum(r['answer_changed_at'] > last['learned_until'] for r in rows)
    return rows if new >= max(MIN_NEW, last['n'] * NEW_RATIO) else []


class ChartOxTrainJob(Job):
    def __init__(self):
        super().__init__()
        self.job_name = 'ChartOxTrainJob'
        self.push_notify = False   # 하루에 여러 번 돈다 — 시작/종료 알림은 끈다(실패 알림은 그대로 간다)

    def get_name(self):
        return self.job_name

    def process(self, **kwargs):
        dbConn.engine.dispose()     # job.process 와 같은 이유(부모 프로세스의 커넥션을 쓰지 않는다)
        session = dbConn.get_session()
        try:
            users = train_users(session)
            if not need_refill(session, users) and not need_train(session, users):
                return
        finally:
            session.remove()
        super().process(**kwargs)

    def refill(self) -> int:
        used = {}
        for r in self.session.execute(text("SELECT stock_code, base_date FROM chart_ox_question")).mappings().all():
            used.setdefault(r['stock_code'], []).append(r['base_date'])
        seq = self.session.execute(text("SELECT COALESCE(MAX(seq), 0) AS n FROM chart_ox_question WHERE set_no = :s"), {'s': AUTO_SET}).mappings().first()['n']
        stocks = [dict(r) for r in self.session.execute(text(
            "SELECT stock_code, stock_name FROM master_stock WHERE group_code = 'ST' AND stock_code LIKE '%0'")).mappings().all()]
        random.shuffle(stocks)
        added = 0
        for s in stocks:
            if added >= REFILL_ADD:
                break
            bars = self.session.execute(text(f"SELECT trade_date, {', '.join(OHLCV)} FROM stock_ohlcv_daily WHERE stock_code = :c ORDER BY trade_date"),
                                        {'c': s['stock_code']}).mappings().all()
            if not bars:
                continue
            cols = [np.array([float(b[k] or 0) for b in bars]) for k in OHLCV]
            days = [i for i in chart_ox.question_days(*cols)
                    if all(abs((bars[i]['trade_date'] - d).days) >= GAP_DAYS for d in used.get(s['stock_code'], []))]
            if not days:
                continue
            i = random.choice(days)
            res = chart_ox.outcome(bars[i + 1:i + 1 + chart_ox.AFTER])
            added += 1
            self.session.execute(text("""
                INSERT INTO chart_ox_question (set_no, seq, stock_code, stock_name, base_date, result_type, result_day, result_pct)
                VALUES (:s, :n, :c, :m, :d, :t, :y, :p)"""),
                {'s': AUTO_SET, 'n': seq + added, 'c': s['stock_code'], 'm': s['stock_name'], 'd': bars[i]['trade_date'],
                 't': res['type'], 'y': res['day'], 'p': res['pct']})
        self.session.commit()
        return added

    def _features(self, row):
        bars = self.session.execute(text(f"""
            SELECT {', '.join(OHLCV)} FROM stock_ohlcv_daily
             WHERE stock_code = :c AND trade_date <= :d ORDER BY trade_date DESC LIMIT {BARS}"""),
            {'c': row['stock_code'], 'd': row['base_date']}).mappings().all()
        return chart_ox.features(list(reversed(bars)))

    def learn(self, rows) -> str:
        X, keep = [], []
        for r in rows:
            x = self._features(r)
            if x:
                X.append(x); keep.append(r)
        m = chart_ox.train(X, [r['answer'] == 'O' for r in keep], [r['stock_code'] for r in keep], [r['user_id'] for r in keep])
        if not m:
            raise RuntimeError(f'차트를 읽을 수 있는 답이 {len(keep)}/{len(rows)}개라 배우지 못했습니다')
        n_o = sum(r['answer'] == 'O' for r in keep)
        self.session.execute(text("""
            INSERT INTO chart_ox_model (learned_until, feature_version, n_o, n_x, match_rate, base_rate, match_by_user, auc, lessons, model_json, trained_at)
            VALUES (:t, :v, :o, :x, :m, :b, :w, :a, :l, :j, NOW())"""),
            {'t': max(r['answer_changed_at'] for r in rows), 'v': chart_ox.VERSION, 'o': n_o, 'x': len(keep) - n_o,
             'm': round(m['match'], 4), 'b': round(m['base'], 4), 'w': json.dumps(m['by_user']), 'a': round(m['auc'], 4),
             'l': ', '.join(chart_ox.lessons(m)), 'j': json.dumps({k: m[k] for k in ('names', 'mean', 'std', 'coef', 'bias')})})
        self.session.commit()
        return f"학습 {len(keep)}개, 일치 {m['match']:.0%}(한쪽만 {m['base']:.0%}), 구분력 {m['auc']:.2f}, 사람별 {m['by_user']}"

    def run_batch(self, **kwargs):
        users, desc, cnt = train_users(self.session), [], 0
        if need_refill(self.session, users):
            cnt = self.refill()
            desc.append(f'새 문제 {cnt}개')
        rows = need_train(self.session, users)
        if rows:
            desc.append(self.learn(rows))
        print(f"[ChartOxTrainJob] {desc}", flush=True)
        return {'status': 'SUCCESS', 'batch_cnt': cnt, 'desc': (', '.join(desc) or '할 일 없음')[:255]}
