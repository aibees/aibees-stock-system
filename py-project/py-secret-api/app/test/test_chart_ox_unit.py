"""
차트 O/X 단위 검증 — DB 불필요(가짜 세션). 실행: python -m app.test.test_chart_ox_unit
    1. outcome: 익절·손절·만기, 같은 날 둘 다 닿으면 손절
    2. build_chart: 답하기 전에는 0~1000 값만, 이동평균은 앞 봉까지 써서 처음부터 나온다
    3. 답하기 전 응답에 종목·날짜·가격·결과가 없다. 남의 답을 못 건드린다(user_id 는 토큰에서만)
"""
import json
import sys
from datetime import date, timedelta
from types import SimpleNamespace

sys.path.insert(0, '../shared')
from flask import Flask, g  # noqa: E402
from app.flask_app.routers import router_chart_ox as R  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=''):
    (PASS if cond else FAIL).append(name)
    print(('  ✓ ' if cond else '  ✗ ') + name + (f'  ({detail})' if detail and not cond else ''))


def bar(i, o, h, l, c, v=1000):
    return {'trade_date': date(2026, 1, 1) + timedelta(days=i), 'open_price': o, 'high_price': h, 'low_price': l, 'close_price': c, 'volume': v}


class FakeDb:
    def __init__(self, before, after):
        self.before, self.after, self.ans, self.sql, self.model = before, after, None, [], None

    def execute(self, stmt, p=None):
        s = str(stmt); self.sql.append((s, p)); rows = []
        if 'INSERT INTO chart_ox_answer' in s:
            self.ans = {**(self.ans or {'first_answer': p['a'], 'note': None, 'after_note': None}), 'answer': p['a']}
        elif 'FROM chart_ox_model' in s:
            rows = [self.model] if self.model else []
        elif 'UPDATE chart_ox_answer' in s:
            self.ans.update({k: p[k] for k in ('note', 'after_note') if k in p})
        elif 'FROM stock_ohlcv_daily' in s:
            rows = self.after if '> :d' in s else self.before[::-1]
        elif 'FROM chart_ox_question' in s:
            a = self.ans or dict.fromkeys(('first_answer', 'answer', 'note', 'after_note'))
            rows = [] if 'JOIN chart_ox_answer' in s and 'LEFT JOIN' not in s and not self.ans else [] if 'RAND()' in s and (self.ans or p['s'] == 7) else [{'question_id': 7, 'stock_code': '005380', 'stock_name': '비밀종목', 'base_date': date(2026, 6, 28), 'ai_answer': 'O',
                     'ai_good': '좋음', 'ai_bad': '걸림', 'result_type': 'TAKE', 'result_day': 2, 'result_pct': 15, **a}]
        return SimpleNamespace(mappings=lambda: SimpleNamespace(first=lambda: rows[0] if rows else None, all=lambda: rows))

    commit = rollback = lambda self: None


def main():
    print('[1] outcome')
    flat = [bar(i, 100, 101, 99, 100) for i in range(20)]
    check('만기', R.chart_ox.outcome(flat) == {'type': 'HOLD', 'day': 20, 'pct': 0.0, 'entry': 100.0}, R.chart_ox.outcome(flat))
    take = flat[:2] + [bar(2, 100, 115, 99, 110)] + flat[3:]
    check('3일째 익절', (R.chart_ox.outcome(take)['type'], R.chart_ox.outcome(take)['day'], R.chart_ox.outcome(take)['pct']) == ('TAKE', 3, 15.0))
    both = flat[:1] + [bar(1, 100, 120, 90, 110)] + flat[2:]
    check('같은 날 둘 다 닿으면 손절', (R.chart_ox.outcome(both)['type'], R.chart_ox.outcome(both)['day'], R.chart_ox.outcome(both)['pct']) == ('STOP', 2, -10.0))

    print('[2] build_chart')
    before = [bar(i, 50000 + i, 50100 + i, 49900 + i, 50050 + i) for i in range(179)]
    c = R.build_chart(before, [])
    check('120봉 · 0~1000', len(c['c']) == 120 and max(c['h']) == 1000 and min(c['l']) == 0)
    check('60일선이 첫 봉부터 나온다', c['ma60'][0] is not None and c['bbu'][0] is not None)
    check('앞 봉이 모자라면 비워 둔다', R.build_chart(before[-120:], [])['ma60'][0] is None)
    c = R.build_chart(before, flat)
    check('답한 뒤 140봉 · 실제 가격', len(c['c']) == 140 and c['bars'] == 120 and c['c'][119] == 50228)

    print('[3] API')
    app, db = Flask(__name__), FakeDb(before, flat)

    def call(fn, *a, body=None, qs=''):
        with app.test_request_context('/' + qs, json=body):
            g.db, g.current_user_id = db, 42
            res = fn.__wrapped__(*a)
            res = res[0] if isinstance(res, tuple) else res
            return res.status_code, res.get_data(as_text=True)
    for name, fn, a in (('다음 문제', R.get_next, ()), ('문제', R.get_question, (7,))):
        code, txt = call(fn, *a)
        check(f'{name}: 답하기 전에는 종목·날짜·가격·결과·AI 판단이 없다',
              code == 200 and not any(k in txt for k in ('비밀종목', '005380', '2026-', '50228', 'result', '"ai', 'TAKE')), txt[:200])
    check('답한 게 없으면 목록이 비어 있다', json.loads(call(R.get_list)[1])['data'] == [])
    check('건너뛴 문제 말고 남은 게 없으면 null', json.loads(call(R.get_next, qs='?skip=7')[1])['data'] is None)
    check('답 전에는 의견을 못 적는다', '의견' not in call(R.put_note, 7, body={'after_note': '의견'})[1] or db.ans is None)
    check('이상한 답은 거절', 'false' in call(R.put_answer, 7, body={'answer': 'Z'})[1] and db.ans is None)
    d = json.loads(call(R.put_answer, 7, body={'answer': 'X', 'user_id': 1})[1])['data']
    check('답하면 종목명·결과·AI 판단이 열린다', d['stock_name'] == '비밀종목' and d['result']['type'] and d['ai']['answer'] == 'O' and len(d['chart']['d']) == 140)
    d = json.loads(call(R.put_answer, 7, body={'answer': 'O'})[1])['data']
    check('답하면 목록에 결과가 붙고 다음 문제에서 빠진다', json.loads(call(R.get_list)[1])['data'][0]['result']['pct'] == 15 and json.loads(call(R.get_next)[1])['data'] is None)
    check('다시 골라도 처음 답은 남는다', (d['first_answer'], d['answer']) == ('X', 'O'))
    call(R.put_note, 7, body={'after_note': ' 좋았다 ', 'answer': 'X'})
    check('의견 저장(앞뒤 공백 제거)', db.ans['after_note'] == '좋았다' and db.ans['answer'] == 'O')
    check('쓰기는 항상 로그인한 사용자 것', all(p['u'] == 42 for s, p in db.sql if 'chart_ox_answer' in s and ('INSERT' in s or 'UPDATE' in s)))

    print('[4] 학습 모델')
    check('모델이 없으면 null', json.loads(call(R.get_model)[1])['data'] is None)
    check('모델이 없으면 문제의 AI 판단을 쓴다', [p['ai'] for s, p in db.sql if 'INSERT INTO chart_ox_answer' in s] == [None, None])
    n = len(R.chart_ox.NAMES)
    db.model = {'model_json': json.dumps({'mean': [0] * n, 'std': [1] * n, 'coef': [0] * n, 'bias': -5}), 'n_o': 50, 'n_x': 40, 'match_rate': .64,
                'base_rate': .55, 'match_by_user': json.dumps({'1': [80, .7, .6], '42': [10, .9, .5]}), 'lessons': '가, 나', 'trained_at': '2026-12-27 10:00:00'}
    db.ans = None
    call(R.put_answer, 7, body={'answer': 'O'}); call(R.put_answer, 7, body={'answer': 'X'})
    ins = [p['ai'] for s, p in db.sql if 'INSERT INTO chart_ox_answer' in s][-2:]
    check('처음 답할 때만 내 모델의 판단을 남긴다', ins == ['X', None], ins)
    d = json.loads(call(R.get_model)[1])['data']
    check('모델 요약', (d['count'], d['match'], d['mine'], d['lessons']) == (90, .64, False, '가, 나'))
    db.model['match_by_user'] = json.dumps({'42': [40, .7, .6]})
    d = json.loads(call(R.get_model)[1])['data']
    check('내 답이 30개를 넘으면 나와 같은 비율', (d['match'], d['base'], d['mine']) == (.7, .6, True))
    db.model = {**db.model, 'model_json': '{깨짐'}
    db.ans = None
    check('모델이 깨져도 답은 저장된다', 'true' in call(R.put_answer, 7, body={'answer': 'O'})[1] and db.ans['answer'] == 'O')
    print(f'\n통과 {len(PASS)} · 실패 {len(FAIL)}')
    sys.exit(1 if FAIL else 0)


if __name__ == '__main__':
    main()
