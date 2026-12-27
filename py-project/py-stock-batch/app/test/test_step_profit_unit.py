"""
계단식 익절(user_option_reco.trail_step_*) 단위 검증 — DB / KIS 불필요.

무엇을 검증하나
    1. 꺼져 있으면(NULL/0) 매도선·익절선이 지금과 같다
    2. 계단 매도선: +10% → +10%, +15% → +15% … 경계값·부동소수 오차
    3. on_price: 막 도달한 틱에는 안 팔고, 되밀리면 팔고, +50% 는 즉시 판다. 손절은 그대로
    4. 계단이 오른 순간 DB 저장, 재시작(DB 값만으로 복원) 뒤에도 되밀림 매도
    5. 끈 뒤 DB 에 남은 옛 매도선으로 팔지 않는다
    6. 매수 당일 봉의 고가를 '도달'로 오인하지 않는다

실행
    poetry run python -m app.test.test_step_profit_unit
"""
import sys
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

from app.trade_worker.modes.reco.sell_executor import RecoSellExecutor
from app.trade_worker.position_strategy import SellStrategy
from stock_shared.dto.userOptionMeta import UserOptionMeta
from stock_shared.strategy.reco import RecoStrategy

PASS, FAIL = [], []


def check(name, cond, detail=''):
    (PASS if cond else FAIL).append(name)
    print(('  PASS ' if cond else '  FAIL ') + name + (f'  -- {detail}' if detail != '' and not cond else ''))


def strat(step=1, **kw):
    m = UserOptionMeta()
    m.reco_stop_loss_pct, m.reco_take_profit_pct, m.reco_use_trailing = 0.10, 0.15, 0
    m.reco_max_hold_bars, m.reco_max_hold_bars_hard, m.reco_time_stop_extend = 10, 10, 0
    m.reco_trail_step_use = step
    for k, v in kw.items():
        setattr(m, 'reco_' + k, v)
    s = RecoStrategy()
    s.configure(m)
    return s, m


def sell_strategy(s, m, rows=None):
    x = SellStrategy.__new__(SellStrategy)
    x.strategy, x.user_meta = s, m
    x._indicators = lambda code: rows
    return x


class Repo:
    def __init__(self):
        self.saved = []

    def update_position_state(self, uid, code, state):
        self.saved.append(dict(state))

    def __getattr__(self, name):      # 로그 적재 등은 무시
        return lambda *a, **k: None


def executor(s, m, entry=10000, **pos):
    ex = RecoSellExecutor(SimpleNamespace(user_id=1, krx_aftermarket_enabled=True), None, Repo(), None, sell_strategy(s, m))
    p = {'stock_code': 'T', 'entry_price': entry, 'peak_high': entry, 'trail_line': None, 'nxt_flag': 'N', **pos}
    p.update({k: v for k, v in ex.strategy.recalc_lines(p).items() if k not in pos})
    ex.positions = {'T': p}
    ex._session = lambda pos: SimpleNamespace(tradable=True, name='테스트')
    ex.sold = []
    ex._do_sell = lambda sym, pos, price, reason, sess, manual=None: ex.sold.append((float(price), reason))
    return ex


def feed(ex, *prices):
    for p in prices:
        if not ex.sold:
            ex.on_price('T', Decimal(str(p)))
    return ex.sold[0] if ex.sold else None


def main():
    print('\n[1] 꺼짐 = 지금 동작')
    for v in (None, 0):
        s, m = strat(v)
        check(f'step={v}: 익절 15%·트레일 꺼짐', s.take_profit_pct == 0.15 and not s.use_trailing)
        check(f'step={v}: 14% 갔다 밀려도 보유', feed(executor(s, m), 11400, 10900, 10100) is None)
        check(f'step={v}: 15% 익절', feed(executor(s, m), 11500) == (11500.0, 'SELL_PROFIT'))

    print('\n[2] 계단 매도선')
    s, m = strat()
    for gain, want in ((.10, 11000), (.149, 11000), (.15, 11500), (.1999, 11500), (.20, 12000), (.45, 14500), (.499, 14500)):
        line, src = s._trail_line_of(10000, 10000 * (1 + gain), 300)
        check(f'고점 +{gain * 100:g}% → {want}', round(line, 2) == want and src == 'step', line)
    bad = [(e, n) for e in range(1000, 60000, 37) for n in range(2, 10)
           if abs(s._trail_line_of(e, e * (100 + 5 * n) / 100, 0)[0] - e * (100 + 5 * n) / 100) > 1e-6
           or (e * (100 + 5 * n) / 100 - e) / e < s.trail_activate_pct]
    check('여러 가격에서 정확히 계단에 닿으면 그 계단', not bad, bad[:3])
    s2, _ = strat(trail_step_start_pct=.5, trail_step_max_pct=.3)
    check('잘못된 값은 기본 10/5/50', (s2.trail_step_start_pct, s2.trail_step_pct, s2.take_profit_pct) == (.10, .05, .50))

    print('\n[3] 실시간 매도')
    check('9.9% 는 도달 아님', feed(executor(s, m), 10990, 10500) is None)
    check('막 도달한 틱에는 안 판다', feed(executor(s, m), 11000, 11000) is None)
    check('10% 도달 뒤 10% 로 되밀림', feed(executor(s, m), 11200, 11010, 11000) == (11000.0, 'SELL_TRAIL'))
    check('15% 도달 뒤 15% 로 되밀림', feed(executor(s, m), 11600, 11500) == (11500.0, 'SELL_TRAIL'))
    check('15% 를 넘으면 지금처럼 바로 팔지 않는다', feed(executor(s, m), 11600, 11900) is None)
    check('50% 는 즉시 매도', feed(executor(s, m), 14900, 15000) == (15000.0, 'SELL_PROFIT'))
    check('손절 -10% 는 그대로', feed(executor(s, m), 9500, 9000) == (9000.0, 'SELL_STOP_LOSS'))
    check('갭하락은 그 가격에 매도', feed(executor(s, m), 11200, 10700) == (10700.0, 'SELL_TRAIL'))

    print('\n[4] 저장과 재시작')
    ex = executor(s, m)
    feed(ex, 11100, 11200, 11300, 11600, 11700)
    lines = [x['trail_line'] for x in ex.repo.saved]
    check('계단이 오를 때만 저장', lines == [11000, 11500], lines)
    ex2 = executor(s, m, peak_high=Decimal('11600'), trail_line=Decimal('11500'))
    check('재시작 뒤에도 15% 에서 매도', feed(ex2, 11550, 11490) == (11490.0, 'SELL_TRAIL'))

    print('\n[5] 끈 뒤 남은 매도선')
    off, mo = strat(0)
    check('끄면 옛 trail_line 무시', feed(executor(off, mo, trail_line=11000), 10800) is None)
    check('라인 재계산은 None', sell_strategy(off, mo).recalc_lines({'entry_price': 10000, 'peak_high': 11600})['trail_line'] is None)

    print('\n[6] 개장 평가')
    d0, d1 = date.today() - timedelta(days=1), date.today()
    row = lambda d, h, c: {'datetime': f'{d} 00:00:00', 'open': c, 'high': h, 'low': c, 'close': c, 'volume': 1, 'atr': 300, 'ema20': 1}
    pos = {'stock_code': 'T', 'entry_price': 10000, 'peak_high': 10000, 'entry_atr': 300, 'bars_held': 0, 'bars_since_peak': 0}
    rows = [row(d0, 11300, 10100), row(d1, 10150, 10100)]
    r, st = sell_strategy(s, m, rows).evaluate({**pos, 'entry_ymd': d0.strftime('%Y%m%d')})
    check('매수 당일의 매수 전 고가는 무시', st['trail_line'] is None and r['action_type'] == 'HOLD', st)
    r, st = sell_strategy(s, m, rows).evaluate({**pos, 'entry_ymd': (d0 - timedelta(days=3)).strftime('%Y%m%d')})
    check('매수 다음 날 이후 봉은 놓친 고점을 복구', st['trail_line'] == 11000 and r['action_type'] == 'SELL_TRAIL', st)
    r, st = sell_strategy(s, m, rows).evaluate({**pos, 'bars_held': 9, 'entry_ymd': d0.strftime('%Y%m%d')})
    check('보유 기간 만료는 그대로', r['action_type'] == 'SELL_TIME', r['action_type'])

    print(f'\n결과: PASS {len(PASS)} / FAIL {len(FAIL)}')
    if FAIL:
        print('실패:', FAIL)
        sys.exit(1)


if __name__ == '__main__':
    main()
