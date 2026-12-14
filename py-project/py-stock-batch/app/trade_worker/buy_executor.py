"""
매수 엔진 **공통 뼈대** — 모드별 구현은 modes/mode_N/buy_executorN.py 가 상속한다.

모드마다 다른 것은 단 하나, **무엇을 살지 고르는 것**뿐이다.
그 뒤의 시세 조회 · 수량 산정 · 주문 · 체결 추적 · 포지션 반영은 전부 동일하므로
여기에 한 번만 둔다. 모드별로 복사하면 체결 추적(register_watch/arm_watch) 같은
민감한 로직이 4벌로 갈라진다.

  BaseBuyExecutor.run()          ← 템플릿. 손대지 말 것.
    ├ allow_buy()                ← 훅: 1포지션 원칙(계좌 0종목일 때만 매수) · N칸이면 보유 < N
    ├ max_slots()                ← 훅: 동시 보유 최대 종목 수(기본 1 = 1포지션)
    ├ pick_candidates(premarket) ← 훅: **유일한 필수 구현**
    ├ budget_ratio()             ← 훅: 예수금 투입 비율
    ├ supports_premarket()       ← 훅: NXT 프리마켓 라운드 참여 여부
    └ supports_realtime()        ← 훅: 장중 실시간 매수 라운드 참여 여부

체결 흐름 (broker 2단 구조):
  주문 → register_watch(armed=False) → wait_fill(동기 창) → 포지션 반영
       → arm_watch(기준선 확정) → 이후 잔량 체결은 _on_late_fill 로 콜백
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass
from decimal import Decimal
from typing import Optional

from app.trade_worker.broker import Broker
from app.trade_worker.config import WorkerConfig
from app.trade_worker.repository import Repository
from app.trade_worker.wallet_sync import reconcile_wallet
from app.trade_worker.worklog import WorkerLogger


@dataclass
class BuyCandidate:
    """모드가 고른 매수 후보 1건. 공통 루프는 이 형태만 안다.

    모드별 원본 행(trade_buy_target_stock / user_option_mN ...)의 스키마가
    공통 코드로 새지 않게 하는 경계다.
    """
    code: str
    name: str = ""
    nxt: bool = False                       # NXT 대상 → 통합(UN/SOR), 아니면 KRX(J/KRX)
    ref_close: Optional[Decimal] = None     # 프리마켓 지정가 산출용 전일종가
    limit_price: Optional[Decimal] = None   # 지정가를 모드가 직접 정하는 경우
    priority: bool = False                  # 사용자가 직접 지정한 후보(필터 완화 대상)
    log_note: str = ""                      # trade_log.note 에 남길 모드별 부가정보
    notify_note: str = ""                   # 체결 알림에 남길 모드별 부가정보


class BaseBuyExecutor(ABC):
    def __init__(self, cfg: WorkerConfig, broker: Broker, repo: Repository,
                 notifier=None, strategy=None):
        self.cfg = cfg
        self.broker = broker
        self.repo = repo
        self.notifier = notifier
        self.strategy = strategy          # SellStrategy (초기 라인 계산용)
        # 모든 로그는 trade_worker_log DB 테이블에 시간순 적재
        self.wlog = WorkerLogger(repo, cfg.user_id, "buy")
        # 이번 라운드 상태 — run() 이 라운드 시작 때 세팅한다(pick_candidates 등 훅이 참조).
        self.realtime = False                   # 장중 실시간 매수 라운드인지
        self.last_bought_code: Optional[str] = None   # 이번 라운드에 마지막으로 체결된 종목(없으면 None)
        self.bought_codes: list[str] = []             # 이번 라운드에 체결된 종목 전부(분산매수면 여러 개)
        # allow_buy 가 계좌 조회로 채운다 — 분산매수의 빈 칸 수·칸당 금액 계산에 쓴다.
        self._held_codes: set = set()                 # 계좌 실보유 종목코드
        self._held_eval = Decimal(0)                  # 계좌 실보유 평가금액 합(evlu_amt)
        self._last_order_filled = False               # 직전 _place_and_settle 이 체결로 끝났는지

    # ── 모드별 훅 ────────────────────────────────────────────────────
    @abstractmethod
    def pick_candidates(self, premarket: bool) -> list[BuyCandidate]:
        """이번 라운드에 살 후보를 순서대로 반환. 빈 리스트면 매수하지 않는다.

        앞에서부터 시도하고 **첫 체결에서 멈춘다**(1포지션). 여러 종목을 동시에
        보유해야 하는 모드는 allow_buy()/run() 를 함께 재정의할 것.
        """

    #: 분산매수에서 칸 예산이 칸당 금액의 이 비율 미만이면 사지 않는다(예수금 자투리로 칸을 채우지 않음).
    SLOT_MIN_FILL = Decimal("0.3")

    def max_slots(self) -> int:
        """동시 보유 최대 종목 수(분산매수 칸 수). 기본 1 = 1포지션(지금 동작 그대로).

        2 이상이면 run() 이 _run_slots 로 빈 칸 수만큼 사고, allow_buy 는 "보유 < N" 일 때 연다.
        """
        return 1

    def allow_buy(self) -> bool:
        """1포지션 원칙 — **계좌에 보유 종목이 1개라도 있으면** 신규 매수를 막는다.

        2026-10-23 개정: 예전엔 trade_worker_position 중 exclusive_flag<>'Y' 만 셌다.
        그래서 사용자가 HTS/MTS 로 임의 매수한 종목(wallet_sync 가 exclusive_flag='Y'
        로 흡수)은 카운트에서 빠져, 임의 보유분이 있어도 09:00 자동매수가 돌았다.
        이제는 계좌 실보유(KIS 잔고)가 0종목일 때만 산다. 매수 주체(worker/수기)는 묻지 않는다.

        계좌 교차검증 (2026-10-01): 판정 전에 계좌 실보유와 대조해, 계좌에 없는 좀비
        HOLDING(사용자 타채널 전량매도) 은 여기서 외부청산으로 닫는다.
          · 잔고 조회 실패(None)면 아무것도 닫지 않고, DB(worker 포지션 + 직전 폴링의
            user_holdings 스냅샷)에 보유가 하나라도 있으면 **보수적으로 막는다**.
            조회가 안 되는 상태에서 닫으면 실제 보유분을 무방비로 두고 2중 매수까지 난다.
          · 조회가 성공했으면 부팅 대조(main._reconcile_positions)와 같은 기준으로
            1회 관측만으로 닫는다(개장/프리마켓 직전의 신선한 조회라 신뢰도가 높다).
            장중 폴링은 더 보수적으로 연속 N회를 요구한다(wallet_sync 참고).
        """
        uid = self.cfg.user_id
        n = self.max_slots()
        self._held_codes, self._held_eval = set(), Decimal(0)
        positions = self.repo.get_holding_positions(uid)
        try:
            holdings = self.broker.account_holdings()
        except Exception as e:  # noqa: BLE001
            self.wlog.warn("[매수] 계좌 보유 조회 실패 → DB 기준으로 판정: %s", e)
            holdings = None

        if holdings is None:
            if n > 1:
                # 분산매수는 칸당 금액을 평가 총자산으로 정한다 — 계좌를 못 읽으면 금액도 빈 칸 수도 알 수 없다.
                self.wlog.info("[매수] 계좌 조회 실패 → 빈 칸·칸당 금액을 정할 수 없어 매수 skip (분산 %d칸)", n)
                return False
            held = sorted({p["stock_code"] for p in positions}
                          | {h["stock_code"] for h in self.repo.get_user_holdings(uid)})
            if held:
                self.wlog.info("[매수] 계좌 조회 실패 · DB 상 보유 종목 존재 → 매수 skip (1포지션): %s",
                               ", ".join(held))
                return False
            return True

        live = [h for h in holdings
                if h.get("symbol") and Decimal(str(h.get("qty") or 0)) > 0]
        held = {h.get("symbol") for h in live}
        self._drop_vanished(positions, held)
        self._held_codes = held
        self._held_eval = sum((Decimal(str(h.get("eval_amount") or 0)) for h in live), Decimal(0))
        if n <= 1:
            if held:
                self.wlog.info("[매수] 계좌 보유 종목 존재(임의매수 포함) → 매수 skip (1포지션): %s",
                               ", ".join(sorted(held)))
                return False
            return True
        if len(held) >= n:
            self.wlog.info("[매수] 분산 %d칸이 모두 참(보유 %d종목, 임의매수 포함) → 매수 skip: %s",
                           n, len(held), ", ".join(sorted(held)))
            return False
        return True

    def _last_price_or_none(self, code: str) -> Optional[Decimal]:
        """외부청산 추정 청산가. 시세 조회가 실패하면 None(= pnl 을 NULL 로 남김).

        여기서 0 을 반환하면 "0원에 팔았다" 로 기록돼 손익이 전액 손실로 잡힌다.
        모르는 값은 0 이 아니라 NULL 이어야 한다.
        """
        try:
            px = self.broker.current_price(code)
            return px if px and px > 0 else None
        except Exception as e:  # noqa: BLE001
            self.wlog.warn("[매수] %s 외부청산 추정가 조회 실패 → pnl 미기록: %s", code, e)
            return None

    def _drop_vanished(self, positions: list[dict], held: set) -> None:
        """positions 중 계좌 실보유(held)에 없는 포지션을 외부청산 종료한다."""
        for p in positions:
            code = p.get("stock_code")
            if code in held:
                continue
            try:
                # 청산가는 알 수 없다(사용자가 타채널에서 이미 팔았다). 탐지 시점의
                # 현재가를 추정치로 남긴다 — 조회 실패면 None 으로 둬 pnl 을 NULL 로
                # 남기고, 0 을 넣어 "0원에 전량 손실" 로 왜곡되는 것을 피한다.
                # 수량은 None → 포지션에 기록된 보유수량을 그대로 쓴다(전량 청산).
                self.repo.close_position(self.cfg.user_id, code,
                                         self._last_price_or_none(code), None,
                                         "EXTERNAL_CLOSED")
            except Exception as e:  # noqa: BLE001
                self.wlog.warn("[매수] %s 좀비 포지션 종료 실패: %s", code, e)
                continue
            self.wlog.warn("[매수] %s 계좌 실보유 없음 → 좀비 포지션 종료(EXTERNAL_CLOSED) "
                           "· 타채널 수기매도 추정", code)

    def budget_ratio(self) -> Decimal:
        """예수금 대비 투입 비율. 기본은 env(BUY_BUDGET_RATIO)."""
        return Decimal(str(self.cfg.buy_budget_ratio))

    def supports_premarket(self) -> bool:
        """NXT 프리마켓(08:00) 선매수 라운드에 참여하는 모드인지."""
        return False

    def supports_realtime(self) -> bool:
        """정규장 중 "계좌 0종목" 실시간 매수 라운드(main._maybe_realtime_buy)에 참여하는 모드인지."""
        return False

    # ── 템플릿 ───────────────────────────────────────────────────────
    def run(self, premarket: bool = False, realtime: bool = False):
        """premarket=False: 정규장 · 시장가 / True: NXT 프리마켓 · 지정가.
        realtime=True: 정규장 장중 실시간 라운드(시장가). 09:00 라운드와 같은 흐름이고
        후보 선정만 모드가 self.realtime 을 보고 달리한다(RecoBuyExecutor 참고)."""
        uid = self.cfg.user_id
        tag = "NXT프리마켓" if premarket else ("실시간" if realtime else "정규장")
        self.realtime = realtime
        self.last_bought_code = None
        self.bought_codes = []

        # 매매정지(HALT): 라운드 자체를 열지 않는다. try/finally(_finalize_round) **앞**에서 빠져야
        # 최우선타겟 1회성 소비 같은 라운드 종료 처리도 일어나지 않는다(매수를 안 했으니 소비도 없다).
        if self.strategy is not None and getattr(self.strategy, "halted", False):
            self.wlog.info("[매수] 매매정지(HALT) → %s 라운드 skip", tag)
            return

        self.wlog.info("[매수] 시작 user_id=%s (%s)", uid, tag)

        # try/finally 로 감싸 아래 어느 지점에서 return 하든(매수 skip/실패/성공 무관)
        # _finalize_round 가 정확히 한 번 불리게 한다 — 최우선타겟 1회성 소비(mode 1)처럼
        # "이번 라운드가 끝났다"는 사실 자체에 반응해야 하는 모드별 뒷정리용 훅이다.
        try:
            if premarket and not self.supports_premarket():
                self.wlog.info("[매수] %s 는 프리마켓 라운드를 쓰지 않음 → skip", type(self).__name__)
                return
            if realtime and not self.supports_realtime():
                self.wlog.info("[매수] %s 는 실시간 라운드를 쓰지 않음 → skip", type(self).__name__)
                return

            # 1) 매수 가능 여부(모드별 포지션 정책)
            if not self.allow_buy():
                return

            # 2) 현금 확인
            balance = self.repo.get_wallet_balance(uid)
            if balance <= 0:
                self.wlog.info("[매수] 잔고 %s → 매수 불가", balance)
                return

            # 3) 후보 선정 (모드별)
            candidates = self.pick_candidates(premarket)
            if not candidates:
                self.wlog.info("[매수] 후보 없음")
                return

            # 4-N) 분산매수: 빈 칸 수만큼 위에서부터
            n = self.max_slots()
            if n > 1:
                self._run_slots(candidates, balance, premarket, tag, n)
                return

            # 4) 시세 조회 가능한 첫 종목에 매수
            ratio = self.budget_ratio()
            budget = Decimal(balance) * ratio
            for cand in candidates:
                price = self._resolve_price(cand, premarket)
                if price is None:
                    continue
                if price <= 0:
                    continue

                qty = self._resolve_qty(cand, price, budget, ratio, premarket)
                if qty < 1:
                    continue

                if self._place_and_settle(cand, price, qty, balance, premarket, tag):
                    self.last_bought_code = cand.code   # 원래 동작 그대로(거부여도 채운다)
                    if self._last_order_filled:
                        self.bought_codes.append(cand.code)
                    return   # 체결 완료 → 이번 라운드 종료

            self.wlog.info("[매수] 체결 가능한 후보 없음 (후보=%d)", len(candidates))
        finally:
            self._finalize_round(premarket)

    def _run_slots(self, candidates: list, balance, premarket: bool, tag: str, n: int):
        """분산매수(N칸) 루프. allow_buy 가 채운 계좌 보유(_held_codes·_held_eval)를 쓴다.

        · 빈 칸 = N − 계좌 보유 종목 수. 체결될 때마다 하나씩 채운다.
        · 칸당 금액 = 라운드 시작 때의 평가 총자산(예수금 + 보유 평가금액) ÷ N.
          후보마다 min(남은 예수금 × budget_ratio, 칸당 금액) 으로 산다 — 백테스트(bt_wave2_slot_exit)와 같은 정의.
        · 이미 보유 중인 종목은 다시 사지 않는다(같은 종목 2칸 금지).
        · 주문이 나갔는데 거부·미체결이면 라운드를 끝낸다(1포지션 루프와 같은 원칙 — 같은 라운드 이중 주문 방지).
        · 칸당 금액이 1주 가격보다 작으면 그 후보는 건너뛴다. 남은 칸은 현금으로 둔다(하위·비신호 종목으로 채우지 않음).
        · 남은 예수금이 칸당 금액의 SLOT_MIN_FILL(30%) 미만이면 거기서 멈춘다(자투리로 칸을 채우지 않음).
        """
        uid = self.cfg.user_id
        free = n - len(self._held_codes)
        cash = Decimal(balance)
        equity = cash + self._held_eval
        slot_amt = equity / n
        ratio = self.budget_ratio()
        self.wlog.info("[매수] 분산 %d칸 · 보유 %d · 빈 칸 %d · 평가총자산=%s(예수금 %s + 보유평가 %s) · 칸당=%s",
                       n, len(self._held_codes), free, int(equity), int(cash), int(self._held_eval), int(slot_amt))
        for cand in candidates:
            if len(self.bought_codes) >= free:
                break
            if cand.code in self._held_codes or cand.code in self.bought_codes:
                self.wlog.info("[매수] %s 이미 보유 → 다음 후보", cand.code)
                continue
            budget = min(cash * ratio, slot_amt)
            if budget < slot_amt * self.SLOT_MIN_FILL:
                # 예수금 자투리로 1~2주만 사서 칸을 차지하지 않게 한다. 남은 칸은 현금으로 둔다.
                self.wlog.info("[매수] 남은 예수금 %s 가 칸당 금액의 %d%% 미만 → 분산 라운드 종료",
                               int(cash), int(self.SLOT_MIN_FILL * 100))
                break
            price = self._resolve_price(cand, premarket)
            if price is None or price <= 0:
                continue
            if budget < price:
                self.wlog.info("[매수] %s 칸 예산 %s < 1주 %s → 다음 후보", cand.code, int(budget), price)
                continue
            qty = self._resolve_slot_qty(cand, price, budget, premarket)
            if qty < 1:
                continue
            self._place_and_settle(cand, price, qty, cash, premarket, tag)
            if not self._last_order_filled:
                return   # 주문은 나갔다 — 거부·미체결이면 이번 라운드 종료
            self.last_bought_code = cand.code
            self.bought_codes.append(cand.code)
            cash = Decimal(self.repo.get_wallet_balance(uid))   # 체결 직후 재동기화된 예수금
            if cash <= 0:
                break
        self.wlog.info("[매수] 분산 라운드 종료 · 체결 %d종목%s · 남은 빈 칸 %d",
                       len(self.bought_codes),
                       f"({', '.join(self.bought_codes)})" if self.bought_codes else "",
                       free - len(self.bought_codes))

    def _resolve_slot_qty(self, cand: BuyCandidate, price: Decimal, budget: Decimal,
                          premarket: bool) -> int:
        """분산매수 수량 = min(칸 예산 // 가격, 매수가능수량). 매수가능조회가 실패하면 칸 예산 기준."""
        qty = int(budget // price)
        max_qty, cash = self.broker.orderable(cand.code, price,
                                              ord_dvsn="00" if premarket else "01")
        if max_qty is not None:
            qty = min(qty, int(max_qty))
        self.wlog.info("[매수] %s 칸 예산=%s 가격=%s 매수가능=%s(현금 %s) → 수량=%s",
                       cand.code, int(budget), price, max_qty, cash, qty)
        if qty < 1:
            self.wlog.info("[매수] %s 매수 가능 수량 0 → 다음 후보", cand.code)
        return qty

    def _finalize_round(self, premarket: bool):
        """라운드 종료 후 훅(기본 no-op). run() 이 어느 지점에서 끝나든(성공/스킵/거부
        무관) 정확히 한 번 불린다. 모드별 1회성 상태 정리(예: RecoBuyExecutor 의
        최우선타겟 소비)에 재정의해서 쓴다."""
        pass

    # ── 공통 단계 ────────────────────────────────────────────────────
    def _resolve_price(self, cand: BuyCandidate, premarket: bool) -> Optional[Decimal]:
        """주문 기준가. None 이면 이 후보를 건너뛴다."""
        if cand.limit_price is not None:
            return Decimal(str(cand.limit_price))

        if premarket:
            # 프리마켓 지정가 = 전일 종가 × (1+slip%) → 호가단위 내림.
            # 현재가(UN) 조회는 프리마켓 초반 체결 전이면 비어 있을 수 있어 쓰지 않는다.
            close = cand.ref_close
            if not close or Decimal(str(close)) <= 0:
                self.wlog.warn("[매수] %s 전일종가 없음 → 프리마켓 skip", cand.code)
                return None
            price = self.broker.align_price(
                Decimal(str(close)) * (1 + Decimal(str(self.cfg.nxt_limit_slip_pct)) / 100))
            self.wlog.info("[매수] %s 프리마켓 지정가=%s (전일종가=%s +%s%%)",
                           cand.code, price, close, self.cfg.nxt_limit_slip_pct)
            return price

        try:
            return self.broker.current_price(cand.code, nxt=cand.nxt)
        except Exception as e:  # noqa: BLE001
            self.wlog.warn("[매수] %s 시세 조회 실패: %s → 다음 후보", cand.code, e)
            return None

    def _resolve_qty(self, cand: BuyCandidate, price: Decimal, budget: Decimal,
                     ratio: Decimal, premarket: bool) -> int:
        """수량 산정: 매수가능조회 우선, 실패 시 예수금//price fallback.
        프리마켓은 실제로 낼 지정가(ORD_DVSN=00) 기준으로 조회해야 수량이 맞는다."""
        max_qty, cash = self.broker.orderable(cand.code, price,
                                              ord_dvsn="00" if premarket else "01")
        if max_qty is not None:
            qty = int(int(max_qty) * ratio)
            self.wlog.info("[매수] %s 매수가능: 최대수량=%s 주문가능현금=%s → 수량=%s",
                           cand.code, max_qty, cash, qty)
        else:
            qty = int(budget // price)
            self.wlog.info("[매수] %s 매수가능조회 불가 → 예산기준 수량=%s", cand.code, qty)
        if qty < 1:
            self.wlog.info("[매수] %s 매수 가능 수량 0 (price=%s) → 다음 후보", cand.code, price)
        return qty

    def _place_and_settle(self, cand: BuyCandidate, price: Decimal, qty: int,
                          balance, premarket: bool, tag: str) -> bool:
        """주문 → 체결 확인 → 포지션/잔고 반영.

        반환: **이번 라운드를 종료할지** 여부.
          주문이 한 번 나갔으면 체결이든 거부든 True 다 — 거부됐다고 다음 후보로
          내려가면 같은 라운드에서 주문이 두 번 나갈 수 있다(원본 run() 의 `return` 과 동일).
          후보를 건너뛰는 것은 **주문을 내기 전**(시세 없음/수량 0)에만 허용한다.
        """
        uid = self.cfg.user_id
        code, name = cand.code, cand.name
        self._last_order_filled = False

        if premarket:
            order = self.broker.buy_limit_nxt(code, Decimal(qty), price)
        else:
            order = self.broker.buy_market(code, Decimal(qty), price, nxt=cand.nxt)

        # 주문 즉시 추적 등록. 아직 armed=False 라 콜백은 나가지 않는다 —
        # 아래 wait_fill 동기 처리와 이중 계상되지 않게 하기 위함(broker.OrderWatch 참조).
        self.broker.register_watch(order, self._on_late_fill)
        res = self.broker.wait_fill(order)

        # 미체결(PENDING)이면 즉시 취소하지 않고 설정 횟수만큼 추가 대기하며 재확인.
        # wait_fill 은 재호출해도 누적 체결(_fills)을 이어서 보므로 부분→전량 체결도 반영됨.
        retries = self.cfg.buy_fill_wait_retries
        while res.status == "PENDING" and retries > 0:
            self.wlog.info("[매수] %s 미체결 → 추가 체결대기 재확인 (남은 %d회, %ss)",
                           code, retries, self.cfg.buy_fill_wait_sec)
            res = self.broker.wait_fill(res, timeout=self.cfg.buy_fill_wait_sec)
            retries -= 1

        # 체결 실패/미체결이면 포지션·잔고 반영 안 함 (유령 포지션 방지)
        if res.status == "REJECTED" or res.filled_qty <= 0:
            # 최종적으로도 미체결이면 취소 시도(유령 체결 방지) 후 중단
            if res.status == "PENDING":
                self.broker.cancel(res)
            self.broker.unregister_watch(res.order_no)
            self.wlog.warn("[매수] %s 미체결/거부 status=%s reason=%s → 중단",
                           code, res.status, res.reason)
            return True   # 주문은 나갔다 — 다음 후보로 넘어가지 않는다

        self._last_order_filled = True
        fill_px = res.avg_price or price
        filled_amount = fill_px * res.filled_qty
        computed_balance = Decimal(balance) - filled_amount

        # 체결 반영 (부분체결이면 체결수량만) → trade_worker_position 에 HOLDING 신규
        self.repo.open_position(uid, code, name, fill_px, res.filled_qty)
        self._apply_initial_lines(code, fill_px)

        # 체결 직후 실제 예수금으로 재동기화(실패 시 계산값 사용)
        final_balance = reconcile_wallet(self.broker, self.repo, uid,
                                         computed=computed_balance,
                                         sync=self.cfg.sync_wallet_on_trade, tag="매수")
        self.repo.insert_trade_log(uid, code, "BUY", fill_px, res.filled_qty, final_balance,
                                   note=f"{cand.log_note} {res.status}".strip())
        self.wlog.info("[매수] 완료 %s(%s) 매수수량=%s @~%s 잔고=%s (%s)",
                       name, code, res.filled_qty, fill_px, final_balance, res.status)
        if self.notifier:
            self.notifier.trade("BUY", name, code, res.filled_qty, fill_px, final_balance,
                                note=f"{tag} {cand.notify_note} · {res.status}".strip())

        # 동기 처리 완료 → 추적 개시. 여기서부터 도착하는 체결분만 _on_late_fill 로 온다.
        # 전량 체결이면 arm_watch 가 False 를 돌려주고 추적은 즉시 끝난다.
        if self.broker.arm_watch(res):
            self.wlog.info("[매수] %s 잔량 %s주 체결 대기(이벤트 추적)",
                           code, res.qty - res.filled_qty)
        return True

    def _apply_initial_lines(self, code: str, fill_px: Decimal):
        """초기 손절/익절 라인 즉시 세팅(진입일에도 매도판정 대상)."""
        if not self.strategy:
            return
        try:
            lines = self.strategy.initial_lines(code, float(fill_px))
            self.repo.update_position_state(self.cfg.user_id, code, lines)
            self.wlog.info("[매수] %s 초기라인 stop=%s target=%s atr=%s",
                           code, lines.get("stop_price"), lines.get("target_price"),
                           lines.get("entry_atr"))
        except Exception as e:  # noqa: BLE001
            self.wlog.warn("[매수] %s 초기 라인 계산 실패: %s", code, e)

    # ── 동기 창 밖 체결(잔량) 반영 ───────────────────────────────────
    def _on_late_fill(self, ev):
        """지정가·부분체결로 남아있던 매수 잔량이 뒤늦게 체결됐을 때 소켓 스레드에서 호출된다.

        ev.delta_qty 만 반영한다(ev.filled_qty 는 누적이라 그대로 쓰면 이중 계상).
        전환 전에는 이 경로가 없어서 잔량 체결이 다음 부팅 대조 때까지 DB 에 안 잡혔다.
        """
        uid = self.cfg.user_id
        if ev.rejected:
            self.wlog.warn("[매수] %s 잔량 거부 order=%s reason=%s", ev.symbol, ev.order_no, ev.reason)
            return
        if ev.delta_qty <= 0:
            return
        try:
            self.repo.add_position_qty(uid, ev.symbol, ev.delta_qty, ev.last_price)
            # 평단가가 바뀌었으므로 손절/익절 라인을 다시 잡는다(안 하면 옛 진입가 기준으로 남는다).
            self._apply_initial_lines(ev.symbol, ev.avg_price)
            balance = reconcile_wallet(self.broker, self.repo, uid,
                                       sync=self.cfg.sync_wallet_on_trade, tag="매수잔량")
            self.repo.insert_trade_log(uid, ev.symbol, "BUY", ev.last_price, ev.delta_qty, balance,
                                       note=f"late fill {ev.filled_qty}/{ev.order_qty}")
            self.wlog.info("[매수] %s 잔량체결 +%s주 @%s (누적 %s/%s) 평단=%s%s",
                           ev.symbol, ev.delta_qty, ev.last_price,
                           ev.filled_qty, ev.order_qty, ev.avg_price,
                           " · 전량완료" if ev.complete else "")
        except Exception as e:  # noqa: BLE001
            self.wlog.warn("[매수] %s 잔량체결 반영 실패: %s", ev.symbol, e)
