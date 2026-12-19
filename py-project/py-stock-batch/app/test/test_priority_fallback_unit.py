"""
최우선타겟 — 프리미엄 → 눌림목 구간종목 → 베이직 단위 검증(2026-12-20). DB / KIS 불필요.

무엇을 검증하나
    1. 프리미엄에 없는 최우선타겟을 눌림목(또는 베이직) 목록에서 가져와 1순위로 산다(WAVE2 신호 필터 예외)
    2. 그날 프리미엄 목록이 아예 없어도 최우선타겟은 산다
    3. 프리미엄에 있는 최우선타겟은 다른 목록을 찾지 않는다
    4. 어느 목록에도 없으면 예전처럼 무시(프리미엄 신호 종목 매수)
    5. 다른 목록 조회가 실패해도 라운드는 예전처럼 진행

실행
    poetry run python -m app.test.test_priority_fallback_unit
"""
import sys
from decimal import Decimal
from types import SimpleNamespace

from app.test.test_realtime_buy_unit import FakeRepo, FakeBroker, check, PASS, FAIL
from app.trade_worker.modes.reco.buy_executor import RecoBuyExecutor


class Repo(FakeRepo):
    def __init__(self, targets, fallback=None, fallback_fail=False, has_ymd=True, **kw):
        super().__init__(targets, rank_mode='WAVE2', **kw)
        self.fallback = fallback or {}
        self.fallback_fail = fallback_fail
        self.has_ymd = has_ymd
        self.fallback_calls = 0

    def get_latest_buy_target_ymd(self, min_ymd=None):
        return '20261218' if self.has_ymd else None

    def get_priority_fallback(self, code, min_ymd=None):
        self.fallback_calls += 1
        if self.fallback_fail:
            raise RuntimeError('db down')
        f = self.fallback.get(code)
        return dict(f) if f else None


def make(targets, prices, **kw):
    cfg = SimpleNamespace(user_id=9, buy_budget_ratio=0.98, nxt_limit_slip_pct=2.0)
    meta = SimpleNamespace(reco_gap_block_pct=Decimal('0.01'), reco_buy_order=None, reco_realtime_buy=0)
    repo = Repo(targets, **kw)
    ex = RecoBuyExecutor(cfg, FakeBroker(prices), repo, notifier=None,
                         strategy=SimpleNamespace(user_meta=meta, halted=False))
    bought = []
    ex._place_and_settle = lambda cand, price, qty, bal, pm, tag: bought.append((cand.code, cand.priority)) or True
    return ex, repo, bought


P = lambda code, rank: {'stock_code': code, 'stock_name': code, 'close': 1000, 'nxt_flag': 'N', 'composite_rank_no': rank}
F = lambda code, src: {'ymd': '20261218', 'stock_code': code, 'stock_name': code, 'close': 1000, 'nxt_flag': 'N',
                       'composite_rank_no': None, 'source': src}


def main():
    print('\n[1] 프리미엄 밖 최우선타겟 → 눌림목·베이직 목록에서 가져와 매수')
    ex, repo, bought = make([P('AAA', 1)], {'AAA': 1000, 'WWW': 1050}, priority='WWW', fallback={'WWW': F('WWW', 'wave2')})
    ex.run()
    check('눌림목 종목 WWW 를 1순위로 매수(갭 5% 도 최우선 예외)', bought[:1] == [('WWW', True)], bought)
    check('09:00 라운드 후 최우선타겟 소비', repo.cleared == 1)

    ex, repo, bought = make([P('AAA', 1)], {'AAA': 1000, 'BBB': 1000}, priority='BBB', fallback={'BBB': F('BBB', 'basic')})
    ex.run()
    check('베이직 종목 BBB 매수', bought[:1] == [('BBB', True)], bought)

    print('\n[2] 프리미엄 목록이 없는 날')
    ex, repo, bought = make([], {'WWW': 1000}, priority='WWW', fallback={'WWW': F('WWW', 'wave2')}, has_ymd=False)
    ex.run()
    check('프리미엄 없어도 최우선타겟 WWW 매수', bought[:1] == [('WWW', True)], bought)

    ex, repo, bought = make([], {}, has_ymd=False)
    ex.run()
    check('최우선타겟도 없으면 매수 없음', bought == [], bought)

    print('\n[3] 프리미엄에 있는 최우선타겟')
    ex, repo, bought = make([P('AAA', 1), P('CCC', 2)], {'AAA': 1000, 'CCC': 1000}, priority='CCC')
    ex.run()
    check('CCC 1순위 매수', bought[:1] == [('CCC', True)], bought)
    check('다른 목록 조회 안 함', repo.fallback_calls == 0, repo.fallback_calls)

    print('\n[4] 어느 목록에도 없는 최우선타겟')
    ex, repo, bought = make([P('AAA', 1)], {'AAA': 1000}, priority='ZZZ')
    ex.run()
    check('무시하고 프리미엄 신호 AAA 매수(최우선 아님)', bought[:1] == [('AAA', False)], bought)

    print('\n[5] 다른 목록 조회 실패')
    ex, repo, bought = make([P('AAA', 1)], {'AAA': 1000}, priority='WWW', fallback_fail=True)
    ex.run()
    check('조회 실패해도 프리미엄 AAA 매수', bought[:1] == [('AAA', False)], bought)

    print(f'\n결과: PASS {len(PASS)} / FAIL {len(FAIL)}')
    sys.exit(1 if FAIL else 0)


if __name__ == '__main__':
    main()
