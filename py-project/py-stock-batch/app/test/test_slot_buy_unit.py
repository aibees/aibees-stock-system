"""
분산매수(user_option_reco.max_slots) 단위 검증 — DB / KIS 불필요.

무엇을 검증하나
    1. max_slots NULL/1 이면 지금과 같다(보유 있으면 skip, 1위 1종목 · 매수가능수량 × ratio)
    2. N칸: 빈 칸 수만큼 위에서부터, 칸당 금액 = 평가 총자산 ÷ N, 예수금이 모자라면 예수금까지
    3. 남은 예수금이 칸당 금액의 30% 미만이면 멈춘다(자투리로 칸을 채우지 않음)
       보유 종목은 다시 사지 않는다 / 칸이 다 차면 매수 안 함 / 1주 가격 > 칸 예산이면 건너뜀
    4. 주문 거부·미체결이면 라운드 종료(다음 후보로 안 내려감)
    5. 프리마켓: 위에서부터 NXT 만, NXT 미대상을 만나면 멈춤
    6. 최우선타겟: 칸이 남으면 1순위로 사고, 칸이 다 찼으면 사지 않는다(칸 초과 예외 없음)
    7. 계좌 조회 실패면 분산 라운드는 매수하지 않는다
    8. 이상값(0·음수·문자·100)은 1 또는 상한 20

실행
    poetry run python -m app.test.test_slot_buy_unit
"""
import sys
from decimal import Decimal
from types import SimpleNamespace

from app.trade_worker.modes.reco.buy_executor import RecoBuyExecutor

PASS, FAIL = [], []


def check(name, cond, detail=''):
    (PASS if cond else FAIL).append(name)
    print(('  PASS ' if cond else '  FAIL ') + name + (f'  -- {detail}' if detail and not cond else ''))


class FakeRepo:
    def __init__(self, targets, cash, priority=None):
        self.targets, self.cash, self.priority = targets, Decimal(cash), priority
        self.cleared = 0

    def insert_worker_log(self, *a, **k): pass
    def get_holding_positions(self, uid, exclude_exclusive=False): return []
    def get_user_holdings(self, uid): return []
    def get_wallet_balance(self, uid): return self.cash
    def get_latest_buy_target_ymd(self, min_ymd=None): return '20261214'
    def get_buy_targets(self, ymd, order_spec=None): return [dict(t) for t in self.targets]
    def get_priority_target(self, uid): return self.priority
    def get_buy_rank_mode(self): return 'WAVE2'
    def get_today_loss_exit_codes(self, uid): return set()
    def close_position(self, *a, **k): pass

    def clear_priority_target(self, uid):
        self.cleared += 1
        self.priority = None
        return True


class FakeBroker:
    def __init__(self, prices, holdings, orderable_qty=None):
        self.prices, self.holdings, self.oq = prices, holdings, orderable_qty
    def prev_trading_day(self): return '20261211'
    def account_holdings(self): return self.holdings
    def current_price(self, code, nxt=False): return Decimal(str(self.prices[code]))
    def align_price(self, p): return Decimal(int(p))

    def orderable(self, code, price, ord_dvsn='01'):
        if self.oq is not None:
            return self.oq, Decimal(0)
        return int(self.repo.cash // price), self.repo.cash


def H(code, amt):
    return {'symbol': code, 'qty': Decimal(10), 'eval_amount': Decimal(amt)}


def T(code, close=1000, nxt='N', rank=1):
    return {'stock_code': code, 'stock_name': code, 'close': close, 'nxt_flag': nxt, 'composite_rank_no': rank}


def make(targets, prices, cash, holdings=(), slots=5, priority=None, fill=True, orderable_qty=None):
    cfg = SimpleNamespace(user_id=9, buy_budget_ratio=0.98, nxt_limit_slip_pct=2.0)
    meta = SimpleNamespace(reco_gap_block_pct=Decimal('0.02'), reco_buy_order=None, reco_realtime_buy=0,
                           reco_max_slots=slots)
    strategy = SimpleNamespace(user_meta=meta, halted=False)
    repo = FakeRepo(targets, cash, priority)
    broker = FakeBroker(prices, None if holdings is None else list(holdings), orderable_qty)
    broker.repo = repo
    ex = RecoBuyExecutor(cfg, broker, repo, notifier=None, strategy=strategy)
    bought = []

    def fake_place(cand, price, qty, balance, premarket, tag):
        ex._last_order_filled = fill
        bought.append((cand.code, int(qty), int(price)))
        if fill:
            repo.cash -= price * qty          # 체결 후 예수금 재동기화 흉내
        return True
    ex._place_and_settle = fake_place
    return ex, repo, bought


def test_single_unchanged():
    print('\n[1] max_slots NULL/1 = 지금 동작')
    for slots in (None, 1):
        ex, repo, bought = make([T('A'), T('B')], {'A': 1000, 'B': 1000}, 1_000_000, slots=slots,
                                orderable_qty=1000)
        ex.run()
        check(f'slots={slots}: 1위 1종목만', [b[0] for b in bought] == ['A'], bought)
        check(f'slots={slots}: 수량 = 매수가능 1000 × 0.98', bought and bought[0][1] == 980, bought)
        ex, repo, bought = make([T('A')], {'A': 1000}, 1_000_000, holdings=[H('X', 500_000)], slots=slots)
        ex.run()
        check(f'slots={slots}: 보유 있으면 매수 안 함', not bought, bought)


def test_slots_basic():
    print('\n[2] 5칸 · 빈 칸 수만큼 · 칸당 = 평가총자산/5')
    # 예수금 600만 + 보유 2종목 평가 400만 = 1,000만 → 칸당 200만, 빈 칸 3
    ex, repo, bought = make([T(k, 10_000) for k in 'ABCD'], {k: 10_000 for k in 'ABCD'}, 6_000_000,
                            holdings=[H('X', 2_000_000), H('Y', 2_000_000)])
    ex.run()
    check('빈 칸 3 → A·B·C', [b[0] for b in bought] == ['A', 'B', 'C'], bought)
    check('칸당 200만 → A·B 200주, C 는 남은 예수금 200만 × 0.98 → 196주',
          [b[1] for b in bought] == [200, 200, 196], bought)

    # 예수금이 칸당 금액보다 적으면 예수금 × 0.98 까지
    ex, repo, bought = make([T('A', 10_000), T('B', 10_000)], {'A': 10_000, 'B': 10_000}, 1_000_000,
                            holdings=[H('X', 4_000_000), H('Y', 4_000_000), H('Z', 1_000_000)])
    ex.run()
    check('예수금 100만 < 칸당 200만 → A 98주(예수금 × 0.98)', bought and bought[0] == ('A', 98, 10_000), bought)
    check('남은 2만원(칸당의 30% 미만)으로 B 를 사지 않음', [b[0] for b in bought] == ['A'], bought)


def test_held_full_expensive():
    print('\n[3] 보유 제외 · 칸 다 참 · 1주 > 칸 예산')
    ex, repo, bought = make([T('X'), T('A')], {'X': 1000, 'A': 1000}, 5_000_000, holdings=[H('X', 1_000_000)])
    ex.run()
    check('보유 X 는 건너뛰고 A', [b[0] for b in bought] == ['A'], bought)

    ex, repo, bought = make([T('A')], {'A': 1000}, 1_000_000, holdings=[H(c, 1_000_000) for c in 'VWXYZ'])
    ex.run()
    check('5칸 다 참 → 매수 안 함', not bought, bought)

    ex, repo, bought = make([T('A', 3_000_000), T('B')], {'A': 3_000_000, 'B': 1000}, 5_000_000)
    ex.run()
    check('A 1주 300만 > 칸 100만 → 건너뛰고 B', [b[0] for b in bought] == ['B'], bought)


def test_reject_stops():
    print('\n[4] 거부·미체결 → 라운드 종료')
    ex, repo, bought = make([T('A'), T('B')], {'A': 1000, 'B': 1000}, 5_000_000, fill=False)
    ex.run()
    check('A 거부 후 B 로 내려가지 않음', [b[0] for b in bought] == ['A'], bought)
    check('체결 목록 비어 있음', ex.bought_codes == [], ex.bought_codes)


def test_premarket():
    print('\n[5] 프리마켓 · NXT 미대상에서 멈춤')
    ex, repo, bought = make([T('A', nxt='Y'), T('B', nxt='Y'), T('C', nxt='N'), T('D', nxt='Y')],
                            {k: 1000 for k in 'ABCD'}, 5_000_000)
    ex.run(premarket=True)
    check('A·B 만(C 에서 멈춤, D 는 안 삼)', [b[0] for b in bought] == ['A', 'B'], bought)
    check('지정가 = 전일종가 × 1.02', bought and bought[0][2] == 1020, bought)

    ex, repo, bought = make([T('A', nxt='N'), T('B', nxt='Y')], {'A': 1000, 'B': 1000}, 5_000_000)
    ex.run(premarket=True)
    check('1위가 KRX 전용이면 프리마켓 매수 없음', not bought, bought)


def test_priority():
    print('\n[6] 최우선타겟')
    ex, repo, bought = make([T('A'), T('B'), T('P', rank=None)], {'A': 1000, 'B': 1000, 'P': 1000}, 5_000_000,
                            holdings=[H('X', 1_000_000), H('Y', 1_000_000), H('Z', 1_000_000)], priority='P')
    ex.run()
    check('빈 칸 2 → P(승격) · A', [b[0] for b in bought] == ['P', 'A'], bought)
    check('09:00 라운드 종료 → 소비', repo.cleared == 1)

    ex, repo, bought = make([T('A'), T('P')], {'A': 1000, 'P': 1000}, 1_000_000,
                            holdings=[H(c, 1_000_000) for c in 'VWXYZ'], priority='P')
    ex.run()
    check('칸 다 참 → 최우선타겟도 안 삼(칸 초과 예외 없음)', not bought, bought)


def test_holdings_fail():
    print('\n[7] 계좌 조회 실패')
    ex, repo, bought = make([T('A')], {'A': 1000}, 5_000_000, holdings=None)
    ex.run()
    check('분산 라운드는 매수 안 함', not bought, bought)


def test_bad_values():
    print('\n[8] 이상값')
    for raw, want in ((0, 1), (-3, 1), ('x', 1), (100, 20), ('5', 5)):
        ex, _, _ = make([], {}, 0, slots=raw)
        check(f'max_slots={raw!r} → {want}', ex.max_slots() == want, ex.max_slots())


if __name__ == '__main__':
    test_single_unchanged()
    test_slots_basic()
    test_held_full_expensive()
    test_reject_stops()
    test_premarket()
    test_priority()
    test_holdings_fail()
    test_bad_values()
    print(f'\n결과: PASS {len(PASS)} / FAIL {len(FAIL)}')
    sys.exit(1 if FAIL else 0)
