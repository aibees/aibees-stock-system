"""
차트 O/X 학습 단위 검증 — DB 불필요. 실행: python -m app.test.test_chart_ox_train_unit
    1. 특징은 기준일까지의 봉만 쓰고 가격 단위에 흔들리지 않는다
    2. 규칙이 있는 답은 배우고, 무작위 답은 배우지 못한다(0.5 근처)
    3. 새 답이 충분히 쌓였을 때만 다시 배운다 · 풀 문제가 모자랄 때만 채운다
    4. 문제로 뽑힌 날은 이후 봉을 바꿔도 그대로고, 크게 빠진 차트는 없다
"""
import sys
from datetime import date, datetime, timedelta
from types import SimpleNamespace

sys.path.insert(0, '../shared')
import numpy as np  # noqa: E402
from stock_shared.ml import chart_ox as M  # noqa: E402
from app.batches.jobs import ChartOxTrainJob as J  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=''):
    (PASS if cond else FAIL).append(name)
    print(('  ✓ ' if cond else '  ✗ ') + name + (f'  ({detail})' if detail and not cond else ''))


def bars(seed, k=1.0, n=179):
    rng = np.random.default_rng(seed)
    c = 10000 * np.exp(np.cumsum(rng.normal(0, .02, n)))
    return [dict(open_price=x * .99 * k, high_price=x * 1.02 * k, low_price=x * .97 * k, close_price=x * k, volume=float(rng.integers(1000, 9000))) for x in c]


class FakeSession:
    """need_refill·need_train 이 읽는 값만 돌려준다."""
    def __init__(self, answers=(), last=None, total=0, done=()):
        self.answers, self.last, self.total, self.done = list(answers), last, total, list(done)

    def execute(self, stmt, p=None):
        s = str(stmt)
        rows = ([self.last] if self.last else []) if 'FROM chart_ox_model' in s else [{'n': self.total}] if s.startswith('SELECT COUNT') else \
            self.done if 'GROUP BY' in s else [r for r in self.answers if r['user_id'] in p['u']]
        return SimpleNamespace(mappings=lambda: SimpleNamespace(all=lambda: rows, first=lambda: rows[0] if rows else None))


def main():
    print('[1] 특징')
    a, b = M.features(bars(1)), M.features(bars(1, 7.0))
    check('가격이 7배여도 같다', np.allclose(a, b))
    check('이름 수와 같다 · 모두 숫자', len(a) == len(M.NAMES) and np.isfinite(a).all())
    check('봉이 모자라면 None', M.features(bars(1)[-100:]) is None)
    flat = [dict(open_price=1000, high_price=1000, low_price=1000, close_price=1000, volume=0)] * 179
    check('움직임이 없는 차트도 계산된다', np.isfinite(M.features(flat)).all())

    print('[2] 학습')
    X = np.array([M.features(bars(i)) for i in range(200)])
    y = (X[:, M.NAMES.index('gap20')] > np.median(X[:, M.NAMES.index('gap20')])).astype(int)
    g, u = np.arange(200), np.r_[np.ones(150, int), np.full(50, 2)]
    m = M.train(X, y, g, u)
    check('규칙이 있는 답은 배운다', m['auc'] > .9 and m['match'] > .8, (m['auc'], m['match']))
    check('사람별 점수', {k: v[0] for k, v in m['by_user'].items()} == {'1': 150, '2': 50} and m['by_user']['2'][1] > .7, m['by_user'])
    rnd = [M.train(X, np.random.default_rng(i).permutation(y), g, u)['auc'] for i in range(5)]
    check('무작위 답은 0.5 근처', .4 < np.mean(rnd) < .6, rnd)
    j = M.judge(m, X[int(np.argmax(X[:, M.NAMES.index('gap20')]))])
    check('판단과 이유', j['answer'] == 'O' and j['good'], j)
    check('한쪽 답이 모자라면 배우지 않는다', M.train(X, np.r_[np.ones(190), np.zeros(10)], g, u) is None)

    print('[3] 할 일이 있는지')
    t0 = datetime(2026, 12, 27, 10)
    ans = lambda n, new=0, user=1: [dict(user_id=user, answer='OX'[i % 2], answer_changed_at=t0 + timedelta(minutes=5 if i < new else -5), stock_code='005930', base_date=date(2026, 1, 2)) for i in range(n)]
    last = lambda n, v=M.VERSION: dict(n=n, learned_until=t0, feature_version=v)
    go = lambda *a, users=(1, 2): len(J.need_train(FakeSession(*a), list(users)))
    check('답이 모자라면 안 배운다', go(ans(20)) == 0)
    check('처음이면 배운다', go(ans(40)) == 40)
    check('새 답 19개면 기다리고 20개면 배운다', (go(ans(120, 19), last(100)), go(ans(120, 20), last(100))) == (0, 120))
    check('많이 배운 뒤에는 10%가 쌓여야 한다', (go(ans(560, 49), last(500)), go(ans(560, 50), last(500))) == (0, 560))
    check('두 사람의 새 답을 합쳐 센다', go(ans(60, 10) + ans(60, 10, 2), last(100)) == 120)
    check('학습 대상이 아닌 사람의 답은 안 쓴다', go(ans(60, 10) + ans(60, 10, 3), last(100)) == 0)
    check('특징이 바뀌면 새 답이 없어도 다시 배운다', go(ans(60), last(60, M.VERSION - 1)) == 60)
    fill = lambda total, *d: J.need_refill(FakeSession(total=total, done=[dict(user_id=a, n=b) for a, b in d]), [1, 2])
    check('안 푼 문제가 200개 밑이면 채운다', (fill(400, (1, 200)), fill(400, (1, 201)), fill(199)) == (False, True, True))

    print('[4] 문제 뽑기')
    hit = 0
    for i in range(60):
        b = bars(i, n=700)
        c = [np.array([x[k] for x in b]) for k in J.OHLCV]
        c[4] = c[4] * 1000
        for d in M.question_days(*c):
            hit += 1
            cut = [x.copy() for x in c]
            for x in cut[:4]:
                x[d + 1:] *= 3
            w = slice(d - 119, d + 1)
            if d not in M.question_days(*cut) or (c[2][w] / np.maximum.accumulate(c[1][w])).min() <= .5 or d + 20 >= 700:
                check('뽑힌 날', False, (i, d))
    check('뽑힌 날이 있고 모두 이후 봉과 무관하다', hit > 0 and '뽑힌 날' not in FAIL, hit)
    print(f'\n통과 {len(PASS)} · 실패 {len(FAIL)}')
    sys.exit(1 if FAIL else 0)


if __name__ == '__main__':
    main()
