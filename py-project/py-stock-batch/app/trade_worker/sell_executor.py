"""
매도 엔진 — 실시간 소켓 감시.

판정 분리 (docs_buy_target_sim_spec.md §4 기준):
  - 실시간(소켓): 체결가가 stop_price / target_price / trail_line 을 돌파하면 즉시 매도.
  - 개장 시(refresh_positions): 일봉 신호(OBV 데드크로스·타임스탑 등으로 action_type 이
    SELL 계열로 마킹된) 포지션을 정리. (일봉 지표는 실시간 판정 불가)

트레일링 고점(peak_high) 생명주기:
  1) 매수 체결   : repository.open_position 이 peak_high = 진입가로 초기화
  2) 장중        : on_price → _advance_peak 이 **메모리에서만** 갱신하고 trail_line 재계산.
                   틱마다 DB 를 때리지 않는다(_peak_dirty 로 변경분만 표시).
  3) 세션 종료   : flush_peaks() 가 메모리 peak_high / trail_line 을 DB 에 1회 저장.
                   15:31 / 20:01 두 번 도는데(main.py cron) dirty 종목만 쓰므로 중복저장
                   없이 안전하다 — 2026-09-14 KRX애프터마켓 신설로 KRX 전용 종목도 20:00까지
                   갱신될 수 있지만, 20:01 job 이 전종목을 다시 훑어 그대로 커버된다.
  4) 다음날 부팅 : reload_positions 가 DB 에서 다시 읽어 메모리로 이어받는다.
  고점 기준은 peak_high 단일이다. 구 trail_basis('close'/'high') 선택 개념은 제거됐다.

거래 세션 분리 (broker.market_session, 2026-09-14 KRX애프터마켓 신설 반영):
  - NXT 대상(master_stock.nxt_flag='Y'): 08:00~08:50 프리마켓(지정가) · 09:00~15:20 메인(시장가)
    · 15:20~15:30 KRX 단독(시장가) · 15:40~20:00 NXT애프터마켓(지정가, 기존 15:30→15:40 지연)
  - KRX 전용: 09:00~15:30 정규장(시장가) · 16:00~20:00 KRX애프터마켓(지정가, ORD_DVSN='41')
    · WorkerConfig.krx_aftermarket_enabled=False 로 즉시 옵트아웃 가능(킬스위치)
  - 매수는 이 세션과 무관 — BUY_TIME/NXT_BUY_TIME cron 에서만 실행되고 오후에는 매수를
    트리거하는 경로 자체가 없다. 세션 확장은 매도(청산)에만 영향을 준다.
  통합 실시간 스트림(H0UNCNT0)은 장외에도 틱이 오므로, 세션 가드 없이는 KRX 가 닫힌
  시간에 SOR 시장가가 나가 거부되고 연속 실패로 종목이 자동 비활성된다.

체결 → sold 처리 · 잔고 증가 · trade_log.

매도 수기등록(지정가, 모드 무관, sql/08_manual_sell_order_ddl.sql +
09_manual_sell_multi_ddl.sql):
  trade_worker_manual_sell 에 ARMED 행이 있는 종목은 위 두 판정 경로(on_price 의
  hit_line, refresh_positions 의 strategy.evaluate) 를 **둘 다** 건너뛰고
  sell_price 도달 여부만 본다 — 활성 운용모드가 RECO/ETF_SWITCH 무엇이든 동일하다
  (reload_manual_sells 참고). 사용자가 "이 종목은 자동 rule 대신 이 가격에
  팔아달라"고 등록해두면 모드 전략보다 우선한다는 뜻. 등록 자체는 계좌 실보유
  (user_holdings)만 있으면 worker 자기매수 여부와 무관하게 할 수 있다
  (ROOT 서버 router_manual_sell.py 참고) — 다만 실시간 판정 대상은 self.positions
  (trade_worker_position HOLDING)에 있는 종목뿐이다. worker 가 직접 산 게
  아니어도(HTS/MTS 등 타채널 매수) wallet_sync.reconcile_wallet 이 주기적으로
  (WALLET_POLL_SEC, 기본 30초) 계좌 실보유를 대조해 자동 편입하므로(2026-08-21,
  §11.4 대체 구현) 등록 후 한 폴링 주기 안에는 감시가 시작된다. 다만 그 편입은
  이 종목 하나만 지정가로 지키는 게 아니라 **활성 운용모드의 자동 손절/익절/
  트레일링/타임스탑 대상으로도** 편입한다는 뜻이라, 수기등록 없이 그냥 보유만
  하던 종목도 같이 편입되면 알고리즘이 임의로 팔 수 있다(wallet_sync.py 참고).

  다건화(2026-08-21): 종목 하나에 지정가를 여러 개(사다리 매도 — 예 30%@50000·
  30%@55000·40%@60000) 등록할 수 있고, 여러 종목에 동시 등록할 수도 있다.
  _manual_sells 는 symbol → 티어 리스트(sell_price 오름차순)로 관리한다.
  on_price 는 그 틱에서 가격이 도달한 티어 중 **가장 낮은 가격의 미체결 티어
  1건**만 매도한다(가격이 여러 티어를 한 번에 건너뛰어도 다음 틱에서 마저
  처리된다 — 틱당 1건으로 제한해 무한루프를 피한다). 각 티어의 매도수량은
  등록 시점 보유수량 스냅샷(base_qty)에 그 티어의 qty_ratio 를 곱한 절대수량으로
  고정된다(repository.insert_manual_sell 참고) — 그래야 먼저 체결된 티어 때문에
  다음 티어의 비율 기준(실보유)이 줄어들어 의도한 수량보다 적게 팔리는 일이 없다.

  방향(trigger_type, sql/27, 2026-10-08): 지정가는 두 종류다.
    UP   : 체결가 >= sell_price 이면 매도 — 익절(기존 동작, 컬럼이 없으면 전부 UP)
    DOWN : 체결가 <= sell_price 이면 매도 — 손절
  손절 의도로 낮은 가격을 UP 으로 등록하면 "그 가격 이상으로 오를 때"만 팔리고(내려갈
  땐 안 팔림), 지정가가 걸린 종목은 모드 자동 손절도 꺼지기 때문에 손실을 막지 못한다
  (2026-10-08 user_id=3 위메이드맥스: 5120 지정 후 4860 까지 하락, 미매도).
  한 틱에 여러 티어가 도달하면 DOWN(손절)을 먼저 처리하고(가장 높은 가격부터 =
  하락 중 먼저 닿는 순서), 그다음 UP(가장 낮은 가격부터)을 처리한다 — pick_manual_tier.
"""
import threading
import time
from abc import ABC, abstractmethod
from decimal import ROUND_DOWN, Decimal

from app.trade_worker.broker import Broker
from app.trade_worker.config import WorkerConfig
from app.trade_worker.repository import Repository
from app.trade_worker.wallet_sync import reconcile_wallet
from app.trade_worker.worklog import WorkerLogger

def tier_trigger(tier: dict) -> str:
    """티어 방향. sql/27 미적용 DB 의 행에는 trigger_type 이 없다 → UP(기존 동작)."""
    return "DOWN" if str(tier.get("trigger_type") or "UP").upper() == "DOWN" else "UP"


def tier_hit(tier: dict, price) -> bool:
    """이 가격에서 티어가 도달(매도 조건 충족)했는가. UP: 이상, DOWN: 이하."""
    px = Decimal(str(price))
    target = Decimal(str(tier["sell_price"]))
    return px <= target if tier_trigger(tier) == "DOWN" else px >= target


def tier_label(tier: dict) -> str:
    """로그용 표기. 예) 5120↓손절 / 7000↑익절"""
    sell_price = tier.get("sell_price")
    try:
        sell_price = f"{Decimal(str(sell_price)).normalize():f}"
    except Exception:  # noqa: BLE001
        pass
    return f"{sell_price}↓손절" if tier_trigger(tier) == "DOWN" else f"{sell_price}↑익절"


def pick_manual_tier(tiers: list[dict], price) -> dict | None:
    """이 틱에서 매도할 티어 1건(없으면 None).

    도달한 티어가 여럿이면 손실 방어가 먼저다: DOWN 은 가장 높은 가격부터(하락하며 먼저
    닿는 순서), 그다음 UP 은 가장 낮은 가격부터. 틱당 1건만 처리하고 나머지는 다음
    틱에서 마저 처리한다(무한루프 방지 — 기존 사다리 매도와 동일)."""
    hit = [t for t in tiers if tier_hit(t, price)]
    if not hit:
        return None
    down = [t for t in hit if tier_trigger(t) == "DOWN"]
    if down:
        return max(down, key=lambda t: Decimal(str(t["sell_price"])))
    return min(hit, key=lambda t: Decimal(str(t["sell_price"])))


# Decimal 로 변경
def _toDecimal(v):
    return Decimal(str(v)) if v is not None else None


class BaseSellExecutor(ABC):
    def __init__(self, cfg: WorkerConfig, broker: Broker, repo: Repository, notifier=None, strategy=None):
        self.cfg = cfg
        self.broker = broker
        self.repo = repo
        self.notifier = notifier
        self.strategy = strategy          # SellStrategy (일별 라인/액션 계산)
        # 모든 로그는 trade_worker_log DB 테이블에 시간순 적재
        self.wlog = WorkerLogger(repo, cfg.user_id, "sell")
        self.positions: dict[str, dict] = {}   # symbol -> position row
        self._tickets: dict[str, object] = {}  # symbol -> 구독 티켓(종목별 해제용)
        self._subscribed: set[str] = set()     # 이미 시세 구독한 종목(중복 구독 방지)
        self._sold: set[str] = set()           # 당일 매도 완료(개장 reload 시 초기화)
        self._inflight: set[str] = set()       # 매도 주문 진행중(동시 중복주문 방지)
        self._cooldown: dict[str, float] = {}  # 실패 후 재시도 금지 만료시각(폭주 방지)
        self._fail_count: dict[str, int] = {}  # 종목별 연속 실패 횟수
        self._disabled: set[str] = set()       # 연속 실패로 자동 비활성(수동 확인 필요)
        self._untradable_log: dict[str, float] = {}  # 장외 라인돌파 로그 throttle 만료시각
        self._peak_dirty: set[str] = set()     # 장중 고점이 갱신돼 flush 대상인 종목
        self._peak_log: dict[str, float] = {}  # 고점 갱신 로그 throttle 만료시각
        self._pending_reason: dict[str, str] = {}  # order_no -> 잔여 주문의 매도 사유
        self._pending_manual_id: dict[str, int] = {}  # order_no -> 잔여 주문의 수기등록 티어 id
        # ⚠ symbol 이 아니라 order_no 로 키를 잡는다 — 사다리 매도(종목당 여러 티어)에서는
        # 한 종목에 티어 A 의 주문이 아직 지연체결 추적 중인 상태로 쿨다운이 풀려 티어 B 의
        # 주문이 나갈 수 있다. symbol 키였다면 나중 주문이 먼저 것의 pending 정보를
        # 덮어써 late-fill 이 엉뚱한 티어를 완료 처리하는 사고가 난다.
        self._manual_sells: dict[str, list[dict]] = {}  # symbol -> 매도 수기등록(ARMED) 티어 리스트(가격 오름차순). 있으면 모드 rule 무시
        self._manual_loaded = False   # 기동 후 첫 수기등록 적재 여부 — 첫 적재는 '변경'이 아니라 DB 로그에 안 남긴다
        self._acct_miss: dict[str, int] = {}   # symbol -> 계좌 실보유에서 연속 미발견 횟수(wallet_sync._close_vanished_positions)
        self._lock = threading.Lock()

    # ── 구독 시작 ────────────────────────────────────────────────────
    def start(self):
        # 체결통보 구독은 broker.start_fill_tracking() 이 담당(main). 여기선 시세만.
        self.reload_positions()
        self.reload_manual_sells()

    # ── 매도 수기등록(지정가, 모드 무관) 재적재 ─────────────────────────
    def reload_manual_sells(self):
        """trade_worker_manual_sell(ARMED) 재적재.

        등록된 종목은 **현재 활성 운용모드가 무엇이든**(RECO/ETF_SWITCH) 그 모드의
        자동 매도 rule(hit_line/일봉 신호)을 보지 않고 여기 담긴 sell_price
        도달 여부만으로 매도한다 — on_price/refresh_positions 에서 모드 판정보다
        먼저(선제) 확인한다. apply_settings_change() 폴링 주기(기본 60초)에
        같이 불려 화면에서 등록/취소한 내역을 반영한다.

        종목당 여러 티어(사다리 매도)를 지원하므로 symbol → 리스트로 묶고,
        가격 오름차순으로 정렬해둔다(로그 가독성용). 어떤 티어를 먼저 처리할지는
        정렬이 아니라 pick_manual_tier 가 방향(UP/DOWN)까지 보고 정한다.
        """
        try:
            rows = self.repo.get_active_manual_sells(self.cfg.user_id)
        except Exception as e:  # noqa: BLE001  (테이블 미생성 등 — worker 는 죽지 않는다)
            self.wlog.warn("[매도] 수기등록 조회 실패: %s", e)
            return
        fresh: dict[str, list[dict]] = {}
        for r in rows:
            fresh.setdefault(r["stock_code"], []).append(r)
        for tiers in fresh.values():
            tiers.sort(key=lambda t: Decimal(str(t["sell_price"])))
        def _sig(tiers):
            # 티어 구성(가격·방향)만 비교한다. filled_qty 는 부분체결로 메모리에서 바뀌므로 제외.
            return tuple(sorted((str(t.get("id")), str(t.get("sell_price")), tier_trigger(t)) for t in tiers))

        with self._lock:
            old = self._manual_sells
            added = fresh.keys() - old.keys()
            removed = old.keys() - fresh.keys()
            changed = {c for c in fresh.keys() & old.keys() if _sig(fresh[c]) != _sig(old[c])}
            self._manual_sells = fresh
            first = not self._manual_loaded
            self._manual_loaded = True
        if first:
            # 기동 직후 첫 적재는 이미 등록돼 있던 것을 불러온 것뿐이라 콘솔에만 남긴다
            # (예전엔 재기동할 때마다 종목별 '감지' 로그가 DB 에 다시 쌓였다).
            if fresh:
                self.wlog.info("[지정가] 기동 시 수기등록 %d종목 불러옴: %s", len(fresh),
                               ", ".join(f"{c}@[{', '.join(tier_label(t) for t in fresh[c])}]" for c in sorted(fresh)))
            return
        for code in sorted(added | changed):
            prices = ", ".join(tier_label(t) for t in fresh[code])
            if code not in self.positions:
                # 아직 trade_worker_position 에 없는 종목 — wallet_sync.reconcile_wallet
                # 의 주기 편입(WALLET_POLL_SEC)이 이 종목을 계좌 실보유에서 찾아 넣어줄
                # 때까지 일시적으로 감시 밖이다(영구 미구현이 아니라 다음 폴링까지의 지연).
                self.wlog.limit_sync("[지정가] %s 수기등록 %s @[%s] · 아직 worker 편입 전 → 다음 계좌 동기화 후 감시 시작",
                                     code, "변경" if code in changed else "반영", prices)
                continue
            self.wlog.limit_sync("[지정가] %s 수기등록 %s @[%s] → 이후 자동 rule 대신 지정가만 감시",
                                 code, "변경" if code in changed else "반영", prices)
        for code in sorted(removed):
            self.wlog.limit_sync("[지정가] %s 수기등록 해제(취소/체결) → 자동 rule 로 복귀", code)

    def _complete_manual_if_needed(self, symbol: str, reason: str, fill_px, filled_qty,
                                   manual_id: int | None = None):
        """MANUAL_SELL 로 체결됐으면 해당 티어(manual_id)만 trade_worker_manual_sell 을
        DONE 으로 닫는다. 같은 종목에 등록된 다른 티어(사다리 매도)는 건드리지 않는다 —
        그래서 전량 소진(remain=0) 여부와 무관하게 "이번에 체결된 티어"만 완료 처리한다."""
        if reason != "MANUAL_SELL" or manual_id is None:
            return
        try:
            self.repo.complete_manual_sell(self.cfg.user_id, manual_id, fill_px, filled_qty)
        except Exception as e:  # noqa: BLE001
            self.wlog.warn("[매도] %s(id=%s) 수기등록 완료 처리 실패: %s", symbol, manual_id, e)
        with self._lock:
            tiers = self._manual_sells.get(symbol)
            if tiers is not None:
                tiers[:] = [t for t in tiers if t.get("id") != manual_id]
                if not tiers:
                    self._manual_sells.pop(symbol, None)

    """
    worker 보유(trade_worker_position HOLDING) 종목을 감시 대상으로 갱신.
    - 감시 대상 = worker 가 직접 매수한 HOLDING 만 (trade_sell_target_stock 과 무관)
    - _sold 초기화(당일 리셋), 미구독 종목만 신규 시세 구독
    """
    def reload_positions(self, reset_sold: bool = True):
        """reset_sold=False 는 **매수 직후 재적재 전용**.
        당일 이미 판 종목의 _sold 마킹을 지우지 않기 위해서다."""
        # trade_worker_position 에서 HOLDING 상태의 종목들
        holding = self.repo.get_holding_positions(self.cfg.user_id)

        fresh = {p["stock_code"]: p for p in holding}
        # DB 재적재로 장중 메모리 고점이 날아가지 않도록 이어붙인다.
        # (프리마켓 매수 직후 등 세션 도중에도 reload 가 불린다)
        with self._lock:
            for code, new_pos in fresh.items():
                old = self.positions.get(code)
                if not old:
                    continue
                for key in ("peak_high", "trail_line", "last_atr"):
                    old_v, new_v = old.get(key), new_pos.get(key)
                    if old_v is None:
                        continue
                    # peak_high 는 더 높은 쪽을 유지, 나머지는 메모리 값 우선
                    if key == "peak_high" and new_v is not None:
                        new_pos[key] = max(float(old_v), float(new_v))
                    else:
                        new_pos[key] = old_v
            self.positions = fresh
            # 더 이상 보유하지 않는 종목의 dirty 마킹 정리
            self._peak_dirty &= set(fresh)
        if reset_sold:
            self._sold = set()
        # self.wlog.info("[매도] HOLDING(감시대상) %d종목 · 실시간시세 구독중 %d종목",
        #                len(holding), len(self._subscribed))
        for code, pos in self.positions.items():
            if code in self._subscribed:
                continue
            try:
                nxt = (pos.get("nxt_flag") == "Y")   # NXT 대상 → 통합 스트림(H0UNCNT0)
                self._tickets[code] = self.broker.subscribe_price(code, self.on_price, nxt=nxt)
                self._subscribed.add(code)
            except Exception as e:  # noqa: BLE001
                self.wlog.warn("[매도] %s price 구독 실패: %s", code, e)

    def _unsubscribe(self, symbol: str):
        """보유 종료(매도 완료/외부청산) 종목의 실시간 시세 구독 해제.
        보유중(active)일 때만 소켓 감시하고, 팔고 나면 즉시 구독을 끊어 리소스를 정리한다."""
        ticket = self._tickets.pop(symbol, None)
        self._subscribed.discard(symbol)
        if ticket is not None:
            try:
                ticket.unsubscribe()
            except Exception as e:  # noqa: BLE001
                self.wlog.warn("[매도] %s 구독 해제 실패: %s", symbol, e)

    def allow_resell(self, symbol: str) -> None:
        """오늘 판 종목을 수동으로 다시 샀을 때 당일 매도 표시(_sold)를 푼다.
        _sold 가 남아 있으면 on_price 가 그 종목을 건너뛰어 오늘 산 물량의 손절·익절이 돌지 않는다."""
        with self._lock:
            self._sold.discard(symbol)

    def discard_position(self, symbol: str):
        """이 종목을 감시 대상에서 완전히 내린다 — **DB 를 이미 닫은 뒤** 호출한다.

        호출측(wallet_sync._close_vanished_positions) 이 trade_worker_position 을
        SOLD 로 닫았어도 메모리/구독이 남아 있으면, 다음 틱마다 없는 포지션을 계속
        평가하고 라인에 닿는 순간 실주문까지 나간다. _do_sell 이 전량 청산 후에 하는
        정리(positions.pop → _unsubscribe → _sold.add)와 같은 일을 한곳에 모아둔 것이다.

        ⚠ _do_sell 과 달리 _sold 에는 넣지 않는다. _sold 는 당일 reload 때만 초기화되는데
        (premarket 라운드의 reload_positions(reset_sold=False) 는 유지한다), 여기 넣으면
        같은 종목을 나중에 **정상 매수**했을 때 on_price 가 그 신규 포지션을 계속 무시해
        손절이 안 도는 사각지대가 생긴다. positions 에서 빼고 구독을 끊으면 on_price 는
        pos=None 으로 즉시 return 하므로 재주문 방지 목적은 이미 충족된다. 또 이 종목은
        '계좌에 없어서' 닫은 것이라 _absorb_untracked_holdings 의 편입 대상도 아니다.
        """
        with self._lock:
            self.positions.pop(symbol, None)
            self._peak_dirty.discard(symbol)
        self._unsubscribe(symbol)
        self._inflight.discard(symbol)
        self._cooldown.pop(symbol, None)
        self._fail_count.pop(symbol, None)
        self._disabled.discard(symbol)

    # ── 세션 가드 ────────────────────────────────────────────────────
    def _session(self, pos: dict):
        """이 종목이 지금 주문 가능한 세션인지. NXT 대상과 KRX 전용은 창이 다르다.
          - NXT 대상 : 08:00~08:50(지정가) · 09:00~15:20 · 15:20~15:30 · 15:40~20:00(지정가)
          - KRX 전용 : 09:00~15:30 · 16:00~20:00(지정가, KRX애프터마켓 — krx_aftermarket_enabled)
        통합 스트림(H0UNCNT0)은 장외에도 틱을 뿜기 때문에 이 가드가 없으면
        KRX 닫힌 시간에 SOR 시장가가 나가 '장운영시간이 아닙니다'로 거부되고,
        _register_fail 이 쌓여 종목이 자동 비활성(_disabled)까지 간다."""
        return self.broker.market_session(
            pos.get("nxt_flag") == "Y",
            krx_aftermarket=self.cfg.krx_aftermarket_enabled,
        )

    # ── 실시간 라인 돌파 ─────────────────────────────────────────────
    def on_price(self, symbol: str, price: Decimal):
        pos = self.positions.get(symbol)
        if not pos or symbol in self._sold or symbol in self._inflight or symbol in self._disabled:
            return

        # 고점 갱신 + 트레일 라인 재계산을 먼저 한다.
        # 쿨다운 중이라도 고점 추적은 계속해야 라인이 뒤처지지 않는다.
        self._advance_peak(symbol, pos, price)

        # 실패 쿨다운 중이면 재시도 금지(폭주 방지)
        cd = self._cooldown.get(symbol)
        if cd and time.time() < cd:
            return

        # ── 매도 수기등록 우선(선제) 확인 ──────────────────────────────
        # 이 종목에 사용자가 지정가를 등록해뒀으면(종목당 여러 티어 가능),
        # 활성 운용모드가 무엇이든 그 모드의 hit_line(stop/target/trail)은
        # 아예 보지 않는다. 티어가 하나라도 있으면 그중 **가장 낮은 가격의
        # 미도달 티어**가 이 틱의 대상이다 — 도달했으면 그 티어 1건만 판다
        # (틱당 1건. 가격이 여러 티어를 한 번에 건너뛰어도 다음 틱에서 마저 처리).
        tiers = self._manual_sells.get(symbol)
        if tiers:
            tier = pick_manual_tier(tiers, price)   # UP: 이상 / DOWN: 이하. 도달 티어가 여럿이면 손절 먼저
            if tier is None:
                return   # 아직 지정가 미도달 — 모드 rule 로 넘어가지 않고 계속 대기
            manual = tier
            reason = "MANUAL_SELL"
        else:
            manual = None
            reason = self.hit_line(pos, price)
            if not reason:
                return

        sess = self._session(pos)
        if not sess.tradable:
            # 주문 불가 시간대(예: NXT 08:50~09:00 휴식, 20:00 이후). 실패로 세지 않는다.
            self._warn_untradable(symbol, reason, sess)
            return
        if manual is not None:
            self.wlog.info("[매도] 수기등록 지정가 도달 %s @%s (%s · %s)",
                           symbol, price, tier_label(manual), sess.name)
        else:
            self.wlog.info("[매도] 라인 돌파 %s @%s (%s · %s)", symbol, price, reason, sess.name)
        self._do_sell(symbol, pos, price, reason, sess, manual=manual)

    def _warn_untradable(self, symbol: str, reason: str, sess):
        """장외 라인돌파 로그 — 소켓 틱마다 찍히면 폭주하므로 종목당 60초 1회로 제한."""
        now = time.time()
        if now < self._untradable_log.get(symbol, 0):
            return
        self._untradable_log[symbol] = now + 60
        self.wlog.info("[매도] %s 라인 돌파(%s) 감지했으나 %s → 주문 보류",
                       symbol, reason, sess.name)

    # ── 장중 설정 변경 반영 ──────────────────────────────────────────
    def apply_settings_change(self) -> bool:
        """운용모드나 모드별 옵션(user_option_reco 등)이 바뀌었으면 전략을 갈아끼우고 라인을 즉시 재계산한다.

        worker 는 장시간 살아있는 데몬이라 부팅 때 configure() 한 값이 그대로 굳는다.
        이 메서드가 없으면 화면에서 손절/익절/트레일링을 바꿔도 **다음 재기동까지**
        반영되지 않는다.

        재계산 범위는 실시간 감시가 쓰는 stop/target/trail 3개 라인뿐이다.
        일봉 신호(OBV 데드크로스·타임스탑)는 다음 개장 루틴(refresh_positions)이
        맡는다 — 장중엔 당일 봉이 미완성이라 판정 자체가 성립하지 않는다.

        ⚠ 손절선을 조이면(예 5%→3%) 이미 그 아래인 종목은 **다음 틱에 즉시 매도**된다.
          의도된 동작이지만 사고 여지가 있어 변경 내역과 라인을 모두 로그로 남기고
          알림도 보낸다.
        """
        # 매도 수기등록은 전략(모드)과 무관하므로 strategy 유무와 상관없이 매번 재적재한다.
        self.reload_manual_sells()

        if not self.strategy:
            return False
        try:
            changes = self.strategy.reload_if_changed()
        except Exception as e:  # noqa: BLE001
            self.wlog.warn("[설정] 옵션 조회 실패: %s", e)
            return False
        if not changes:
            return False

        summary = ", ".join(f"{a}: {o}→{n}" for a, o, n in changes[:8])
        if len(changes) > 8:
            summary += f" 외 {len(changes) - 8}건"

        # 운용모드 전환은 파라미터 조정과 급이 다르다 — 매매 방식 자체가 바뀐다.
        # 보유 종목이 없어 라인 재계산 대상이 0건이어도 반드시 알린다.
        mode_change = next((c for c in changes if c[0].startswith("active_mode")), None)
        if mode_change:
            key, old_mode, new_mode = mode_change
            failed = key.endswith("(전환실패)")
            if failed:
                self.wlog.setting("[설정] 운용모드 %s → %s 전환 실패(미구현) · 기존 전략 유지",
                                  old_mode, new_mode, level="WARN")
                self._notify_mode_change(old_mode, new_mode, failed=True)
                # 전략이 그대로라 라인을 다시 계산할 이유가 없다.
                return False
            self.wlog.setting("[설정] 운용모드 전환 %s → %s · 전략=%s",
                              old_mode, new_mode, type(self.strategy.strategy).__name__)
            self._notify_mode_change(old_mode, new_mode, failed=False)

        self.wlog.setting("[설정] 변경 감지 → 전략 재적용 (%s)", summary)

        with self._lock:
            targets = list(self.positions.items())

        applied = 0
        for code, pos in targets:
            state = self.strategy.recalc_lines(pos)
            if not state:
                continue
            try:
                self.repo.update_position_state(self.cfg.user_id, code, state)
            except Exception as e:  # noqa: BLE001
                self.wlog.warn("[설정] %s 라인 저장 실패: %s", code, e)
                continue
            with self._lock:
                cur = self.positions.get(code)
                if cur is not None:
                    cur.update(state)
            applied += 1
            self.wlog.setting("[설정] %s 라인 재계산 stop=%s target=%s trail=%s",
                              code, state.get("stop_price"), state.get("target_price"),
                              state.get("trail_line"))

        if self.notifier and applied:
            try:
                self.notifier.send("[설정 변경] 매도 전략 재적용",
                                   f"{applied}종목 라인 갱신\n{summary}")
            except Exception:  # noqa: BLE001
                pass
        return True

    def _notify_mode_change(self, old_mode, new_mode, failed: bool):
        """운용모드 전환 알림. 보유 종목이 0건이어도 반드시 보낸다 —
        매매 방식 자체가 바뀌는 사건이라 사용자가 몰라서는 안 된다."""
        if not self.notifier:
            return
        try:
            if failed:
                self.notifier.send(
                    f"[운용모드 전환 실패] {old_mode} → {new_mode}",
                    f"⚠️ 운용모드 <b>{new_mode}</b> 전략이 아직 구현되지 않아 전환하지 못했습니다.\n"
                    f"기존 <b>{old_mode}</b> 전략으로 계속 운용합니다.")
            elif getattr(self.strategy, "halted", False):
                self.notifier.send(
                    f"[매매정지] {old_mode} → {new_mode}",
                    f"⏸ 매매정지(<b>{new_mode}</b>)로 전환됐습니다.\n"
                    f"이후 신규 매수를 하지 않습니다. 보유 종목의 손절·익절·트레일링 매도는 계속합니다.")
            else:
                self.notifier.send(
                    f"[운용모드 전환] {old_mode} → {new_mode}",
                    f"운용모드가 <b>{old_mode}</b> → <b>{new_mode}</b> 로 전환됐습니다.\n"
                    f"이후 매수/매도 판정은 새 모드 기준으로 동작합니다.")
        except Exception:  # noqa: BLE001
            pass

    # ── 실시간 고점 추적 ─────────────────────────────────────────────
    def _advance_peak(self, symbol: str, pos: dict, price: Decimal):
        """소켓 체결가로 peak_high 를 갱신하고 트레일 라인을 재계산한다.

        DB 쓰기는 하지 않는다(장 종료 시 flush_peaks 가 일괄 저장).
        라인 산출식은 daily 평가와 동일하게 모드 전략의 _trail_line_of 에 위임한다.
        """
        if not self.strategy:
            return
        s = self.strategy.strategy          # 운용모드로 결정된 전략 인스턴스
        if not getattr(s, "use_trailing", True):
            return

        entry = float(pos.get("entry_price") or 0)
        if entry <= 0:
            return
        p = float(price)

        with self._lock:
            prev_peak = float(pos.get("peak_high") or entry)
            if p <= prev_peak:
                return                       # 고점 갱신 없음 → 재계산 불필요
            pos["peak_high"] = p
            self._peak_dirty.add(symbol)

            # 활성화 게이트: 고점수익이 trail_activate_pct 이상일 때만 라인을 세운다.
            if (p - entry) / entry < getattr(s, "trail_activate_pct", 0.08):
                return

            # ATR 은 daily 평가가 남긴 last_atr 우선, 없으면 진입 시점 ATR.
            atr = float(pos.get("last_atr") or pos.get("entry_atr") or 0)
            line, src = s._trail_line_of(entry, p, atr)
            prev_line = float(pos.get("trail_line") or 0)
            pos["trail_line"] = round(line, 2)

        # 계단식은 '도달했다'는 기록이 곧 매도선이다. 장 마감 flush 전에 worker 가 재시작돼도
        # 잃지 않도록 계단이 올라간 순간(종목당 몇 번뿐)에만 바로 저장한다.
        if src == "step" and pos["trail_line"] > prev_line:
            self.wlog.info("[매도] %s 계단 도달 @%s → 매도선 %s", symbol, price, pos["trail_line"])
            try:
                self.repo.update_position_state(self.cfg.user_id, symbol, {
                    "peak_high": round(p, 4), "trail_line": pos["trail_line"]})
            except Exception as e:  # noqa: BLE001  (장 마감 flush 가 다시 저장한다)
                self.wlog.warn("[매도] %s 계단 저장 실패: %s", symbol, e)

        self._log_peak(symbol, p, pos.get("trail_line"), src)

    def _log_peak(self, symbol: str, peak: float, line, src: str):
        """고점 갱신 로그 — 틱마다 찍으면 폭주하므로 종목당 10분 1회."""
        now = time.time()
        if now < self._peak_log.get(symbol, 0):
            return
        self._peak_log[symbol] = now + 600
        self.wlog.info("[매도] %s 고점 갱신 %s → trail=%s (%s)", symbol, peak, line, src)

    def flush_peaks(self, tag: str = ""):
        """장중 메모리에 쌓인 peak_high / trail_line 을 DB 에 저장.

        세션 종료 후 1회 호출(main.py cron). 다음날 reload_positions 가 이 값을
        다시 읽어 감시를 이어간다. 호출 시점 이후의 틱은 다시 dirty 로 쌓인다.
        """
        with self._lock:
            targets = list(self._peak_dirty)
            self._peak_dirty.clear()

        saved = 0
        for code in targets:
            pos = self.positions.get(code)
            if not pos:
                continue
            state = {"peak_high": round(float(pos.get("peak_high") or 0), 4)}
            if pos.get("trail_line") is not None:
                state["trail_line"] = pos["trail_line"]
            try:
                self.repo.update_position_state(self.cfg.user_id, code, state)
                saved += 1
            except Exception as e:  # noqa: BLE001
                self.wlog.warn("[매도] %s 고점 저장 실패: %s", code, e)
                with self._lock:
                    self._peak_dirty.add(code)   # 다음 flush 에서 재시도
        if saved:
            self.wlog.info("[매도] 고점 flush%s: %d종목 저장", f"({tag})" if tag else "", saved)

    # ── 모드별 훅 ────────────────────────────────────────────────────
    @abstractmethod
    def hit_line(self, pos: dict, price: Decimal) -> str | None:
        """이 틱에서 팔아야 하는가. 사유 문자열을 반환하면 매도, None 이면 보유 유지.

        **모드별로 갈리는 유일한 판정 지점**이다. 반환한 사유는 그대로
        trade_worker_position.exit_reason 과 trade_log 에 적재된다.
        """

    def sell_qty(self, pos: dict, actual) -> Decimal:
        """이번에 팔 수량. 기본은 보유 전량(DB 와 실계좌 중 작은 쪽)."""
        db_qty = _toDecimal(pos.get("hold_qty")) or Decimal(0)
        return db_qty if actual is None else min(db_qty, actual)

    def _resolve_sell_qty(self, pos: dict, actual, manual: dict | None) -> Decimal:
        """매도 수기등록(티어)이 있으면 그 수량을 적용하고, 없으면 모드 기본
        정책(sell_qty, 기본 전량)을 그대로 쓴다.

        수량 산출은 두 가지 방식이 있다:
          1) base_qty(등록 시점 보유수량 스냅샷)가 있으면 base_qty × qty_ratio 의
             **절대수량**으로 고정한다 — 종목당 여러 티어(사다리 매도)를 등록해도
             먼저 체결된 티어가 실보유를 줄여놔서 다음 티어의 비율 기준이 함께
             줄어드는 문제가 없다(2026-08-21 다건화). 단 실제/DB 보유수량을
             넘겨 팔 수는 없으니 그 값으로 상한을 씌운다.
          2) base_qty 가 없는(구 단일슬롯 시절 등록된) 행은 매도 시점 실보유
             대비 비율로 계산하는 기존 방식으로 폴백한다.
        """
        if manual is None:
            return self.sell_qty(pos, actual)
        db_qty = _toDecimal(pos.get("hold_qty")) or Decimal(0)
        base = db_qty if actual is None else min(db_qty, actual)
        ratio = _toDecimal(manual.get("qty_ratio"))
        if ratio is None or ratio <= 0:
            ratio = Decimal("1")
        base_qty = _toDecimal(manual.get("base_qty"))
        if base_qty is not None and base_qty > 0:
            qty = (base_qty * ratio).quantize(Decimal("1"), rounding=ROUND_DOWN)
            # 이 티어에서 이미 부분체결된 수량(재호가 소진 등)은 빼고 남은 만큼만 판다.
            qty -= (_toDecimal(manual.get("filled_qty")) or Decimal(0))
            qty = min(qty, base)   # 실제/DB 보유수량 상한 — 초과 매도 방지
        else:
            qty = (base * ratio).quantize(Decimal("1"), rounding=ROUND_DOWN)
        return qty

    def _fallback_lines(self, code: str, pos: dict):
        """일봉 평가가 불가능할 때의 최소 보호막 — stop/target/trail 만 세운다.

        strategy.recalc_lines 는 KIS 조회·일봉 지표를 전혀 쓰지 않고 entry_price /
        peak_high / last_atr 만으로 3개 라인을 만든다. 지표 계산이 깨진 유저
        (user_options 의 window 컬럼 NULL 등)도 이 경로로는 손절선을 가질 수 있다.

        action_type/bars_held/last_check_ymd 는 건드리지 않는다 — 일봉 신호를
        판정한 게 아니므로 "오늘 평가했다"고 기록하면 안 된다.
        """
        try:
            lines = self.strategy.recalc_lines(pos)
        except Exception as e:  # noqa: BLE001
            self.wlog.warn("[매도] %s 라인 재계산도 실패 → 라인 없이 보유: %s", code, e)
            return
        if not lines:
            return
        try:
            self.repo.update_position_state(self.cfg.user_id, code, lines)
        except Exception as e:  # noqa: BLE001
            self.wlog.warn("[매도] %s 라인 DB 갱신 실패: %s", code, e)
            return
        with self._lock:
            p = self.positions.get(code)
            if p is not None:
                p.update({
                    "stop_price": lines.get("stop_price"),
                    "target_price": lines.get("target_price"),
                    "trail_line": lines.get("trail_line"),
                })
        self.wlog.info("[매도] %s 라인 보정(지표 미사용) stop=%s target=%s trail=%s",
                       code, lines.get("stop_price"), lines.get("target_price"),
                       lines.get("trail_line"))

    # ── 일별 전략 평가 (모드 전략) ───────────────────────
    def refresh_positions(self):
        """HOLDING 포지션마다 모드 전략으로 라인/액션 재계산 → DB 갱신.
        일봉 신호(OBV 데드크로스·타임스탑 등)로 SELL 판정되면 개장 시 즉시 매도.
        realtime stop/target/trail 라인도 이 값으로 갱신됨."""
        if not self.strategy:
            return
        for code, pos in list(self.positions.items()):
            if code in self._sold or code in self._disabled:
                continue
            if self._manual_sells.get(code):
                # 매도 수기등록 종목(티어 1개 이상) — 모드 전략의 일봉 신호(OBV
                # 데드크로스·타임스탑 등)도 보지 않는다. 실시간 지정가 감시(on_price)만
                # 이 종목을 판정한다.
                prices = ", ".join(tier_label(t) for t in self._manual_sells[code])
                self.wlog.info("[매도] %s 수기등록됨(@[%s]) → 모드 전략 평가 skip", code, prices)
                continue
            try:
                result, state = self.strategy.evaluate(pos)
            except Exception as e:  # noqa: BLE001
                # 일봉 지표 계산이 깨지면(예: user_options 의 rolling window 가 NULL)
                # 이 포지션은 그날 평가를 못 한다. 예전엔 그냥 continue 했는데, 그러면
                # 매수 직후 initial_lines 도 같은 이유로 실패한 포지션은 stop/target 이
                # 영구히 NULL 로 남는다 → hit_line 이 항상 None → 손절도, 외부청산 감지도
                # 영원히 못 한다(2026-09-29 user_id=3 032580).
                # 지표가 필요 없는 recalc_lines(entry_price/peak/atr 만 사용)로 최소한
                # stop/target 은 세워 두고 넘어간다.
                self.wlog.warn("[매도] %s 전략 평가 실패: %s → 라인만 재계산(지표 미사용)", code, e)
                self._fallback_lines(code, pos)
                continue
            if state is None:
                self.wlog.warn("[매도] %s 데이터 부족 → 평가 skip(라인만 재계산)", code)
                self._fallback_lines(code, pos)
                continue
            # DB 라인/상태 갱신 + 메모리 포지션 갱신(realtime 감시에 반영)
            self.repo.update_position_state(self.cfg.user_id, code, state)
            with self._lock:
                pos.update({
                    "stop_price": state.get("stop_price"),
                    "target_price": state.get("target_price"),
                    "trail_line": state.get("trail_line"),
                    "bars_held": state.get("bars_held"),
                    "peak_high": state.get("peak_high"),
                    # 장중 _advance_peak 이 라인 재계산에 쓸 ATR
                    "last_atr": state.get("last_atr"),
                })
                # evaluate 가 DB 와 메모리를 방금 일치시켰다 → dirty 해제
                self._peak_dirty.discard(code)
            action = (result or {}).get("action_type", "HOLD")
            self.wlog.info("[매도] %s 평가: %s (stop=%s target=%s trail=%s bars=%s)",
                           code, action, state.get("stop_price"), state.get("target_price"),
                           state.get("trail_line"), state.get("bars_held"))
            if action != "HOLD":
                nxt = (pos.get("nxt_flag") == "Y")
                sess = self._session(pos)
                if not sess.tradable:
                    self.wlog.info("[매도] %s 일봉신호(%s) 이지만 %s → 주문 보류", code, action, sess.name)
                    continue
                try:
                    price = self.broker.current_price(code, nxt=nxt)
                except Exception as e:  # noqa: BLE001
                    self.wlog.warn("[매도] %s 개장 시세 실패: %s", code, e)
                    price = _toDecimal(state.get("target_price")) or Decimal(0)
                self._do_sell(code, pos, price, action, sess)

    # ── 실제 보유수량 조회 ───────────────────────────────────────────
    def _actual_qty(self, symbol: str):
        """실제 계좌 보유수량. 조회 실패 시 None, 목록에 없으면 0."""
        holdings = self.broker.account_holdings()
        if holdings is None:
            return None
        for h in holdings:
            if h.get("symbol") == symbol:
                return Decimal(str(h.get("qty") or 0))
        return Decimal(0)

    def _register_fail(self, symbol: str, msg: str):
        """매도 실패 → 쿨다운 설정. 연속 실패가 임계 도달 시 자동 비활성."""
        self._cooldown[symbol] = time.time() + self.cfg.sell_retry_cooldown_sec
        c = self._fail_count.get(symbol, 0) + 1
        self._fail_count[symbol] = c
        self.wlog.warn("[매도] %s 실패(%d회) → %ds 쿨다운: %s",
                       symbol, c, self.cfg.sell_retry_cooldown_sec, msg)
        if c >= self.cfg.sell_max_fails:
            self._disabled.add(symbol)
            self.wlog.warn("[매도] %s 연속 %d회 실패 → 자동 비활성(수동 확인 필요)", symbol, c)
            if self.notifier:
                self.notifier.send("⚠ 매도 실패 경보", f"{symbol} 매도 {c}회 실패로 자동 비활성됨")

    # ── 매도 실행 ────────────────────────────────────────────────────
    def _do_sell(self, symbol: str, pos: dict, price: Decimal, reason: str, sess=None,
                manual: dict | None = None):
        # manual: MANUAL_SELL 이면 이번에 체결하는 **단일 티어**(trade_worker_manual_sell
        # 행 1건, 종목당 여러 티어 중 하나) — id/sell_price/qty_ratio/base_qty 를 담고 있다.
        # 매매정지(HALT)여도 매도는 막지 않는다(2026-10-11) — HALT 는 신규 매수만 멈추고,
        # 보유분의 손절·익절·트레일링·수기등록 지정가 매도는 평소대로 추적·실행한다.
        # 동시성 가드: 소켓 콜백이 여러 틱 동시 진입해도 종목당 1건만 진행.
        with self._lock:
            if symbol in self._sold or symbol in self._inflight or symbol in self._disabled:
                return
            cd = self._cooldown.get(symbol)
            if cd and time.time() < cd:
                return
            self._inflight.add(symbol)
        try:
            # ── 실제 보유수량으로 매도량 보정(‘주문가능수량 초과’ 방지) ──
            actual = self._actual_qty(symbol)
            if actual is not None and actual <= 0:
                # 실제 보유 없음 = 이미 청산됨 → 포지션 종료(정리)
                # price 는 이 콜백이 받은 실시간 체결가다 — 추정 청산가로 그대로 쓴다.
                # 수량은 None → 포지션 보유수량(전량)을 쓴다. 예전엔 Decimal(0) 이라
                # 가격을 알고도 pnl 이 0 으로 기록됐다.
                self.repo.close_position(self.cfg.user_id, symbol, price, None, "EXTERNAL_CLOSED")
                self.positions.pop(symbol, None)
                self._sold.add(symbol)
                self._unsubscribe(symbol)   # 보유 종료 → 실시간 감시 비활성
                self.wlog.warn("[매도] %s 실제 보유 0 → 청산된 것으로 간주하고 정리", symbol)
                return
            qty = self._resolve_sell_qty(pos, actual, manual)   # 수기등록 비율 or 모드 기본(전량)
            if qty <= 0:
                self.wlog.warn("[매도] %s 매도수량 0 (hold=%s actual=%s) → skip",
                               symbol, pos.get("hold_qty"), actual)
                self._register_fail(symbol, "매도수량 0")
                return

            sess = sess or self._session(pos)
            if not sess.tradable:
                self.wlog.info("[매도] %s %s → 주문 보류(실패로 세지 않음)", symbol, sess.name)
                return

            # 주문 → 체결대기. 지정가 세션(NXT 프리/애프터, KRX애프터)은 시장가가 없어서
            # 미체결(PENDING/PARTIAL)이면 취소 후 할인폭을 키워 재호가한다(_order_with_reprice).
            outcome = self._order_with_reprice(symbol, pos, qty, price, sess)
            if outcome is None:
                return   # 주문 예외/지정가 산출 실패 — 이미 _register_fail 처리됨
            res, filled_total, fill_px = outcome

            if filled_total <= 0 and res.status == "EXHAUSTED":
                # 호가 공백 등으로 재호가까지 전부 미체결 — 실패가 아니다(자동 비활성 카운트 X).
                self._cooldown[symbol] = time.time() + self.cfg.sell_retry_cooldown_sec
                self.wlog.info("[매도] %s 지정가 전부 미체결·취소 → %ds 후 재시도", symbol,
                               self.cfg.sell_retry_cooldown_sec)
                return
            if filled_total <= 0:
                if res.status == "REJECTED":
                    self.broker.unregister_watch(res.order_no)
                    self._register_fail(symbol, f"status={res.status} reason={res.reason}")
                    return
                # 미체결 주문이 거래소에 살아있다(재호가 소진/취소 실패). 예전엔 여기서 추적을
                # 끊고 실패로 셌다 → 살아있는 주문 때문에 재주문이 '주문가능수량 초과'로 거부되고
                # 연속 실패로 자동 비활성까지 갔다. 이제는 추적을 유지하고 체결을 기다린다.
                if self.broker.arm_watch(res):
                    self._pending_reason[res.order_no] = reason
                    if manual is not None:
                        self._pending_manual_id[res.order_no] = manual.get("id")
                    self._cooldown[symbol] = time.time() + self.cfg.sell_retry_cooldown_sec
                    self.wlog.info("[매도] %s 미체결 주문 %s주 유지 · 체결 대기(이벤트 추적) · %ds 재주문 보류",
                                   symbol, res.qty, self.cfg.sell_retry_cooldown_sec)
                else:
                    self._register_fail(symbol, f"status={res.status} reason={res.reason}")
                return

            proceeds = fill_px * filled_total
            computed_balance = self.repo.get_wallet_balance(self.cfg.user_id) + proceeds

            # 부분체결이면 체결분만 차감하고 **보유·감시를 유지**한다.
            # (이전에는 1주만 체결돼도 close_position + unsubscribe 로 전량 청산 처리해서
            #  잔여 보유분이 감시에서 이탈했다. reduce_position 이 잔량을 돌려준다.)
            remain = self.repo.reduce_position(self.cfg.user_id, symbol, fill_px,
                                               filled_total, reason)
            final_balance = reconcile_wallet(self.broker, self.repo, self.cfg.user_id,
                                             computed=computed_balance,
                                             sync=self.cfg.sync_wallet_on_trade, tag="매도")
            self.repo.insert_trade_log(self.cfg.user_id, symbol, "SELL", fill_px, filled_total,
                                       final_balance, note=f"{reason}/{res.status}")
            if self.notifier:
                self.notifier.trade("SELL", pos.get("stock_name") or "", symbol,
                                    filled_total, fill_px, final_balance,
                                    note=f"{reason} · {res.status}"
                                         + (f" · 잔량 {remain}주" if remain > 0 else ""))

            # ⚠ remain(=이 종목 전체 보유수량)과 "이 주문(=이 티어)이 다 팔렸는가"는
            # 다른 질문이다 — 사다리 매도에서는 다른 티어가 아직 보유분을 들고 있어
            # remain>0 이어도 지금 이 주문 자체는 전량 체결됐을 수 있다. 포지션(종목)
            # 정리는 remain 으로, 수기등록 **티어** 완료는 이 주문의 체결 완료 여부
            # (armed=False, 아래 arm_watch 결과)로 따로 판단한다.
            if remain > 0:
                # 잔량 보유 → 감시 유지. _sold 로 막지 않는다(다음 라인 돌파에 다시 매도).
                with self._lock:
                    p = self.positions.get(symbol)
                    if p is not None:
                        p["hold_qty"] = remain
                self.wlog.fill("[매도] 부분체결 %s qty=%s @~%s 잔량=%s주 → 감시 유지 (%s/%s)",
                               symbol, filled_total, fill_px, remain, reason, res.status)
            else:
                self.positions.pop(symbol, None)
                self._unsubscribe(symbol)   # 전량 청산 → 실시간 감시 비활성
                self._sold.add(symbol)
                self.wlog.fill("[매도] 완료 %s qty=%s @~%s 잔고=%s (%s/%s)",
                               symbol, filled_total, fill_px, final_balance, reason, res.status)

            self._fail_count.pop(symbol, None)
            self._cooldown.pop(symbol, None)

            # 동기 처리 완료 → 추적 개시. 미체결 잔여 **주문**이 있으면 늦은 체결이 콜백으로 온다.
            # arm_watch 가 False 를 반환하면 이 주문은 이미 동기 창 안에서 전량 체결됐다는
            # 뜻 — 그 즉시 이 티어를 완료 처리한다(종목 전체 remain 과 무관).
            if res.status == "EXHAUSTED":
                # 재호가 소진으로 일부만 팔림 — 남은 주문 없음. 수기 티어는 DONE 이 아니라
                # 부분체결 누적 후 ARMED 유지 → 다음 트리거에 (티어수량 - 누적체결) 만 판다.
                self._record_manual_partial(symbol, manual, filled_total)
                self._cooldown[symbol] = time.time() + self.cfg.sell_retry_cooldown_sec
            elif self.broker.arm_watch(res):
                self._pending_reason[res.order_no] = reason
                if manual is not None:
                    self._pending_manual_id[res.order_no] = manual.get("id")
                    # 동기 창 체결분 기록 — late fill 완료 시 delta 가 누적 가산된다.
                    self._record_manual_partial(symbol, manual, filled_total)
                # 잔여 주문이 아직 살아있는데 다음 틱에서 또 팔면 '주문가능수량 초과'가 난다.
                # (계좌 보유수량은 매도 주문을 걸어둬도 줄지 않지만 주문가능수량은 줄어든다)
                # 쿨다운을 걸어 살아있는 주문이 체결될 시간을 준다.
                self._cooldown[symbol] = time.time() + self.cfg.sell_retry_cooldown_sec
                self.wlog.info("[매도] %s 미체결 주문 %s주 체결 대기(이벤트 추적) · %ds 재주문 보류",
                               symbol, res.qty - res.filled_qty, self.cfg.sell_retry_cooldown_sec)
            else:
                self._complete_manual_if_needed(symbol, reason, fill_px, filled_total,
                                                manual_id=(manual or {}).get("id"))
        except Exception as e:  # noqa: BLE001  (예상 밖 오류도 폭주 없이 쿨다운)
            self._register_fail(symbol, f"예외: {e}")
        finally:
            self._inflight.discard(symbol)

    def _record_manual_partial(self, symbol: str, manual: dict | None, filled_qty: Decimal):
        """수기 티어 부분체결 누적(ARMED 유지). DB + 메모리 둘 다 반영
        (메모리는 다음 reload_manual_sells 전까지 쓰이므로 같이 올린다)."""
        if manual is None or filled_qty <= 0:
            return
        try:
            self.repo.add_manual_sell_filled(self.cfg.user_id, manual.get("id"), filled_qty)
        except Exception as e:  # noqa: BLE001
            self.wlog.warn("[매도] %s(id=%s) 부분체결 기록 실패: %s", symbol, manual.get("id"), e)
            return
        with self._lock:
            for t in self._manual_sells.get(symbol, []):
                if t.get("id") == manual.get("id"):
                    t["filled_qty"] = (_toDecimal(t.get("filled_qty")) or Decimal(0)) + filled_qty
        self.wlog.info("[매도] %s 수기 티어(id=%s) 부분체결 %s주 누적 → ARMED 유지",
                       symbol, manual.get("id"), filled_qty)

    # ── 지정가 세션 재호가 ───────────────────────────────────────────
    def _order_with_reprice(self, symbol: str, pos: dict, qty: Decimal, price: Decimal, sess):
        """주문 → 체결대기. 지정가 세션에서 타임아웃(PENDING/PARTIAL)이면
        취소 → 취소 전 체결분 확정 → 남은 수량을 더 낮은 지정가로 재주문한다.

        할인폭 = SELL_LIMIT_SLIP_PCT + 재호가회차 × SELL_LIMIT_REPRICE_STEP_PCT
        (기본 -1% → -2% → -3%). 기준가는 트리거 체결가와 재조회 현재가 중 낮은 값.
        재호가 횟수를 다 쓴 마지막 주문도 취소하고 status='EXHAUSTED' 로 반환한다
        (거래소에 살아있는 주문을 남기지 않음 → 쿨다운 후 다음 트리거에서 다시 시도).
        취소가 실패하면(이미 체결됐거나 API 오류) 재주문하지 않는다 — 초과매도 방지.

        반환: (마지막 주문 res, 누적 체결수량, 누적 평균체결가) / 주문 실패 시 None.
        정규장(시장가)은 재호가 없이 1회 주문 결과를 그대로 반환한다.
        """
        steps = max(0, int(getattr(self.cfg, "sell_limit_reprice_steps", 0) or 0)) if sess.limit_only else 0
        step_pct = Decimal(str(getattr(self.cfg, "sell_limit_reprice_step_pct", 1.0)))
        base_slip = Decimal(str(self.cfg.sell_limit_slip_pct))
        remaining = qty
        ref_px = price
        filled_total = Decimal(0)
        amount_total = Decimal(0)
        attempt = 0
        last_res = None      # 아직 살아있는(취소 안 된) 마지막 주문
        cancelled_res = None # 직전에 취소 확정된 주문(체결분은 이미 filled_total 에 합산됨)
        while True:
            order_px = ref_px
            if sess.limit_only:
                slip = base_slip + step_pct * attempt
                order_px = self.broker.align_price(ref_px * (1 - slip / 100))
                if order_px <= 0:
                    if filled_total > 0:
                        break
                    self._register_fail(symbol, f"지정가 산출 실패(price={ref_px})")
                    return None
                self.wlog.info("[매도] %s %s 지정가=%s (기준가=%s -%s%%%s) qty=%s",
                               symbol, sess.name, order_px, ref_px, slip,
                               f" · 재호가 {attempt}회차" if attempt else "", remaining)
            try:
                order = self.broker.order_in_session("SELL", symbol, remaining, order_px, sess)
            except Exception as e:  # noqa: BLE001  (KIS API 오류·수량초과·rate limit 등)
                if filled_total > 0:
                    self.wlog.warn("[매도] %s 재호가 주문 예외(앞선 체결 %s주는 반영): %s",
                                   symbol, filled_total, e)
                    break
                self._register_fail(symbol, f"주문 예외: {e}")
                return None
            # 주문 즉시 추적 등록(아직 armed=False → 아래 동기 처리와 이중 계상 안 됨)
            self.broker.register_watch(order, self._on_late_fill)
            res = self.broker.wait_fill(order)
            last_res = res

            done = res.status in ("FILLED", "REJECTED") or res.filled_qty >= res.qty
            if done or not sess.limit_only or steps <= 0:
                break
            exhausted = attempt >= steps

            # 타임아웃 → 취소 시도. 실패하면 주문을 살려둔 채 추적으로 넘긴다.
            # 재호가 횟수를 다 쓴 마지막 주문도 취소한다 — 체결 안 된 주문을 거래소에 남겨두면
            # 세션 종료까지 주문가능수량을 묶고, 다음 트리거의 재주문이 '수량초과'로 거부된다.
            if not self.broker.cancel(res):
                self.wlog.warn("[매도] %s 미체결 주문 취소 실패 → 재호가 중단, 기존 주문 유지(추적)", symbol)
                break
            time.sleep(1.0)   # 취소 확정 전 도착하는 체결통보 반영 여유
            snap = self.broker.fill_snapshot(res.order_no)
            if snap:
                eq, avg, _rej, _reason = snap
                if eq > res.filled_qty:
                    res.filled_qty, res.avg_price = eq, (avg or res.avg_price)
            self.broker.unregister_watch(res.order_no)   # 취소 완료된 주문 — 추적 종료
            last_res, cancelled_res = None, res
            if res.filled_qty > 0:
                filled_total += res.filled_qty
                amount_total += (res.avg_price or order_px) * res.filled_qty
            remaining = qty - filled_total
            if remaining <= 0:
                res.status = "FILLED"
                return res, filled_total, (amount_total / filled_total)
            if exhausted:
                res.status = "EXHAUSTED"   # 재호가 소진·전부 취소됨(살아있는 주문 없음)
                self.wlog.warn("[매도] %s 재호가 %d회 소진 → 미체결분 취소 (누적체결 %s주, 미매도 %s주) · 다음 트리거에 재시도",
                               symbol, steps, filled_total, remaining)
                break
            attempt += 1
            try:
                cur = self.broker.current_price(symbol, nxt=(pos.get("nxt_flag") == "Y"))
                if cur and Decimal(str(cur)) > 0:
                    ref_px = min(ref_px, Decimal(str(cur)))
            except Exception:  # noqa: BLE001
                pass
            self.wlog.info("[매도] %s 지정가 미체결(%s) → 취소 후 재호가 %d/%d (누적체결 %s주, 잔여 %s주)",
                           symbol, res.status, attempt, steps, filled_total, remaining)

        # 마지막 주문(취소 안 됨)의 체결분 합산. 재호가 도중 주문 예외 등으로 빠져나온
        # 경우(last_res=None)는 직전 취소 주문의 체결분이 이미 합산돼 있으므로 더하지 않는다.
        if last_res is not None and last_res.filled_qty > 0:
            filled_total += last_res.filled_qty
            amount_total += (last_res.avg_price or ref_px) * last_res.filled_qty
        fill_px = (amount_total / filled_total) if filled_total > 0 else price
        return (last_res or cancelled_res), filled_total, fill_px

    # ── 동기 창 밖 체결(잔여 매도주문) 반영 ──────────────────────────
    def _on_late_fill(self, ev):
        """매도 주문의 미체결 잔량이 뒤늦게 체결됐을 때 소켓 스레드에서 호출된다.

        ev.delta_qty 만 차감한다(ev.filled_qty 는 누적이라 그대로 쓰면 이중 차감).
        차감 결과 잔량이 0 이 되면 그때 비로소 포지션 종료 + 감시 해제한다.
        """
        uid = self.cfg.user_id
        symbol = ev.symbol
        if ev.rejected:
            self.wlog.warn("[매도] %s 잔여주문 거부 order=%s reason=%s", symbol, ev.order_no, ev.reason)
            self._pending_reason.pop(ev.order_no, None)
            self._pending_manual_id.pop(ev.order_no, None)
            return
        if ev.delta_qty <= 0:
            return
        reason = self._pending_reason.get(ev.order_no, "LATE_FILL")
        manual_id = self._pending_manual_id.get(ev.order_no)
        try:
            remain = self.repo.reduce_position(uid, symbol, ev.last_price, ev.delta_qty, reason)
            balance = reconcile_wallet(self.broker, self.repo, uid,
                                       sync=self.cfg.sync_wallet_on_trade, tag="매도잔량")
            self.repo.insert_trade_log(uid, symbol, "SELL", ev.last_price, ev.delta_qty, balance,
                                       note=f"{reason}/late {ev.filled_qty}/{ev.order_qty}")
            # remain(종목 전체 잔량)과 이 주문(티어)의 완료 여부(ev.complete)는 별개다 —
            # 사다리 매도에서는 다른 티어의 보유분이 남아 remain>0 이어도 이 주문은
            # 이번 통보로 전량 체결(ev.complete)됐을 수 있다.
            if remain > 0:
                with self._lock:
                    p = self.positions.get(symbol)
                    if p is not None:
                        p["hold_qty"] = remain
                self.wlog.fill("[매도] %s 잔량체결 -%s주 @%s → 보유 %s주 유지",
                               symbol, ev.delta_qty, ev.last_price, remain)
            else:
                with self._lock:
                    self.positions.pop(symbol, None)
                self._unsubscribe(symbol)
                self._sold.add(symbol)
                self._cooldown.pop(symbol, None)
                self.wlog.fill("[매도] %s 잔량체결로 전량 청산 완료 @%s 잔고=%s",
                               symbol, ev.last_price, balance)
            if manual_id is not None and not ev.complete:
                # 아직 주문이 다 안 끝난 중간 체결분 — 티어 누적 체결수량에 반영(ARMED 유지)
                self._record_manual_partial(symbol, {"id": manual_id}, ev.delta_qty)
            if ev.complete:
                self._pending_reason.pop(ev.order_no, None)
                self._pending_manual_id.pop(ev.order_no, None)
                self._complete_manual_if_needed(symbol, reason, ev.last_price, ev.delta_qty,
                                                manual_id=manual_id)
        except Exception as e:  # noqa: BLE001
            self.wlog.warn("[매도] %s 잔량체결 반영 실패: %s", symbol, e)

    def _on_execution(self, execution):
        # 실시간 체결통보 원본 로깅 훅(모든 통보 — worker 주문/타채널 주문 구분 없이).
        # 실제 포지션·잔고 반영은 broker 가 주문번호로 라우팅해 _on_late_fill 로 보낸다.
        try:
            self.wlog.info("[체결통보] %s executed_qty=%s price=%s",
                           getattr(execution, "symbol", "?"),
                           getattr(execution, "executed_qty", "?"),
                           getattr(execution, "price", "?"))
        except Exception:  # noqa: BLE001
            pass
