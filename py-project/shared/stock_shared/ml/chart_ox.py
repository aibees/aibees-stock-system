"""
차트 O/X(2026-12-27) — 문제 뽑기·결과 계산·학습. 여러 사람이 고른 O/X 를 모아 '사람이라면 O 라고 할 차트인가'를 배운다.

입력은 답할 때 보던 차트뿐이다(기준일까지의 일봉). 결과(익절·손절)는 학습에 쓰지 않는다 — 사람의 눈을 배우는 모델이다.
특징은 1회차 연구에서 O/X 를 가른 모양 값 + 사용자가 의견에 적은 기준(120일 추세, 거래량 늘었는지, 큰 하락, 윗꼬리, 하한가 이력).
모델은 표준화 + 로지스틱 회귀. 표본이 수백 개라 복잡한 모델을 쓰지 않는다.
⚠ 실전 매수 순서에 쓴다(2026-12-27): StockBuyCheckJob 이 최신 모델의 predict 로 매수 후보를 줄 세운다(공통코드 WAVE2_RANK).
  특징·계산을 바꾸면 사는 종목이 달라진다. 이름이 바뀌면 다시 배울 때까지 거래량순으로 간다.
"""
import numpy as np

from stock_shared.strategy import wave2_breakout as W

VERSION = 1                 # FEATURES·계산식을 바꾸면 올린다 → 배치가 모두 다시 배운다
BARS, LEAD, AFTER = 120, 59, 20   # 보여 주는 봉 · 이동평균용 앞 봉 · 결과 봉
TAKE, STOP = 1.15, 0.90
MAX_DROP = 0.5              # 120일 안에 이보다 크게 빠진 차트는 문제로 내지 않는다(사용자 의견)
MIN_EACH = 15               # O, X 가 각각 이만큼은 있어야 학습한다
C_REG = 0.1
CLIP = 3.0

# 이름: (값이 클 때 말, 값이 작을 때 말). 화면의 '좋게 본 점 / 걸린 점' 문구
FEATURES = {
    'pos120':    ('120일 중 높은 자리에 있음', '120일 중 낮은 자리에 있음'),
    'since_hi':  ('고점 뒤 충분히 쉼', '고점에서 내려온 지 얼마 안 됨'),
    'since_lo':  ('저점 뒤 반등이 자리 잡음', '저점에서 나온 지 얼마 안 됨'),
    'gap20':     ('20일선 위로 올라섬', '20일선을 뚜렷이 넘지 못함'),
    'gap60':     ('60일선 위에 있음', '60일선 아래에 있음'),
    'slope20':   ('20일선이 올라가는 중', '20일선이 아직 내려가는 중'),
    'slope60':   ('60일선이 올라가는 중', '60일선이 아직 내려가는 중'),
    'cross':     ('20일선이 60일선 위에 있음', '20일선이 60일선 아래에 있음'),
    'bb_pos':    ('볼린저 상단 가까이 올라옴', '볼린저 안에서 아직 낮은 자리'),
    'bb_width':  ('볼린저 폭이 아직 넓음', '볼린저 폭이 좁게 모였다가 움직임'),
    'up20':      ('최근 20일 흐름이 오르는 중', '최근 20일 흐름이 약함'),
    'up5':       ('최근 5일 힘이 좋음', '최근 5일 힘이 약함'),
    'higher_lo': ('저점을 높이는 중', '저점이 낮아지는 중'),
    'body':      ('마지막 봉이 힘 있는 양봉', '마지막 봉에 힘이 없음'),
    'vol_today': ('마지막 날 거래량이 평소보다 많음', '마지막 날 거래량이 평소보다 적음'),
    'vol5':      ('최근 거래량이 늘어남', '최근 거래량이 적음'),
    'smooth':    ('흐름이 매끄러움', '흐름이 들쭉날쭉함'),
    # 사용자 의견에서 온 기준
    'trend120':  ('120일 전체가 상승세', '120일 전체가 하락세'),
    'vol_grow':  ('처음보다 거래량이 늘어남', '처음보다 거래량이 줄어듦'),
    'drop':      ('큰 하락이 있었음', '큰 하락이 없었음'),
    'wick':      ('마지막 봉 윗꼬리가 김', '마지막 봉 윗꼬리가 짧음'),
    'crash':     ('하루에 크게 떨어진 날이 있음', '하루에 크게 떨어진 날이 없음'),
}
NAMES = list(FEATURES)


def question_days(o, h, l, c, v) -> list:
    """문제로 낼 봉 번호. 눈 모양의 틀(L0→H0→L1)에서 종가가 하락 추세선을 처음 넘은 봉 — 거래량·추세 조건은 걸지 않는다(그걸 사람이 가르친다)."""
    if min(o.min(initial=1), h.min(initial=1), l.min(initial=1), c.min(initial=1)) <= 0:
        return []
    piv, out = W.pivot_lows(l), []
    for i in range(max(W.MIN_BARS, BARS + LEAD) - 1, len(c) - AFTER):
        s = W._eye_shape(h, l, piv, int(np.searchsorted(piv, i - W.PIVOT_K, side='right')) - 1, i)
        if not s or l[i] < s['l1'] or c[i] <= s['h0'] + s['slope'] * (i - s['b0']) or c[i - 1] > s['h0'] + s['slope'] * (i - 1 - s['b0']):
            continue
        w = slice(i - BARS + 1, i + 1)
        if c[i] >= W.MIN_PRICE and (c[i - 19:i + 1] * v[i - 19:i + 1]).mean() >= W.MIN_AMOUNT and (l[w] / np.maximum.accumulate(h[w])).min() > 1 - MAX_DROP:
            out.append(i)
    return out


def outcome(after: list) -> dict:
    """다음 거래일 시가에 사서 +15% 익절 / -10% 손절 / 20일 만기. 같은 날 둘 다 닿으면 손절로 본다."""
    entry = float(after[0]['open_price'])
    for i, b in enumerate(after, 1):
        if float(b['low_price']) <= entry * STOP:
            return {'type': 'STOP', 'day': i, 'pct': round((STOP - 1) * 100, 1), 'entry': entry}
        if float(b['high_price']) >= entry * TAKE:
            return {'type': 'TAKE', 'day': i, 'pct': round((TAKE - 1) * 100, 1), 'entry': entry}
    return {'type': 'HOLD', 'day': len(after), 'pct': round((float(after[-1]['close_price']) / entry - 1) * 100, 1), 'entry': entry}


def features(bars: list) -> list | None:
    """bars: 기준일까지의 일봉(오름차순, open_price 등). 봉이 모자라면 None."""
    if len(bars) < BARS + 20:
        return None
    o, h, l, c, v = (np.array([float(b[k] or 0) for b in bars]) for k in ('open_price', 'high_price', 'low_price', 'close_price', 'volume'))
    if min(o.min(), h.min(), l.min(), c.min()) <= 0:
        return None
    m20, m60 = (np.convolve(c, np.ones(k) / k, 'valid') for k in (20, 60))
    C, H, L, V = c[-BARS:], h[-BARS:], l[-BARS:], v[-BARS:]
    lo, hi = L.min(), H.max()
    s = (hi - lo) or 1.0
    width = [C[j - 20:j].std() / C[j - 20:j].mean() for j in range(40, BARS + 1, 10)]
    t = np.arange(BARS) - (BARS - 1) / 2
    peak = np.maximum.accumulate(H)
    out = {
        'pos120': (C[-1] - lo) / s, 'since_hi': BARS - 1 - H.argmax(), 'since_lo': BARS - 1 - L.argmin(),
        'gap20': (C[-1] - m20[-1]) / s, 'gap60': (C[-1] - m60[-1]) / s,
        'slope20': (m20[-1] - m20[-11]) / s, 'slope60': (m60[-1] - m60[-21]) / s, 'cross': (m20[-1] - m60[-1]) / s,
        'bb_pos': (C[-1] - m20[-1]) / (2 * C[-20:].std() + 1e-9), 'bb_width': width[-1] / (max(width) or 1.0),
        'up20': (C[-1] - C[-21]) / s, 'up5': (C[-1] - C[-6]) / s, 'higher_lo': (L[-10:].min() - L[-60:-10].min()) / s,
        'body': (C[-1] - o[-1]) / s, 'vol_today': np.log((V[-1] + 1) / (V[-21:-1].mean() + 1)), 'vol5': np.log((V[-5:].mean() + 1) / (V[-60:].mean() + 1)),
        'smooth': abs(C[-1] - C[-60]) / (np.abs(np.diff(C[-60:])).sum() or 1.0),
        'trend120': float(t @ np.log(C) / (t @ t) * (BARS - 1)), 'vol_grow': np.log((V[-10:].mean() + 1) / (V[:10].mean() + 1)),
        'drop': float((1 - L / peak).max()), 'wick': (H[-1] - max(C[-1], o[-1])) / s, 'crash': float(-np.diff(np.log(C)).min()),
    }
    return [float(out[k]) for k in NAMES]


def _fit(X, y) -> dict:
    from sklearn.linear_model import LogisticRegression
    mean, std = X.mean(0), X.std(0)
    std[std == 0] = 1.0
    m = LogisticRegression(C=C_REG, max_iter=2000).fit(((X - mean) / std).clip(-CLIP, CLIP), y)
    return {'mean': mean.tolist(), 'std': std.tolist(), 'coef': m.coef_[0].tolist(), 'bias': float(m.intercept_[0])}


def _parts(model: dict, X) -> np.ndarray:
    z = ((np.atleast_2d(X) - np.array(model['mean'])) / np.array(model['std'])).clip(-CLIP, CLIP)
    return z * np.array(model['coef'])


def predict(model: dict, X) -> np.ndarray:
    return 1 / (1 + np.exp(-(_parts(model, X).sum(1) + model['bias'])))


def _score(y, p) -> list:
    """[개수, 같은 답 비율, 많은 쪽만 찍었을 때 비율]"""
    return [len(y), round(float(((p >= .5) == (y == 1)).mean()), 4), round(float(max(y.mean(), 1 - y.mean())), 4)]


def train(X, y, groups, users) -> dict | None:
    """y: 1=O, 0=X. groups: 종목코드(같은 종목은 배우는 쪽과 재는 쪽에 나눠 넣지 않는다), users: 답한 사람.
    표본이 모자라면 None. 점수는 모두 **배우지 않은 종목**으로 잰 값(5묶음 교차검증 10번의 평균 확률)."""
    from sklearn.metrics import roc_auc_score
    from sklearn.model_selection import StratifiedGroupKFold
    X, y, groups, users = np.asarray(X, float), np.asarray(y, int), np.asarray(groups), np.asarray(users)
    if not len(y) or min((y == 1).sum(), (y == 0).sum()) < MIN_EACH:
        return None
    runs = []
    for seed in range(10):
        p = np.zeros(len(y))
        for a, b in StratifiedGroupKFold(5, shuffle=True, random_state=seed).split(X, y, groups):
            p[b] = predict(_fit(X[a], y[a]), X[b])
        runs.append(p)
    each = [_score(y, p) for p in runs]
    by_user = {str(u): [int((users == u).sum()), round(float(np.mean([_score(y[users == u], p[users == u])[1] for p in runs])), 4), _score(y[users == u], runs[0][users == u])[2]]
               for u in sorted(set(users.tolist()))}
    return {**_fit(X, y), 'names': NAMES, 'auc': float(np.mean([roc_auc_score(y, p) for p in runs])),
            'match': float(np.mean([e[1] for e in each])), 'base': each[0][2], 'by_user': by_user}


def judge(model: dict, x) -> dict:
    """차트 하나의 판단. good/bad 는 O 쪽·X 쪽으로 가장 크게 민 특징 2개씩."""
    part, z = _parts(model, x)[0], (np.asarray(x) - np.array(model['mean'])) / np.array(model['std'])
    p = float(predict(model, x)[0])
    say = lambda i: FEATURES[NAMES[i]][0 if z[i] > 0 else 1]
    order = np.argsort(part)
    return {'prob': p, 'answer': 'O' if p >= .5 else 'X',
            'good': ', '.join(say(i) for i in order[::-1][:2] if part[i] > .05), 'bad': ', '.join(say(i) for i in order[:2] if part[i] < -.05)}


def lessons(model: dict, n: int = 5) -> list:
    """배운 것 — 가장 크게 작용하는 특징 n 개를 O 로 보는 쪽 말로."""
    c = model['coef']
    return [FEATURES[NAMES[i]][0 if c[i] > 0 else 1] for i in np.argsort(-np.abs(c))[:n]]
