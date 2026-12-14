"""
trade_worker 진입점 (유저 1명당 1 프로세스, 상시 daemon).

실행:
    KIS_USER_ID=1 python -m app.trade_worker.main

구성:
  - KisEngine(user_id) 으로 자기 유저 KIS 실전 세션 생성 (keyLoader → DB key).
  - 매수 엔진(이중화):
      · NXT_BUY_TIME(기본 08:00) → NXT 프리마켓 지정가 선매수(1위가 NXT 대상일 때만).
      · BUY_TIME(기본 09:00)     → 개장 일봉정리 + KRX 정규장 시장가 매수.
  - 매도 엔진: 실시간 소켓 구독(stop/target/trail 라인 감시).
  - 실전투자 전용 — 뜨는 순간 실주문이 나간다. 예전엔 DRY_RUN 이 "최우선 안전장치"로
    적혀 있었으나 실제로는 주문 경로에서 분기하지 않아 아무 효과가 없었다 → 완전 제거(2026-08-20).

메인 py-stock-batch(gunicorn 웹앱)과 별개의 진입점이다.
"""
import logging
import signal
import threading
import time
from datetime import datetime
from decimal import Decimal

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from pytz import timezone

from app.ext_services.kis.KisEngine import KisEngine
from app.trade_worker import config
from app.trade_worker.broker import Broker
from app.trade_worker.modes.reco import RecoBuyExecutor, RecoSellExecutor
from app.trade_worker.manual_buy import ManualBuyExecutor
from app.trade_worker.notifier import Notifier
from app.trade_worker.position_strategy import SellStrategy, UnsupportedModeError
from app.trade_worker.repository import Repository
from app.trade_worker.wallet_sync import reconcile_wallet

_KST = timezone("Asia/Seoul")


def _kst_converter(timestamp):
    """로그 asctime 을 KST(Asia/Seoul) 로 변환."""
    return datetime.fromtimestamp(timestamp, _KST).timetuple()


# force=True 필수.
#   위쪽 import 로 딸려오는 pykis 가 import 시점에 인자 없는 logging.basicConfig() 를
#   호출해 루트 로거에 핸들러를 붙이고 레벨을 WARNING 으로 굳혀버린다.
#   basicConfig 는 루트에 핸들러가 이미 있으면 no-op 이라, force 없이는
#   이 설정이 통째로 무시되어 trade_worker 의 INFO 로그가 전부 사라진다.
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
    force=True,
)
# 컨테이너 TZ(UTC) 무관하게 로그 시각을 KST 로 출력
logging.Formatter.converter = staticmethod(_kst_converter)
# pykis 는 자체 핸들러를 갖고 있어 propagate 를 두면 같은 줄이 두 번 찍힌다.
logging.getLogger("pykis").propagate = False
# APScheduler executor 는 job 실행마다 "Running job"/"executed successfully" 를
# INFO 로 찍는다. _poll_wallet(30초)·_poll_settings(60초) 때문에 하루 수천 줄이
# 쌓여 정작 봐야 할 매수/매도 로그가 묻힌다.
#   → WARNING 으로 올려 정상 실행 로그만 끊는다.
#     job 예외("Job raised an exception")는 ERROR 라 그대로 남는다.
#   scheduler 로거(job 등록·시작)는 부팅 때 1회뿐이라 INFO 유지.
logging.getLogger("apscheduler.executors").setLevel(logging.WARNING)
log = logging.getLogger("trade_worker")

_stop = threading.Event()


def _handle_signal(signum, frame):
    log.info("종료 시그널(%s) 수신 → 정리 중", signum)
    _stop.set()


def _boot_balance_check(cfg, broker, repo):
    """부팅 시 실제 KIS 계좌를 조회해:
      1) 매수가능금액을 DB user_wallet 과 대조/동기화 (예수금은 표시용으로 함께 적재)
      2) 보유 종목(있으면)을 조회해 표시 + 총자산 계산
      3) (선택) 보유 종목을 active 포지션으로 반영

    ⚠ user_balance 는 매수가능금액(nrcvb_buy_amt), deposit 은 예수금(ord_psbl_cash).
      증거금징수율·미체결 주문 때문에 두 값은 다르다(broker.AccountCash 참고).
    """
    # ── 1) 계좌 현금(매수가능금액 + 예수금) ──────────────────────────
    acc = broker.account_cash()             # AccountCash | None
    actual = acc.buyable if acc is not None else None
    deposit = acc.deposit if acc is not None else None
    db_bal = repo.get_wallet_balance(cfg.user_id)
    if actual is None:
        log.warning("[부팅] 실제 계좌 현금 조회 실패 → DB user_wallet(%s) 그대로 사용", db_bal)
    else:
        log.info("[부팅] 실제 매수가능=%s · 예수금=%s · DB user_wallet=%s", actual, deposit, db_bal)
        if actual != db_bal and not cfg.sync_wallet_on_boot:
            log.warning("[부팅] 잔고 불일치(실제 %s ≠ DB %s), SYNC_WALLET_ON_BOOT=false → 미동기화",
                        actual, db_bal)

    cash = actual if actual is not None else db_bal

    # ── 2) 보유 종목 조회/표시 ───────────────────────────────────────
    holdings = broker.account_holdings()
    stock_amount = None
    total_asset = None
    if holdings is not None:
        try:
            repo.replace_holdings(cfg.user_id, holdings)  # 종목별 내역 user_holdings 갱신
        except Exception as e:  # noqa: BLE001
            log.warning("[부팅] user_holdings 갱신 실패: %s", e)
    # 총자산은 '예수금 + 주식평가'. 예수금 조회 실패 시에만 매수가능금액으로 대체한다.
    asset_cash = deposit if deposit is not None else (cash or Decimal(0))
    if holdings:
        stock_amount = sum((h["eval_amount"] for h in holdings), Decimal(0))
        total_asset = asset_cash + stock_amount
        log.info("[부팅] 보유 종목 %d개 · 평가합계=%s", len(holdings), stock_amount)
        for h in holdings:
            log.info("        · %s(%s) %s주 · 평단=%s 현재=%s 평가=%s 손익=%s",
                     h["name"], h["symbol"], h["qty"], h["avg_price"],
                     h["cur_price"], h["eval_amount"], h["profit"])
        log.info("[부팅] 총자산 ≈ 예수금 %s + 보유평가 %s = %s", asset_cash, stock_amount, total_asset)
    elif holdings is not None:
        stock_amount = Decimal(0)
        total_asset = asset_cash
        log.info("[부팅] 보유 종목 없음 (예수금만: %s)", asset_cash)

    # ── 3) user_wallet 스냅샷 갱신(매수가능+예수금+보유주식평가+총자산) ──
    #   매수가능금액은 sync_wallet_on_boot 일 때만 실제값으로 덮어씀.
    #   예수금(deposit)은 표시 전용이라 매매 판단에 영향이 없어 항상 최신값을 적는다.
    cash_to_write = actual if (actual is not None and cfg.sync_wallet_on_boot) else None
    if cash_to_write is not None or deposit is not None or stock_amount is not None:
        try:
            repo.set_wallet_snapshot(cfg.user_id, cash=cash_to_write,
                                     stock_amount=stock_amount, total_asset=total_asset,
                                     deposit=deposit)
            log.info("[부팅] user_wallet 스냅샷 갱신(매수가능=%s 예수금=%s 보유평가=%s 총자산=%s)",
                     cash_to_write if cash_to_write is not None else "(유지)",
                     deposit, stock_amount, total_asset)
        except Exception as e:  # noqa: BLE001
            log.warning("[부팅] user_wallet 스냅샷 갱신 실패: %s", e)
        try:
            repo.insert_worker_log(cfg.user_id, "boot", "INFO",
                                   f"매수가능={cash} 예수금={deposit} "
                                   f"보유평가={stock_amount} 총자산={total_asset}")
        except Exception:  # noqa: BLE001
            pass


def _reconcile_positions(cfg, broker, repo):
    """**worker 가 직접 매수한 포지션**(trade_worker_position)만 계좌와 대조한다.

    호출 시점 2곳 (2026-10-01 에 개장 루틴 추가):
      - 부팅 직후(main)
      - 매 개장 루틴 시작(_open_routine) — 재기동 없이 며칠 돌아도 좀비 포지션이
        남지 않게. 장중 상시 대조는 wallet_sync._close_vanished_positions 가 맡는다.

      - 테이블 HOLDING인데 실제 미보유 → 외부청산으로 종료(SOLD)   ← 안전장치
      - 수량 불일치 → 실제 수량으로 갱신

    ※ 이 함수 자체는 수동매수(HTS·MTS 등 타채널) 보유종목을 흡수하지 않는다 —
      worker 자기 포지션(trade_worker_position) 대조 전용이다. 타채널 보유종목의
      편입은 별도 경로다: wallet_sync.reconcile_wallet(sell_executor=sell) 이
      WALLET_POLL_SEC 주기로 계좌 실보유(user_holdings) 를 대조해 편입한다
      (2026-08-21, §11.4 대체 구현 — 편입되면 모드 자동매도 대상이 됨).
    """
    holdings = broker.account_holdings()
    if holdings is None:
        log.warning("[대조] 보유종목 조회 실패 → 포지션 대조 skip")
        return
    held = {h["symbol"]: h for h in holdings}
    rows = repo.get_holding_positions(cfg.user_id)
    holding = {p["stock_code"]: p for p in rows}

    # 1) AUTO 포지션 수량 보정 (부분 체결/부분 매도 반영)
    for code, p in holding.items():
        h = held.get(code)
        if h is None:
            continue
        if Decimal(str(p.get("hold_qty") or 0)) != Decimal(str(h["qty"])):
            repo.update_position_qty(cfg.user_id, code, Decimal(str(h["qty"])))
            log.info("[대조] %s 수량 보정 → %s", code, h["qty"])

    # 2) 테이블 HOLDING인데 실제 미보유 → 외부청산 종료
    #    (worker 가 산 종목을 사용자가 HTS 로 먼저 판 경우. 정리하지 않으면
    #     이미 판 종목에 매도 주문을 반복해 연속 실패 → 자동 비활성으로 이어진다)
    for code in holding.keys() - held.keys():
        # 청산가는 알 수 없으므로(타채널 매도) 현재가를 추정치로 남긴다. 조회 실패면
        # None → pnl 을 NULL 로 둔다. 0 을 넣으면 "0원에 전량 손실" 로 왜곡된다.
        # 수량 None → 포지션 보유수량(전량)을 쓴다.
        try:
            est_px = broker.current_price(code)
            est_px = est_px if est_px and est_px > 0 else None
        except Exception as e:  # noqa: BLE001
            log.warning("[대조] %s 외부청산 추정가 조회 실패 → pnl 미기록: %s", code, e)
            est_px = None
        repo.close_position(cfg.user_id, code, est_px, None, "EXTERNAL_CLOSED")
        log.warning("[대조] %s 실제 미보유 → 포지션 종료(외부청산)", code)
        # worker 로그(DB)에도 남긴다 — 운영자가 보는 곳은 trade_worker_log 다.
        # 여기 안 남기면 "왜 포지션이 사라졌나"를 컨테이너 stdout 에서만 찾아야 한다.
        try:
            repo.insert_worker_log(
                cfg.user_id, "sell", "WARN",
                f"[대조] {code} 계좌 실보유 없음 → 포지션 종료(EXTERNAL_CLOSED) · 타채널 수기매도 추정")
        except Exception:  # noqa: BLE001
            pass

    # 3) 흡수하지 않은 계좌 보유(수동매수) 는 감시 대상이 아님을 명시적으로 남긴다
    untracked = held.keys() - holding.keys()
    if untracked:
        log.info("[대조] 감시 제외(수동보유) %d종목: %s",
                 len(untracked), ", ".join(sorted(untracked)))


def main():
    # 1. Config Load
    cfg = config.load()
    log.info("[main] trade_worker 시작 / user_id=%s / buy=%02d:%02d", cfg.user_id, cfg.buy_hour, cfg.buy_minute)

    # 2. USER KIS 세션 (KIS_USER_ID → keyLoader → DB key). 실전 전용.
    engine = KisEngine(user_id=cfg.user_id)

    # 3. Create Broker Instance
    broker = Broker(engine.kis) # engine.kis = pyKis

    # 4. Create Repository Instance
    repo = Repository()

    # 5. Create Notifier / 텔레그램 우선, 실패 시 이메일 fallback + 체결 push(user 스코프)
    notifier = Notifier(repo.get_user_notify(cfg.user_id), user_id=cfg.user_id)

    # 6. 매도 전략 — user_trade_mode.active_mode 로 전략 결정. 라인/액션 자체 계산
    #    repo 를 넘겨야 SellStrategy 가 유저의 운용모드를 읽는다. 안 넘기면 DEFAULT_MODE 로 굳는다.
    mode_row = repo.get_trade_mode(cfg.user_id)
    log.info("[main] 운용모드 active=%s pending=%s run_state=%s enabled=%s",
             mode_row.get("active_mode"), mode_row.get("pending_mode"),
             mode_row.get("run_state"), mode_row.get("enabled_flag"))
    try:
        strategy = SellStrategy(engine, cfg.user_id, repo=repo)
    except UnsupportedModeError as e:
        # 미구현 모드로 설정된 채 기동됐다. 판정 없이 도는 것이 가장 위험하므로 아예 시작하지 않는다.
        # (전략이 없으면 손절/익절 라인이 안 잡혀 보유분이 무방비로 방치된다)
        log.error("[main] %s → worker 를 시작하지 않습니다. "
                  "화면에서 구현된 모드로 되돌리거나 해당 전략을 구현하세요.", e)
        try:
            repo.insert_worker_log(cfg.user_id, "boot", "ERROR", f"미구현 모드로 기동 중단: {e}")
            notifier.send(f"[worker 기동 중단] 운용모드 {e.mode} 미구현",
                          f"⚠️ 운용모드 <b>{e.mode}</b> 의 전략이 구현되지 않아 worker 를 시작하지 못했습니다.\n"
                          f"자동매매가 동작하지 않습니다. 화면에서 모드를 되돌려 주세요.")
        except Exception:  # noqa: BLE001  (알림 실패로 종료 경로를 막지 않는다)
            pass
        return

    # 매매정지(HALT) 안전망: 전략의 현재 모드를 Broker 주문 경로에 연결한다(장중 전환도 즉시 반영).
    #   HALT 는 신규 매수만 막는다 — 보유분 매도(손절·익절·트레일링·수기 지정가)는 허용.
    broker.set_trading_gate(lambda side: side != "BUY" or not strategy.halted)
    if strategy.halted:
        log.warning("[main] 매매정지(HALT) 상태로 기동 — 신규 매수 없이 보유분 매도 감시만 수행")
        try:
            repo.insert_worker_log(cfg.user_id, "boot", "INFO", "매매정지(HALT) 상태로 기동 — 신규 매수 정지, 보유분 매도 감시")
            notifier.send("[worker 기동] 매매정지(HALT)",
                          "⏸ 매매정지 상태로 worker 가 시작됐습니다.\n"
                          "신규 매수는 하지 않고, 보유 종목의 손절·익절·트레일링 매도만 계속합니다.")
        except Exception:  # noqa: BLE001  (알림 실패로 기동을 막지 않는다)
            pass

    # 7. 모드별 executor. 현재는 RECO 고정 —
    #    다음 단계에서 RUNNER_BY_MODE[strategy.mode] 팩토리로 대체한다.
    buy = RecoBuyExecutor(cfg, broker, repo, notifier, strategy=strategy)
    sell = RecoSellExecutor(cfg, broker, repo, notifier, strategy=strategy)

    # 부팅 시 실제 계좌 예수금 확인 + DB user_wallet 대조/동기화 + 보유종목 표시
    _boot_balance_check(cfg, broker, repo)

    # 부팅 시 worker 자기 포지션만 계좌와 대조(수량 보정 / 외부청산 정리).
    # 수동매수 보유종목은 흡수하지 않는다.
    _reconcile_positions(cfg, broker, repo)

    # ── 체결통보 구독 (이벤트 드리븐) ────────────────────────────────
    #   worker 가 낸 주문 → broker 가 주문번호로 라우팅해 각 executor 의 _on_late_fill 로 보낸다.
    #   worker 가 내지 않은 주문(HTS/MTS 등 타채널) → 아래 _on_external_fill 로 온다.
    #     체결통보(H0STCNI0)는 계좌 단위 구독이라 사용자가 직접 낸 주문의 체결도 들어온다.
    #     이걸 받아 즉시 계좌를 재조회하면 user_wallet·user_holdings 가 폴링 주기(수십 초)를
    #     기다리지 않고 갱신된다.
    #   ※ 통보는 연달아 오므로 throttle 이 없으면 체결 1건마다 KIS 조회가 폭주한다.
    _EXT_SYNC_MIN_GAP = 2.0          # 외부체결 동기화 최소 간격(초)
    _ext_sync_at = [0.0]             # 클로저에서 갱신하려고 리스트로 감쌈

    def _on_external_fill(symbol, order_no, qty, price):
        now = time.monotonic()
        if now - _ext_sync_at[0] < _EXT_SYNC_MIN_GAP:
            return
        _ext_sync_at[0] = now
        try:
            # sell_executor=sell: 이 계좌에 방금 잡힌 체결이 worker 가 모르는(HTS/MTS)
            # 신규 보유 종목이면 즉시 trade_worker_position 에 편입 + 실시간 감시 시작.
            reconcile_wallet(broker, repo, cfg.user_id, sync=True, tag="외부체결", sell_executor=sell)
            log.info("[외부체결] %s qty=%s price=%s order=%s → 계좌 즉시 동기화",
                     symbol, qty, price, order_no)
        except Exception as e:  # noqa: BLE001
            log.warning("[외부체결] 계좌 동기화 실패 %s: %s", symbol, e)

    broker.start_fill_tracking(on_event=sell._on_execution, on_unknown=_on_external_fill)

    # 매도: 실시간 시세 소켓 구독 시작
    sell.start()

    # 매수: 09:00 cron (개장 시 일봉 SELL 정리 → 매수)
    scheduler = BackgroundScheduler(timezone=timezone("Asia/Seoul"))

    # 매수 라운드 상호배제 — 08:00 프리마켓 · 09:00 개장 · 장중 실시간 라운드가 같은 BuyExecutor
    # 인스턴스(라운드 캐시·최우선타겟 상태)를 쓰므로 동시에 돌면 안 된다. 스케줄러 job 은 서로 다른
    # 스레드에서 돌 수 있다. 실시간 라운드는 락이 잡혀 있으면 기다리지 않고 이번 폴링을 건너뛴다.
    _buy_lock = threading.Lock()

    def _open_routine():
        # 장 개시(개장일) 확인 — 주말 제외 + KIS 휴장일 API(opnd_yn).
        # 휴장이면 라인 재계산/매도/매수 전체를 건너뛴다(개장일에만 루틴 수행).
        now_kst = datetime.now(_KST)
        if now_kst.weekday() >= 5:   # 5=토, 6=일
            log.info("[개장] 주말(%s) → 루틴 skip", now_kst.strftime("%Y-%m-%d"))
            return
        trading = broker.is_trading_day()
        if trading is False:
            log.info("[개장] 휴장일(%s) → 루틴 skip", now_kst.strftime("%Y-%m-%d"))
            return
        if trading is None:
            log.warning("[개장] 개장일 확인 실패 → 평일이므로 진행")
        try:
            # 매수/매도 판정 전에 설정을 강제로 다시 읽는다. **_poll_settings 에 맡기면 안 된다.**
            #   폴링은 _POLL_START_HOUR(08시) 게이트 때문에 08시 전에는 즉시 return 하고,
            #   매수 cron 은 08:00:00 정각이라 첫 유효 폴링이 매수보다 늦게 도는 레이스가 있다.
            #   (2026-08-07 실제 사고: 08:00:00 매수가 기본 정렬로 나가고
            #    08:00:35 에야 설정이 로드돼 유저의 reco_buy_order 가 반영되지 않았다)
            sell.apply_settings_change()
            # 개장 직후는 잔고 조회가 가장 신선한 시점이다 — 여기서 계좌와 한 번 대조해
            # 계좌에 없는 좀비 HOLDING 을 닫는다. 예전엔 이 대조가 **부팅 때만** 돌아서,
            # 재기동 없이 하루가 넘어가면 사용자가 HTS 로 수기매도한 종목이 HOLDING 으로
            # 남아 allow_buy() 의 1포지션 카운트를 먹고 신규매수를 막았다
            # (2026-09-29 user_id=3 032580 / 2026-10-01 user_id=1 018000).
            # reload_positions 보다 **먼저** 불러야 닫힌 행이 감시 대상으로 안 들어온다.
            _reconcile_positions(cfg, broker, repo)
            sell.reload_positions()      # HOLDING 포지션 재적재(감시 대상 갱신)
            sell.refresh_positions()     # 모드 전략으로 라인/액션 재계산 + SELL이면 즉시 매도
            with _buy_lock:
                buy.run()                # 매수
            # 매수는 이 루틴의 마지막이라, 여기서 다시 적재하지 않으면 당일 산 종목이
            # sell 의 감시 대상(positions)·소켓 구독에 들어가지 않는다.
            # → 진입 당일 하루 종일 손절/익절이 돌지 않는 사각지대가 생긴다.
            # reset_sold=False: 위 refresh 에서 이미 판 종목의 _sold 마킹을 지우지 않는다.
            sell.reload_positions(reset_sold=False)
        except Exception as e:  # noqa: BLE001
            log.exception("개장 루틴 실패: %s", e)

    # ※ CronTrigger 에 timezone 을 반드시 명시할 것.
    #   APScheduler 3.x 의 BaseScheduler._create_trigger 는 "이미 생성된 trigger 인스턴스"를
    #   그대로 반환한다(=scheduler.timezone 을 주입하지 않는다). timezone 이 주입되는 건
    #   add_job(func, 'cron', hour=..) 처럼 문자열 alias 로 넘겼을 때뿐이다.
    #   따라서 여기서 생략하면 CronTrigger 는 get_localzone() = 컨테이너 TZ(UTC) 로 떨어져
    #   09:00 이 09:00 UTC(=18:00 KST) 로 돌아 "장운영시간이 아닙니다"(KIOK0320) 가 난다.
    scheduler.add_job(_open_routine,
                      CronTrigger(hour=cfg.buy_hour, minute=cfg.buy_minute, timezone=_KST),
                      id="open_routine", max_instances=1)
    log.info("개장 루틴 등록: 매일 %02d:%02d (KST) · 주말/휴장일 skip",
             cfg.buy_hour, cfg.buy_minute)

    # ── NXT 프리마켓 선매수 라운드 (08:00) ──────────────────────────
    #   넥스트레이드 프리마켓은 08:00~08:50, **지정가 호가만** 허용한다.
    #   매수만 수행한다. 매도(라인 재계산·즉시매도)는 09:00 루틴에 그대로 둔다 —
    #   보유종목이 KRX 전용이면 이 시간대 매도 주문이 '장운영시간이 아닙니다'로 실패한다.
    def _premarket_routine():
        now_kst = datetime.now(_KST)
        if now_kst.weekday() >= 5:
            return
        trading = broker.is_trading_day()
        if trading is False:
            log.info("[프리마켓] 휴장일(%s) → skip", now_kst.strftime("%Y-%m-%d"))
            return
        try:
            # 개장 루틴과 동일하게, 매수 직전 설정 강제 재로드 (위 _open_routine 주석 참조).
            # 프리마켓은 targets[0] 하나만 보므로 정렬이 틀리면 아예 다른 종목을 산다.
            sell.apply_settings_change()
            with _buy_lock:
                buy.run(premarket=True)
            sell.reload_positions(reset_sold=False)   # 프리마켓 체결분 즉시 감시 등록
        except Exception as e:  # noqa: BLE001
            log.exception("프리마켓 루틴 실패: %s", e)

    if cfg.nxt_premarket:
        scheduler.add_job(_premarket_routine,
                          CronTrigger(hour=cfg.nxt_buy_hour, minute=cfg.nxt_buy_minute,
                                      timezone=_KST),
                          id="premarket_routine", max_instances=1)
        log.info("NXT 프리마켓 매수 등록: 매일 %02d:%02d (KST) · 지정가(전일종가+%s%%) · 1위가 NXT 대상일 때만",
                 cfg.nxt_buy_hour, cfg.nxt_buy_minute, cfg.nxt_limit_slip_pct)
    else:
        log.info("NXT 프리마켓 매수 비활성(NXT_PREMARKET=false)")

    # ── 세션 종료 시 고점(peak_high) flush ──────────────────────────
    #   장중에는 SellExecutor 가 소켓 체결가로 peak_high 를 메모리에서만 갱신한다
    #   (틱마다 DB UPDATE 를 하면 부하가 감당되지 않는다).
    #   세션이 닫히는 시점에 1회 저장해 다음날 reload_positions 가 이어받게 한다.
    #     · 15:31 : KRX 정규장(15:30) 마감 직후 — 중간 저장 체크포인트
    #     · 20:01 : NXT·KRX 애프터마켓(20:00) 마감 직후 — 최종 확정
    #   2026-09-14 KRX애프터마켓 신설로 KRX 전용 종목도 20:00까지 peak_high 가 계속
    #   갱신될 수 있어, 15:31 은 더 이상 "KRX 전용 종목의 당일 확정"이 아니다 — 그냥 중간
    #   체크포인트일 뿐이고, 진짜 확정은 두 세션 다 닫히는 20:01 이다.
    #   두 job 모두 전 종목을 훑지만 flush_peaks 는 dirty 로 표시된 종목만 쓰므로
    #   15:31 에 저장된 종목은 20:01 에 중복 저장되지 않는다(그 사이 고점 갱신분만 저장) —
    #   이 멱등성 덕분에 로직 변경 없이 코멘트 정정만으로 충분하다.
    def _flush_peaks(tag: str):
        now_kst = datetime.now(_KST)
        if now_kst.weekday() >= 5:
            return
        if not _is_trading_day_cached(now_kst):
            return
        try:
            sell.flush_peaks(tag)
        except Exception as e:  # noqa: BLE001
            log.exception("고점 flush(%s) 실패: %s", tag, e)

    scheduler.add_job(lambda: _flush_peaks("정규장마감(중간저장)"),
                      CronTrigger(hour=15, minute=31, timezone=_KST),
                      id="peak_flush_krx", max_instances=1)
    scheduler.add_job(lambda: _flush_peaks("애프터마켓마감(최종확정)"),
                      CronTrigger(hour=20, minute=1, timezone=_KST),
                      id="peak_flush_nxt", max_instances=1)
    log.info("고점 flush 등록: 15:31(중간) / 20:01(최종) (KST) · 주말·휴장일 skip")

    # 계좌 예수금·보유종목 주기 갱신 (기본 10초). WALLET_POLL_SEC<=0 이면 비활성.
    #   reconcile_wallet: 실제 KIS 계좌 조회 → user_wallet(예수금·보유평가·총자산) + user_holdings 갱신.
    #   coalesce=True/max_instances=1 : 지연 시 폴링이 밀려 쌓이지 않도록 1건만 유지.
    #   가드: 평일 && 08:00~20:00(KST) && 개장일(휴장 제외)에만 실제 조회.
    #        is_trading_day 는 KIS API 호출이라 날짜별 1회만 조회해 캐시한다.
    _POLL_START_HOUR, _POLL_END_HOUR = 8, 20
    _trading_cache: dict = {}

    def _is_trading_day_cached(now_kst) -> bool:
        ymd = now_kst.strftime("%Y-%m-%d")
        if ymd not in _trading_cache:
            trading = broker.is_trading_day()
            # None(확인 실패)은 평일이므로 진행(fail-open) — 캐시하지 않고 다음에 재시도
            if trading is None:
                return True
            _trading_cache.clear()          # 날짜 넘어가면 이전 캐시 정리
            _trading_cache[ymd] = trading
        return _trading_cache[ymd]

    # ── 실시간 매수 (user_option_reco.realtime_buy=1) ──────────────────
    #   정규장(cfg.realtime_buy_start~end) 중 계좌 보유가 0종목이 되면 **가장 최신 매수타겟**
    #   (장중 갱신 배치가 돌았으면 오늘 목록, 아니면 전날 최종 목록)으로 09:00 과 같은 라운드를 연다.
    #     · 당일 손실 매도 종목은 후보에서 뺀다(RecoBuyExecutor.pick_candidates).
    #     · 갭 게이트 기준가 = 그 매수타겟의 close(장중 목록이면 배치 조회 시점 가격).
    #     · 하루 횟수 상한 없음. 다만 체결 없이 끝난 라운드(갭 초과·후보 없음)는
    #       cfg.realtime_buy_retry_sec 동안 다시 열지 않는다 — 10초 폴링마다 KIS 시세·매수가능
    #       조회를 반복하지 않기 위해서다.
    _realtime_next_at = [0.0]        # 다음 실시간 라운드 허용 시각(monotonic)

    def _maybe_realtime_buy(now_kst):
        meta = getattr(strategy, "user_meta", None)
        if not meta or int(getattr(meta, "reco_realtime_buy", 0) or 0) != 1:
            return
        if strategy.halted or not buy.supports_realtime():
            return
        hhmm = now_kst.hour * 100 + now_kst.minute
        if not (cfg.realtime_buy_start_hhmm <= hhmm < cfg.realtime_buy_end_hhmm):
            return
        if time.monotonic() < _realtime_next_at[0]:
            return
        # 분산매수(max_slots ≥ 2)여도 실시간 라운드는 **계좌 0종목일 때만** 연다(2026-12-14 설계 기본값 —
        #   백테스트는 다음 날 시가 매수만 가정). 열리면 run() 이 빈 칸 수만큼 산다.
        # 1차: DB 기준(값싼 조회). worker 포지션이 하나라도 있거나 직전 폴링 스냅샷에 보유가 있으면 끝.
        if repo.get_holding_positions(cfg.user_id) or repo.get_user_holdings(cfg.user_id):
            return
        # 2차: 계좌 실조회로 확정. 조회 실패(None)면 "비었다"고 단정할 수 없으므로 사지 않는다.
        holdings = broker.account_holdings()
        if holdings is None:
            log.warning("[실시간매수] 계좌 보유 조회 실패 → 이번 폴링 skip")
            return
        if any(Decimal(str(h.get("qty") or 0)) > 0 for h in holdings):
            return
        if not _buy_lock.acquire(blocking=False):
            return
        try:
            _realtime_next_at[0] = time.monotonic() + cfg.realtime_buy_retry_sec
            log.info("[실시간매수] 계좌 보유 0종목 → 최신 매수타겟으로 매수 라운드 시작")
            buy.run(realtime=True)
            if buy.last_bought_code:
                # 체결됐으면 곧 보유가 생겨 다음 폴링부터 자연히 멈춘다. 쿨다운은 남겨 둔다 —
                # 체결 직후 잔고 반영이 늦는 사이에 한 번 더 사는 2중 매수를 막는다.
                sell.reload_positions(reset_sold=False)   # 실시간 체결분 즉시 감시 등록
        finally:
            _buy_lock.release()

    def _poll_wallet():
        now_kst = datetime.now(_KST)
        if now_kst.weekday() >= 5:                                  # 주말
            return
        if not (_POLL_START_HOUR <= now_kst.hour < _POLL_END_HOUR):  # 08:00~19:59
            return
        if not _is_trading_day_cached(now_kst):                     # 휴장일
            return
        try:
            # sell_executor=sell: 계좌 실보유 중 worker 미추적 종목(HTS/MTS 등)을
            # trade_worker_position 으로 편입한다 — 편입되면 모드 자동매도 대상이 됨
            # (wallet_sync.py 모듈 docstring 참고).
            reconcile_wallet(broker, repo, cfg.user_id, sync=True, tag="poll", sell_executor=sell)
        except Exception as e:  # noqa: BLE001
            log.warning("[poll] 계좌 갱신 실패: %s", e)
        # 방금 갱신한 계좌 기준으로 "보유 0종목"이면 실시간 매수 라운드를 연다(옵션 사용자만).
        try:
            _maybe_realtime_buy(now_kst)
        except Exception as e:  # noqa: BLE001
            log.exception("[실시간매수] 실패: %s", e)
        # 끝내 체결도 취소도 되지 않은 주문 추적을 정리한다(메모리 누수 방지).
        try:
            broker.sweep_watches()
        except Exception as e:  # noqa: BLE001
            log.warning("[poll] 체결추적 정리 실패: %s", e)

    if cfg.wallet_poll_sec > 0:
        scheduler.add_job(_poll_wallet, IntervalTrigger(seconds=cfg.wallet_poll_sec),
                          id="wallet_poll", max_instances=1, coalesce=True)
        log.info("계좌 주기 갱신 등록: %d초마다", cfg.wallet_poll_sec)
    else:
        log.info("계좌 주기 갱신 비활성 (WALLET_POLL_SEC=%d)", cfg.wallet_poll_sec)

    # ── 설정(user_option_reco) 변경 감지 ──────────────────────────────
    #  worker 는 데몬이라 부팅 시 configure() 한 파라미터가 그대로 굳는다.
    #  이 폴링이 없으면 화면에서 매도 조건을 바꿔도 재기동 전까지 반영되지 않는다.
    #  단일 행 SELECT 1건이라 60초 주기면 부하는 사실상 0.
    #  KIS 조회는 하지 않는다(라인은 메모리 값으로 재계산) → 장중에 돌아도 안전.
    def _poll_settings():
        now_kst = datetime.now(_KST)
        if now_kst.weekday() >= 5:
            return
        if not (_POLL_START_HOUR <= now_kst.hour < _POLL_END_HOUR):
            return
        if not _is_trading_day_cached(now_kst):
            return
        try:
            sell.apply_settings_change()
        except Exception as e:  # noqa: BLE001
            log.warning("[poll] 설정 반영 실패: %s", e)

    if cfg.settings_poll_sec > 0:
        scheduler.add_job(_poll_settings, IntervalTrigger(seconds=cfg.settings_poll_sec),
                          id="settings_poll", max_instances=1, coalesce=True)
        log.info("설정 변경 감지 등록: %d초마다", cfg.settings_poll_sec)
    else:
        log.info("설정 변경 감지 비활성 (SETTINGS_POLL_SEC=%d) → 변경은 재기동 후 반영",
                 cfg.settings_poll_sec)

    # ── 수동 매수 ─────────────────────────────────────────────────────
    #  화면 요청을 짧은 주기로 확인해 바로 주문한다(manual_buy.py). 매매정지(HALT)여도 돈다.
    #  휴장일 판단은 요청이 있을 때만 하고, 휴장일 요청은 주문 없이 거부한다.
    manual_buy = ManualBuyExecutor(cfg, broker, repo, sell, notifier)
    manual_buy.recover_after_boot()

    def _poll_manual_buy():
        now_kst = datetime.now(_KST)
        if now_kst.weekday() >= 5 or not (_POLL_START_HOUR <= now_kst.hour <= _POLL_END_HOUR):
            return
        manual_buy.poll(now_kst, lambda: _is_trading_day_cached(now_kst))

    if cfg.manual_buy_poll_sec > 0:
        scheduler.add_job(_poll_manual_buy, IntervalTrigger(seconds=cfg.manual_buy_poll_sec),
                          id="manual_buy_poll", max_instances=1, coalesce=True)
        log.info("수동 매수 확인 등록: %d초마다", cfg.manual_buy_poll_sec)

    scheduler.start()
    for j in scheduler.get_jobs():
        log.info("스케줄러 job=%s · trigger=%s · 다음 실행=%s",
                 j.id, j.trigger, j.next_run_time)

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    log.info("trade_worker 대기 (Ctrl+C 로 종료)")
    _stop.wait()

    scheduler.shutdown(wait=False)

    # 종료 직전 고점 flush — 배포·재시작이 장중에 일어나도 당일 고점을 잃지 않는다.
    try:
        sell.flush_peaks("종료")
    except Exception as e:  # noqa: BLE001
        log.warning("종료 시 고점 flush 실패: %s", e)

    log.info("trade_worker 종료")


if __name__ == "__main__":
    main()
