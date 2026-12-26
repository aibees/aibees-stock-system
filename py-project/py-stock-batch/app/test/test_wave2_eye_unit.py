"""
매수 기준 EYE(2026-12-27) 단위 검증 — DB / KIS 불필요.
    1. eye_signal: 눈 모양 + (당일 거래량 터짐 | 하락세 아님) + 저점 뒤 거래량 증가
    2. buy_pool: PREMIUM 이면 기존 게이트와 같고, EYE 면 거래량 조건을 더한 프리미엄 → 눈 모양 순서
    3. _process_chunk: 당일 거래량 하한 미달이어도 눈 모양이면 후보에 들고, 모집단·학습셋·기본 추천에는 안 든다
실행: poetry run python -m app.test.test_wave2_eye_unit
"""
import sys
from types import SimpleNamespace

import numpy as np
import pandas as pd

sys.path.insert(0, '../shared')
from stock_shared.strategy import wave2_breakout as W  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=''):
    (PASS if cond else FAIL).append(name)
    print(('  ✓ ' if cond else '  ✗ ') + name + (f'  ({detail})' if detail and not cond else ''))


def eye_bars(last_vol=400000., before=10500., late=600000.):
    """완만한 상승 뒤 L0(8,500) → H0(12,500) → L1(9,900) → 하락 추세선 돌파."""
    path = np.concatenate([np.linspace(before, 9000, 200), np.linspace(8900, 8600, 10), np.linspace(8800, 12400, 40),
                           np.linspace(12200, 10000, 15), [10300, 10500, 10400, 10700, 11700]])
    n = len(path)
    vol = np.full(n, 300000.)
    vol[-25:] = late
    vol[-1] = last_vol
    return pd.DataFrame({'datetime': pd.date_range('2025-01-01', periods=n), 'open': path, 'high': path * 1.008,
                         'low': path * 0.992, 'close': path, 'volume': vol})


def main():
    sh = 100_000_000
    print('[1] eye_signal')
    up = eye_bars(before=8700.)
    q = W.eye_signal(up, sh, False, '003380')
    check('하락세 아닌 차트는 당일 거래량이 적어도 quiet', q is not None and q['kind'] == 'quiet', q)
    b = W.eye_signal(eye_bars(last_vol=2_000_000., before=8700.), sh, False, '003380')
    check('당일 거래량 1.5배↑ 면 burst', b is not None and b['kind'] == 'burst', b)
    check('저점 뒤 거래량이 안 늘면 None', W.eye_signal(eye_bars(before=8700., late=200000., last_vol=200000.), sh, False, '003380') is None)
    broken = up.copy(); broken.loc[len(up) - 1, ['close', 'high']] = [10300., 10380.]
    check('추세선을 못 넘으면 None', W.eye_signal(broken, sh, False, '003380') is None)
    check('관리·정지 / 우선주 → None', W.eye_signal(up, sh, True, '003380') is None and W.eye_signal(up, sh, False, '003385') is None)

    print('[2] buy_pool')
    uni = [{'stock_code': f'{i:05d}0', 'vol20': i / 100, 'above20': True} for i in range(1, 101)]
    pool = [{'stock_code': 'A', 'wave2': True, 'eye': False, 'vol_ok': True, 'vol20': .90, 'vol_ratio': 2.},
            {'stock_code': 'B', 'wave2': True, 'eye': False, 'vol_ok': False, 'vol20': .95, 'vol_ratio': 9.},
            {'stock_code': 'C', 'wave2': False, 'eye': True, 'vol_ok': False, 'vol20': .10, 'vol_ratio': 5.},
            {'stock_code': 'D', 'wave2': True, 'eye': True, 'vol_ok': True, 'vol20': .20, 'vol_ratio': 7.}]
    codes = lambda *a: [r['stock_code'] for r in W.buy_pool(pool, uni, 2 / 3, .4, *a)[0]]
    check('PREMIUM = 기존 게이트', codes('PREMIUM') == ['B', 'A'], codes('PREMIUM'))
    check('EYE = 거래량 조건 프리미엄 먼저, 눈 모양은 거래량 배수 순', codes('EYE') == ['A', 'D', 'C'], codes('EYE'))
    weak = [{**u, 'above20': False} for u in uni]
    got = [r['stock_code'] for r in W.buy_pool(pool, weak, 2 / 3, .4, 'EYE')[0]]
    check('시장 폭 미달인 날: 프리미엄은 쉬고 눈 모양만', got == ['D', 'C'], got)

    print('[3] _process_chunk')
    from app.batches.jobs import StockBuyCheckJob as M
    from stock_shared.dto.userOptionMeta import UserOptionMeta
    M.time = SimpleNamespace(sleep=lambda *_: None)
    job = M.StockBuyCheckJob.__new__(M.StockBuyCheckJob)
    meta = UserOptionMeta(); meta.vol_limit = 500000
    eng = SimpleNamespace(get_daily_ohlcv=lambda *a, **k: up.copy(), get_finance_info=lambda c: {})
    stock = [{'stock_code': '003380', 'stock_name': '시험', 'listed_shares': sh}]
    res = job._process_chunk(None, eng, stock, 'KOSPI_1', meta, '', '', '20261203', 'EYE')
    check('거래량 하한 미달 눈 모양이 후보에 든다', len(res[3]) == 1 and res[3][0]['eye'] and not res[3][0]['wave2'], [len(x) for x in res])
    check('기본 추천·2단계·학습셋·모집단에는 안 든다', not (res[0] or res[1] or res[2] or res[4]), [len(x) for x in res])
    old = job._process_chunk(None, eng, stock, 'KOSPI_1', meta, '', '', '20261203', 'PREMIUM')
    check('PREMIUM 이면 이전처럼 건너뛴다', not old[3])
    top = M.StockBuyCheckJob._compute_wave2_top10(res[3], '20261203')
    check('저장할 순위 행이 만들어진다', top[0]['composite_rank_no'] == 1 and top[0]['todayStock'] and top[0]['chart_data'])
    print(f'\n통과 {len(PASS)} · 실패 {len(FAIL)}')
    sys.exit(1 if FAIL else 0)


if __name__ == '__main__':
    main()
