"""2파 하락 추세선 돌파 + 거래량 — 매수추천 종합순위(StockBuyCheckJob)와 백테스트(app/test/bt_wave2_trendline.py)의 단일 출처.

엘리엇 1파(L0→H1) 뒤 2파 조정의 하락 추세를 깨고 3파가 시작되는 날을 찾는다.
    스윙      : 하루씩 진행하는 ZigZag, 장중 고가·저가, 반전폭 = max(ATR14 × 4, 3%)  (그날까지 확정된 스윙만)
    2파 구간  : 확정 스윙 L0 → H1 다음, 종가가 아직 H1 을 넘지 않은 동안
    추세선    : H1 에서 출발해 H1 이후 (어제까지의) 고가를 전부 위에서 덮는 가장 완만한 직선(기울기 < 0 만)
    돌파(tl)  : 종가 > 추세선 이고 전날 종가 <= 추세선 인 첫 봉(2파 구간당 1회)
                조건: H1 이후 5봉 이상, 2파 최저 > L0, 되돌림 (H1 - 최저)/(H1 - L0) ∈ [0.382, 0.786], 종가 < H1
    거래량    : 돌파일 거래량 / 직전 20일 평균. 매수 신호는 VOL_MIN(2배) 이상.
검증(2022-10~2026-10 전 종목, +15%/-8%/10일): 거래량 2배↑ 1,249건 매매당 +0.74%(종목 단위 90% +0.27~+1.23, 2023~26 매년 +),
현행 매도 규칙(손절 -8%)으로는 +1.07%. 거래량이 클수록 좋아져 순위는 거래량 배수 큰 순.
"""
import numpy as np
import pandas as pd

from stock_shared.chart_analysis.indicators import atr as atr_fn

MULT, MIN_PCT = 4.0, 3.0
VOL_MIN = 2.0
# 후보 필터(백테스트와 동일)
#   MIN_CAP: 2026-12-19 사용자(대표) 승인으로 1000억 → 100억. 실전 게이트 모집단(universe_stats)도 같은 값을 쓴다.
#     근거(2023~2026, 게이트·현행 매도): 늘어나는 신호는 연 17건 안팎(대부분 300~1000억). 갭 차단 1%와 함께 쓰는 조건.
MIN_BARS, MIN_PRICE, MIN_AMOUNT, MIN_CAP = 250, 1000, 5e8, 100e8


def scan(df: pd.DataFrame, a: np.ndarray) -> list:
    """[(kind, i, vol_ratio, retr, since_h1, h1)] — kind: tl(추세선 돌파) / ma20(20일선 돌파) / h1(1파 고점 돌파)."""
    high, low, close = (df[k].to_numpy(float) for k in ('high', 'low', 'close'))
    vol = df['volume'].to_numpy(float)
    ma20 = pd.Series(close).rolling(20).mean().to_numpy()
    v20 = pd.Series(vol).rolling(20).mean().shift(1).to_numpy()
    n = len(df)
    piv, direction, ext_i, hi_i, lo_i = [], 0, 0, 0, 0
    ctx = None          # 2파 구간 상태: dict(i0, p0, i1, p1, done_tl, done_ma, done_h1)
    out = []

    def thr(i, ref):
        return max(a[i] * MULT, ref * MIN_PCT / 100)

    for i in range(1, n):
        new_pivot = None
        if direction == 0:
            if high[i] > high[hi_i]:
                hi_i = i
            if low[i] < low[lo_i]:
                lo_i = i
            if lo_i < hi_i and high[hi_i] - low[lo_i] >= thr(i, low[lo_i]):
                piv.append(('L', lo_i, low[lo_i])); direction, ext_i = 1, hi_i
            elif hi_i < lo_i and high[hi_i] - low[lo_i] >= thr(i, high[hi_i]):
                piv.append(('H', hi_i, high[hi_i])); direction, ext_i = -1, lo_i; new_pivot = 'H'
        elif direction > 0:
            if high[i] > high[ext_i]:
                ext_i = i
            elif high[ext_i] - low[i] >= thr(i, high[ext_i]):
                piv.append(('H', ext_i, high[ext_i])); direction, ext_i = -1, i; new_pivot = 'H'
        else:
            if low[i] < low[ext_i]:
                ext_i = i
            elif high[i] - low[ext_i] >= thr(i, low[ext_i]):
                piv.append(('L', ext_i, low[ext_i])); direction, ext_i = 1, i

        # 새 고점 H1 이 확정되면 2파 구간 시작(그 앞이 L0)
        if new_pivot == 'H' and len(piv) >= 2 and piv[-2][0] == 'L':
            ctx = {'i0': piv[-2][1], 'p0': piv[-2][2], 'i1': piv[-1][1], 'p1': piv[-1][2],
                   'tl': False, 'ma': False, 'h1': False}
        if ctx is None:
            continue
        i0, p0, i1, p1 = ctx['i0'], ctx['p0'], ctx['i1'], ctx['p1']
        lo_since = low[i1 + 1:i + 1].min() if i > i1 else p1
        if lo_since <= p0:                 # 2파가 1파 시작점을 깸 → 해석 무효
            ctx = None
            continue
        retr = (p1 - lo_since) / (p1 - p0) if p1 > p0 else 0
        structure_ok = 0.382 <= retr <= 0.786 and i - i1 >= 5
        vr = vol[i] / v20[i] if v20[i] and v20[i] > 0 else np.nan

        if close[i] > p1:                  # 1파 고점 돌파 — 여기서 2파 구간 종료
            if structure_ok and not ctx['h1']:
                out.append(('h1', i, vr, retr, i - i1, p1))
            ctx = None
            continue
        if not structure_ok:
            continue
        # 하락 추세선: H1 이후 (어제까지) 고가를 위에서 덮는 가장 완만한 선
        js = np.arange(i1 + 2, i)
        if len(js) >= 2 and not ctx['tl']:
            slope = np.max((high[js] - p1) / (js - i1))
            if slope < 0:
                line_t, line_y = p1 + slope * (i - i1), p1 + slope * (i - 1 - i1)
                if close[i] > line_t and close[i - 1] <= line_y:
                    out.append(('tl', i, vr, retr, i - i1, p1))
                    ctx['tl'] = True
        if not ctx['ma'] and ma20[i] == ma20[i] and close[i] > ma20[i] and close[i - 1] <= ma20[i - 1]:
            out.append(('ma20', i, vr, retr, i - i1, p1))
            ctx['ma'] = True
    return out


# ┏━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┓
# ┃ ⚠ 비밀상회(private 고객) 실전 자동매매 게이트 — 수정·삭제 금지                                         ┃
# ┃   universe_stats·gate_pool 은 StockBuyCheckJob 이 워커가 실제 돈으로 사는 종목(composite_rank_no)을 고를 때 쓴다. ┃
# ┃   사용자(대표)의 명시적 승인 없이 정의(사전 필터·vol20·above20·백분위 계산·쉬는 날 규칙)를 바꾸지 말 것.        ┃
# ┃   백테스트(app/test/bt_final_*.py)와 같은 정의여야 한다. 확인: app/test/test_wave2_gate_unit.py                ┃
# ┃   today_signal·scan(2파 판정)도 같은 매매 경로이므로 같은 원칙을 따른다.                                       ┃
# ┗━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┛
def universe_stats(df: pd.DataFrame, listed_shares, bad: bool, code: str) -> dict | None:
    """2파 후보 필터(today_signal 과 같은 사전 필터)를 통과한 종목의 그날 값 — 실전 매수 게이트용 모집단.
        vol20   : 최근 20봉 일간 로그수익 표준편차(그날 모집단 안 백분위로 변동성 상위 1/3 판정)
        above20 : 종가 > 20일 단순이동평균(그날 모집단 비율 = 시장 폭)
    필터를 못 넘거나 봉이 모자라면 None."""
    n = len(df)
    if n < MIN_BARS or bad or not str(code).endswith('0') or not listed_shares:
        return None
    c = df['close'].to_numpy(float)
    v = df['volume'].to_numpy(float)
    amt20 = float(np.mean(c[-20:] * v[-20:]))
    if c[-1] < MIN_PRICE or amt20 < MIN_AMOUNT or c[-1] * float(listed_shares) < MIN_CAP:
        return None
    lr = np.diff(np.log(np.where(c[-21:] > 0, c[-21:], np.nan)))
    vol20 = float(np.nanstd(lr, ddof=1)) if np.isfinite(lr).sum() >= 20 else None
    if vol20 is None or not np.isfinite(vol20):
        return None
    return {'vol20': vol20, 'above20': bool(c[-1] > float(np.mean(c[-20:])))}


def gate_pool(pool: list, universe: list, min_vol_pct: float, min_breadth: float) -> tuple[list, dict]:
    """실전 매수 게이트(2026-11-16 확정). pool 의 각 항목은 'vol20' 을 가진다.
    시장 폭(universe 중 above20 비율)이 min_breadth 미만이면 그날은 쉰다(빈 목록).
    아니면 universe 안 vol20 백분위가 min_vol_pct 이상인 신호만 남긴다(pandas rank(pct=True) 와 같은 평균 순위).
    universe 가 비어 있으면 게이트를 걸지 않는다(배치 일부 실패로 모집단을 못 모은 날 매수가 멈추지 않게)."""
    info = {'universe': len(universe), 'breadth': None, 'kept': len(pool), 'skipped_day': False}
    if not universe:
        return list(pool), info
    vols = np.array([u['vol20'] for u in universe], float)
    breadth = float(np.mean([u['above20'] for u in universe]))
    info['breadth'] = breadth
    if breadth < min_breadth:
        info['kept'], info['skipped_day'] = 0, True
        return [], info
    out = []
    m = len(vols)
    for r in pool:
        x = r.get('vol20')
        if x is None:
            continue
        less, equal = float(np.sum(vols < x)), float(np.sum(vols == x))
        # 후보는 보통 모집단 안에 있다(같은 값 ≥1개) → 평균 순위. 없으면 끼워 넣은 자리로 계산.
        pct = (less + (equal + 1) / 2) / m if equal else (less + 1) / (m + 1)
        r = {**r, 'vol_pct': pct}
        if pct >= min_vol_pct:
            out.append(r)
    info['kept'] = len(out)
    return out, info


def today_signal(df: pd.DataFrame, listed_shares, bad: bool, code: str) -> dict | None:
    """df(일봉 오름차순, open/high/low/close/volume)의 **마지막 봉**이 매수 신호면 정보 dict, 아니면 None."""
    n = len(df)
    if n < MIN_BARS or bad or not str(code).endswith('0') or not listed_shares:
        return None
    c = df['close'].to_numpy(float)
    v = df['volume'].to_numpy(float)
    amt20 = float(np.mean(c[-20:] * v[-20:]))
    cap = c[-1] * float(listed_shares)
    if c[-1] < MIN_PRICE or amt20 < MIN_AMOUNT or cap < MIN_CAP:
        return None
    a = atr_fn(df['high'].astype(float), df['low'].astype(float), df['close'].astype(float)).bfill().fillna(0).to_numpy()
    for kind, i, vr, retr, since_h1, h1 in scan(df.reset_index(drop=True), a):
        if kind == 'tl' and i == n - 1 and vr == vr and vr >= VOL_MIN:
            return {'vol_ratio': float(vr), 'retr': float(retr), 'since_h1': int(since_h1),
                    'h1': float(h1), 'to_h1': float(h1 / c[-1] - 1), 'cap': cap, 'amt20': amt20}
    return None


def breakout_miss(df: pd.DataFrame, listed_shares, bad: bool, code: str, vol_limit: float | None = None) -> dict | None:
    """화면 표시 전용(눌림목 구간종목 '아깝게 빠진 종목') — 매매 경로(today_signal·게이트)에는 쓰지 않는다.

    마지막 봉이 2파 하락 추세선 돌파('tl')인데 사전 필터·거래량 배수 중 하나라도 못 넘은 종목의 정보와 빠진 이유.
    우선주·ETF 등(코드 끝이 0 아님)과 관리·거래정지 종목은 애초에 사지 않으므로 None.
    모든 조건을 넘었으면 today_signal 이 잡으므로 None(중복 방지).
    vol_limit: 배치 사전 필터의 당일 거래량 하한(StockBuyCheckJob 이 이 기준 미달 종목을 2파 판정 전에 건너뛴다).
    """
    n = len(df)
    if bad or not str(code).endswith('0') or not listed_shares or n < 60:
        return None
    c = df['close'].to_numpy(float)
    v = df['volume'].to_numpy(float)
    a = atr_fn(df['high'].astype(float), df['low'].astype(float), df['close'].astype(float)).bfill().fillna(0).to_numpy()
    hit = None
    for kind, i, vr, retr, since_h1, h1 in scan(df.reset_index(drop=True), a):
        if kind == 'tl' and i == n - 1:
            hit = (vr, retr, since_h1, h1)
    if hit is None:
        return None
    vr, retr, since_h1, h1 = hit
    amt20 = float(np.mean(c[-20:] * v[-20:]))
    cap = c[-1] * float(listed_shares)
    reasons = []
    if not (vr == vr and vr >= VOL_MIN):
        reasons.append(f'거래량 {vr:.1f}배' if vr == vr else '거래량 배수 없음')
    if cap < MIN_CAP:
        reasons.append(f'시총 {cap / 1e8:.0f}억')
    if amt20 < MIN_AMOUNT:
        reasons.append(f'거래대금 {amt20 / 1e8:.1f}억')
    if vol_limit and v[-1] < vol_limit:
        reasons.append(f'당일 {v[-1] / 1e4:.0f}만주' if v[-1] >= 1e4 else f'당일 {int(v[-1]):,}주')
    if c[-1] < MIN_PRICE:
        reasons.append('1000원 미만')
    if n < MIN_BARS:
        reasons.append('상장 1년 미만')
    if not reasons:
        return None
    lr = np.diff(np.log(np.where(c[-21:] > 0, c[-21:], np.nan)))
    vol20 = float(np.nanstd(lr, ddof=1)) if np.isfinite(lr).sum() >= 20 else None
    return {'vol_ratio': float(vr) if vr == vr else None, 'retr': float(retr), 'since_h1': int(since_h1),
            'to_h1': float(h1 / c[-1] - 1), 'cap': cap, 'amt20': amt20, 'vol20': vol20, 'reasons': reasons}


# ── 눈 모양 신호 + 거래량 조건 (2026-12-27 사용자(대표) 승인: "3번 무조건 적용해") ─────────────────
#   ⚠ 비밀상회 실전 매매 경로 — 승인 없이 수정·삭제 금지. 확인: app/test/test_wave2_eye_unit.py
#   ATR 스윙 대신 눈으로 보는 큰 바닥에서 1파·눌림·하락 추세선 돌파를 잡는다.
#     L1 : 앞뒤 PIVOT_K 봉보다 낮은 가장 최근 확정 저점(그 뒤로 안 깨짐), L0 : 그 앞의 더 낮은 저점, H0 : L0 뒤 어제까지의 최고가
#     모양: L0 가 앞 EYE_LOW_BARS 봉의 최저, H0/L0 15%↑, 되돌림 0.382~0.786, H0 이후 5봉↑, 종가가 하락 추세선을 처음 넘음
#     거래량(둘 중 하나):
#       burst : 당일 거래량 >= 눌림 구간 평균 1.5배, 저점 뒤 거래량이 늘어남(후반 평균 > 전반 평균)
#       quiet : 120일 추세가 하락이 아니면 당일 거래량은 보지 않음. 저점 뒤 거래량 증가는 어제까지로 판정
#   프리미엄 2파에는 거래량 조건을 더한다: 120일이 하락세면 최근 10일 평균 거래량이 120일 전 10일보다 많아야 한다.
#   시험(2023~2026, 15/10/10일·5칸·갭 1%): 6.2배, 최대 하락 -23%, 익절 나온 주 56%.
PIVOT_K = 2
EYE_LOW_BARS, EYE_WAVE_MIN, EYE_BURST = 120, 0.15, 1.5
_T120 = np.arange(120) - 59.5


def pivot_lows(low) -> np.ndarray:
    """앞 PIVOT_K 봉보다 낮고 뒤 PIVOT_K 봉보다 낮거나 같은 저점의 봉 번호."""
    n, k = len(low), PIVOT_K
    ok = np.zeros(n, bool)
    if n > 2 * k:
        ok[k:n - k] = True
        for d in range(1, k + 1):
            ok[k:n - k] &= (low[k:n - k] < low[k - d:n - k - d]) & (low[k:n - k] <= low[k + d:n - k + d])
    return np.flatnonzero(ok)


def trend120(close) -> float:
    """최근 120봉 로그 종가 회귀선의 기간 변화율. 음수면 하락세."""
    return float(np.exp(_T120 @ np.log(close[-120:]) / (_T120 @ _T120) * 119) - 1)


def premium_volume_ok(df: pd.DataFrame) -> bool:
    """프리미엄 2파의 거래량 조건 — 하락세가 아니거나, 최근 10일 평균 거래량 > 120일 전 첫 10일 평균."""
    c, v = df['close'].to_numpy(float), df['volume'].to_numpy(float)
    if len(c) < 120:
        return False
    return trend120(c) >= 0 or v[-10:].mean() > v[-120:-110].mean() + 1


def _volume_grows(low, vol, include_today: bool) -> bool:
    """120봉 최저점 뒤 거래량의 후반 평균 > 전반 평균(저점 뒤 6봉 이상일 때만)."""
    a = vol[-120:][int(low[-120:].argmin()) + 1:]
    if not include_today:
        a = a[:-1]
    m = len(a) // 2
    return len(a) >= 6 and a[m:].mean() > a[:m].mean() + 1


def _eye_shape(high, low, piv, k: int, i: int) -> dict | None:
    """눈 모양의 틀(L0→H0→L1, 하락 추세선). i 는 판정하는 봉이고 i 봉의 값은 쓰지 않는다. k 는 L1 로 볼 piv 의 순번."""
    if k < 1:
        return None
    e0 = int(piv[k])
    l1 = low[e0]
    lower = np.flatnonzero(low[piv[:k]] < l1)
    if low[e0 + 1:i].min(initial=np.inf) < l1 or not len(lower):
        return None
    a0 = int(piv[lower[-1]])
    b0 = a0 + 1 + int(np.argmax(high[a0 + 1:i]))
    l0, h0 = low[a0], high[b0]
    if b0 >= e0 or i - b0 < 5 or a0 < EYE_LOW_BARS or low[a0 - EYE_LOW_BARS:a0].min() < l0:
        return None
    if h0 / l0 - 1 < EYE_WAVE_MIN or not 0.382 <= (h0 - l1) / (h0 - l0) <= 0.786:
        return None
    js = np.arange(b0 + 2, i)
    slope = np.max((high[js] - h0) / (js - b0))
    return None if slope >= 0 else {'b0': b0, 'h0': h0, 'l1': l1, 'l0': l0, 'slope': slope}


def eye_ready(high, low, close) -> bool:
    """**전일까지의 봉**만 보고 오늘 눈 모양 신호가 날 수 있는 종목인지(추세선 아래에서 대기 중). 당일 시세를 새로 받을 종목을
    추리는 용도라 놓치면 안 된다 — 오늘 저가에 따라 달라지는 L1 후보는 둘 다 본다."""
    n = len(low)
    if n < MIN_BARS - 1:
        return False
    piv = pivot_lows(np.append(low, np.inf))          # 오늘 저가를 모르므로 가장 느슨하게
    last = len(piv) - 1
    for k in ([last, last - 1] if last >= 0 and piv[last] == n - PIVOT_K else [last]):
        s = _eye_shape(high, low, piv, k, n)
        if s is not None and close[-1] <= s['h0'] + s['slope'] * (n - 1 - s['b0']):
            return True
    return False


def eye_signal(df: pd.DataFrame, listed_shares, bad: bool, code: str) -> dict | None:
    """마지막 봉이 눈 모양 신호면 정보 dict(kind: burst|quiet), 아니면 None. 사전 필터는 today_signal 과 같다."""
    n = len(df)
    if n < MIN_BARS or bad or not str(code).endswith('0') or not listed_shares:
        return None
    high, low, c, v = (df[k].to_numpy(float) for k in ('high', 'low', 'close', 'volume'))
    amt20 = float(np.mean(c[-20:] * v[-20:]))
    cap = c[-1] * float(listed_shares)
    if c[-1] < MIN_PRICE or amt20 < MIN_AMOUNT or cap < MIN_CAP or low.min() <= 0:
        return None
    i, piv = n - 1, pivot_lows(low)
    s = _eye_shape(high, low, piv, int(np.searchsorted(piv, i - PIVOT_K, side='right')) - 1, i)
    if s is None or low[i] < s['l1']:
        return None
    b0, h0, l1, l0, slope = s['b0'], s['h0'], s['l1'], s['l0'], s['slope']
    retr = (h0 - l1) / (h0 - l0)
    if not (c[i] > h0 + slope * (i - b0) and c[i - 1] <= h0 + slope * (i - 1 - b0)):
        return None
    pull = v[b0 + 1:i].mean()
    if pull > 0 and v[i] / pull >= EYE_BURST and _volume_grows(low, v, True):
        kind = 'burst'
    elif trend120(c) >= 0 and _volume_grows(low, v, False):
        kind = 'quiet'
    else:
        return None
    v20 = float(v[-21:-1].mean())
    return {'kind': kind, 'vol_ratio': float(v[i] / v20) if v20 > 0 else 0.0, 'retr': float(retr), 'since_h1': int(i - b0),
            'h1': float(h0), 'to_h1': float(h0 / c[-1] - 1), 'cap': cap, 'amt20': amt20}


def buy_pool(pool: list, universe: list, min_vol_pct: float, min_breadth: float, rule: str,
             rank: str = 'VOLUME') -> tuple[list, dict]:
    """실제로 살 후보를 순위 순으로 돌려준다. pool 항목: wave2(2파 신호)·eye(눈 모양 신호)·vol_ok(프리미엄 거래량 조건).
    PREMIUM : 기존 게이트만. EYE : 게이트 통과 2파 중 vol_ok + 눈 모양(변동성·시장 폭 게이트는 걸지 않음 — 시험과 같은 정의).
    순위(rank) — 사는 조건은 같고 순서만 다르다. PREMIUM 규칙에서는 쓰지 않는다(이전 기준 그대로).
      EYE_SCORE : 두 신호를 나누지 않고 ox_score(차트 O/X 를 배운 눈 점수) 높은 순. 같거나 없으면 거래량 배수 큰 순, 점수 없는 종목은 뒤.
      VOLUME    : 이전 순서. 프리미엄 먼저, 그 안에서 거래량 배수 큰 순."""
    kept, info = gate_pool([r for r in pool if r.get('wave2', True)], universe, min_vol_pct, min_breadth)
    if rule == 'EYE':
        kept = [r for r in kept if r.get('vol_ok')]
    out = sorted(kept, key=lambda r: (-r['vol_ratio'], r['stock_code']))
    if rule == 'EYE':
        have = {r['stock_code'] for r in out}
        out += sorted([r for r in pool if r.get('eye') and r['stock_code'] not in have],
                      key=lambda r: (-r['vol_ratio'], r['stock_code']))
        if rank == 'EYE_SCORE':
            score = lambda r: -1.0 if r.get('ox_score') is None else r['ox_score']
            out.sort(key=lambda r: (-score(r), -r['vol_ratio'], r['stock_code']))
    return out, info
