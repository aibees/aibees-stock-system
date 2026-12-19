"""
trade_worker DB 접근 계층 (메인 DAO 와 독립, raw SQL).
※ trade_sell_target_stock 와 완전 분리. worker 매수/매도 포지션은 trade_worker_position 사용.

읽기:
  - get_latest_buy_target_ymd / get_buy_targets(ymd) : trade_buy_target_stock (공용 추천)
  - get_holding_positions / get_holding_one          : trade_worker_position status='HOLDING'
  - get_wallet_balance(user_id)                      : user_wallet
쓰기:
  - open_position / open_position_if_absent / update_position_state / close_position : trade_worker_position
  - set_wallet_balance / set_wallet_snapshot / replace_holdings : user_wallet / user_holdings
    (user_balance=매수가능금액, deposit=예수금 — 서로 다른 값이다)
  - insert_trade_log / insert_worker_log             : trade_log / trade_worker_log

매도 수기등록(모드 무관, sql/08_manual_sell_order_ddl.sql + 09_manual_sell_multi_ddl.sql):
  - get_user_holdings(전체) / get_user_holding(단건)  : user_holdings 조회
    (등록 가능 여부 판단 — worker 매수분(trade_worker_position) 여부와 무관하게
    계좌 실보유만 있으면 등록할 수 있어야 하므로 이 테이블을 직접 본다.)
  - get_active_manual_sells / get_manual_sells / get_manual_sell_by_id /
    insert_manual_sell / cancel_manual_sell / complete_manual_sell
                                                       : trade_worker_manual_sell
    (2026-08-21 다건화: PK가 (user_id, stock_code) → surrogate id 로 바뀌어
    종목당 여러 건(지정가 사다리) 동시 등록을 허용한다 — upsert_manual_sell/
    get_manual_sell(단일)/get_latest_manual_sell 은 폐기.)
"""
import logging
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Optional

from pytz import timezone
from sqlalchemy import text

from stock_shared.db.contextManager import get_session

log = logging.getLogger("trade_worker.repo")
_KST = timezone("Asia/Seoul")


# ──────────────────────────────────────────────────────────────────
#  매수타겟 정렬 — 유저별 개인화 (user_option_reco.buy_order)
#
#  구현은 stock_shared.strategy.buy_order 에 있다.
#  worker 와 화면 시뮬레이션(TradeSimulation)이 **같은 순서**로 종목을 골라야
#  "시뮬 결과와 실제 매수가 다른" 상황이 생기지 않는다. 그래서 규칙을 여기
#  복제하지 않고 shared 한 곳에 둔다. 정렬 항목 추가도 그쪽 ORDER_FIELDS 에서 한다.
#
#  아래 이름들은 기존 import 경로 호환을 위해 re-export 한다.
# ──────────────────────────────────────────────────────────────────
from stock_shared.strategy.buy_order import (  # noqa: E402,F401
    ORDER_FIELDS as _ORDER_FIELDS,
    DEFAULT_BUY_ORDER,
    parse_buy_order,
    make_buy_order_key,
    describe_buy_order,
)


class Repository:
    # ── 읽기 ────────────────────────────────────────────────────────
    def get_latest_buy_target_ymd(self, min_ymd: str | None = None) -> str | None:
        """조회 창 하한(min_ymd) 안에서 가장 최신 매수타겟 ymd.
        오래된(직전 영업일 이전) 추천을 잡지 않도록 하한을 둔다.
        min_ymd 지정: 그 값을 하한으로 사용(보통 broker.prev_trading_day 직전영업일).
        미지정: KST 요일 heuristic fallback(월요일 today-4 / 그 외 today-2).
        (ymd 는 YYYYMMDD 문자열)."""
        if not min_ymd:
            now = datetime.now(_KST)
            lookback = 4 if now.weekday() == 0 else 2   # 0=월
            min_ymd = (now - timedelta(days=lookback)).strftime("%Y%m%d")
        sql = text(
            "SELECT MAX(ymd) AS ymd FROM trade_buy_target_stock WHERE ymd >= :min_ymd"
        )
        with get_session() as s:
            row = s.execute(sql, {"min_ymd": min_ymd}).mappings().first()
        return row["ymd"] if row and row["ymd"] else None

    def get_buy_rank_mode(self) -> str:
        """매수추천 종합순위 방식(공통코드 stock/setting/batch/BUY_RANK_MODE). 매 라운드 읽는다(재시작 불필요).

        WAVE2(기본·행 없음·조회 실패) : 종합순위 = 2파 하락 추세선 돌파 신호 → 신호 종목·최우선타겟만 산다.
        MOMENTUM                       : 이전 방식 → 종합순위가 없으면 score 순으로 폴백(예전 동작).
        """
        try:
            sql = text(
                "SELECT `desc` FROM master_codes WHERE `system` = 'stock' AND source = 'setting' "
                " AND category = 'batch' AND code = 'BUY_RANK_MODE'"
            )
            with get_session() as s:
                row = s.execute(sql).first()
            v = ((row[0] if row else '') or '').strip().upper()
            return v if v in ('WAVE2', 'MOMENTUM') else 'WAVE2'
        except Exception as e:  # noqa: BLE001
            log.warning("[repo] BUY_RANK_MODE 조회 실패 → WAVE2: %s", e)
            return 'WAVE2'

    def get_buy_targets(self, ymd: str, order_spec: str | None = None) -> list[dict]:
        """해당 ymd 추천 전체를 order_spec 순서로 정렬해 반환.

        order_spec: user_option_reco.buy_order (예 "score:desc,volume:desc").
                    None/빈값이면 DEFAULT_BUY_ORDER(= composite_rank_no:asc,score:desc,rank_no:asc).
                    문법·필드 상세는 buy_order.py 의 ORDER_FIELDS 주석 참고.

        ※ 정렬 결과의 **1순위가 곧 매수 종목**이다(BuyExecutor 는 위에서부터
          체결 가능한 첫 종목을 산다. 프리마켓 라운드는 아예 targets[0] 만 본다).
          그래서 적용된 정렬을 로그로 남긴다.

        nxt_flag(master_stock): 'Y'=NXT 대상(통합 라우팅), 그 외=KRX 전용.
        """
        sql = text(
            "SELECT t.ymd, t.stock_code, t.stock_name, t.rate, t.close, "
            "       t.volume, t.score, t.rank_no, t.shape_proba, t.shape_exhaustion, "
            "       t.momentum_composite, t.composite_rank_no, ms.nxt_flag "
            "FROM trade_buy_target_stock t "
            "LEFT JOIN master_stock ms ON ms.stock_code = t.stock_code "
            "WHERE t.ymd = :ymd"
        )
        with get_session() as s:
            rows = [dict(r) for r in s.execute(sql, {"ymd": ymd}).mappings().all()]
        rows.sort(key=make_buy_order_key(order_spec))
        return rows

    # ── 최우선타겟(trade_buy_target_priority) — Home.vue select 로 사용자가 지정.
    #   유저당 1행(전역, 날짜 무관). RecoBuyExecutor 이 정규장 라운드에서 읽고,
    #   라운드가 끝나면(성공/스킵 무관) clear_priority_target 으로 1회성 소비한다.
    #   API 서버 쪽(조회/설정/해제)은 stock_shared.dao.tradeBuyTargetPriorityDao 를
    #   ORM 으로 쓴다 — worker 는 이 파일의 기존 관례(raw SQL)를 그대로 따른다.
    def get_priority_target(self, user_id: int) -> str | None:
        """대기 중인 최우선타겟 종목코드. 없으면 None."""
        sql = text(
            "SELECT stock_code FROM trade_buy_target_priority "
            " WHERE user_id = :uid AND stock_code IS NOT NULL"
        )
        with get_session() as s:
            row = s.execute(sql, {"uid": user_id}).mappings().first()
        return row["stock_code"] if row else None

    def get_priority_fallback(self, stock_code: str, min_ymd: str | None = None) -> dict | None:
        """최우선타겟이 프리미엄 목록(trade_buy_target_stock)에 없을 때 — 눌림목 구간종목(trade_buy_target_wave2),
        그다음 베이직(trade_buy_target_basic) 순으로 **조회 창 하한(min_ymd) 이후 가장 최근** 행을 찾는다(2026-12-20).
        get_buy_targets 와 같은 키의 dict(composite_rank_no 는 None) + source('wave2'|'basic'). 없으면 None."""
        if not min_ymd:
            now = datetime.now(_KST)
            min_ymd = (now - timedelta(days=4 if now.weekday() == 0 else 2)).strftime("%Y%m%d")
        with get_session() as s:
            for source, table in (("wave2", "trade_buy_target_wave2"), ("basic", "trade_buy_target_basic")):
                row = s.execute(text(
                    f"SELECT t.ymd, t.stock_code, t.stock_name, t.rate, t.close, t.volume, t.shape_proba, ms.nxt_flag "
                    # trade_buy_target_wave2.stock_code 는 utf8mb4_0900_ai_ci(다른 표는 general_ci) → 맞춰 비교
                    f"  FROM {table} t LEFT JOIN master_stock ms ON ms.stock_code = t.stock_code COLLATE utf8mb4_general_ci "
                    f" WHERE t.stock_code = :code AND t.ymd >= :min_ymd ORDER BY t.ymd DESC LIMIT 1"
                ), {"code": stock_code, "min_ymd": min_ymd}).mappings().first()
                if row:
                    return {**dict(row), "score": None, "rank_no": None, "shape_exhaustion": None,
                            "momentum_composite": None, "composite_rank_no": None, "source": source}
        return None

    def clear_priority_target(self, user_id: int) -> bool:
        """1회성 소비 처리(stock_code/stock_name → NULL). 대기 중이던 값이
        있었으면 True(로그용) — 없었으면(애초에 지정 안 됨) False."""
        sql = text(
            "UPDATE trade_buy_target_priority "
            "   SET stock_code = NULL, stock_name = NULL "
            " WHERE user_id = :uid AND stock_code IS NOT NULL"
        )
        with get_session() as s:
            result = s.execute(sql, {"uid": user_id})
            s.commit()
            return result.rowcount > 0

    def get_today_loss_exit_codes(self, user_id: int) -> set[str]:
        """오늘 **손실로** 매도(청산)된 종목코드 — 실시간 매수 라운드의 재매수 금지 대상.

        손실 = 매도가 ≤ 매수가. 매도가를 모르면(NULL — 외부청산 추정가 조회 실패 등)
        손실 여부를 알 수 없으므로 보수적으로 금지 쪽에 넣는다. 수익 매도 종목은 다시 살 수 있다.
        exit_at 은 KST naive 로 저장되고 DB 세션 TZ 도 +09:00 이라 CURDATE() 가 KST 오늘이다.
        """
        sql = text(
            "SELECT DISTINCT stock_code FROM trade_worker_position "
            " WHERE user_id = :uid AND exit_at >= CURDATE() "
            "   AND (exit_price IS NULL OR exit_price <= entry_price)"
        )
        with get_session() as s:
            rows = s.execute(sql, {"uid": user_id}).mappings().all()
        return {r["stock_code"] for r in rows}

    # ── worker 전용 포지션 테이블(trade_worker_position) ─────────────
    #   trade_sell_target_stock 와 무관. worker 가 직접 매수한 HOLDING 만 다룬다.
    def get_holding_positions(self, user_id: int, exclude_exclusive: bool = False) -> list[dict]:
        """HOLDING 포지션 목록.

        exclude_exclusive=True 는 **매수 1포지션 카운트 전용**이다.
        exclusive_flag='Y' 는 "이 종목은 보유 중이어도 신규 매수를 막지 않는다"는 뜻일 뿐,
        손절/익절 감시 대상에서 빼겠다는 뜻이 아니다.
        매도 감시(sell_executor)와 부팅 대조(_reconcile_positions)는 반드시 기본값(False)으로
        전량을 봐야 한다. 여기서 걸러버리면 그 종목은 실시간 라인 감시가 꺼져
        손절선 없이 방치되고, 부팅 시 수량 보정·외부청산 정리도 되지 않는다.
        """
        sql = text(
            "SELECT p.position_id, "
            "       p.user_id, "
            "       p.stock_code, "
            "       p.stock_name, "
            "       p.entry_ymd, "
            "       p.entry_price, "
            "       p.entry_atr, "
            "       p.qty AS hold_qty, "
            "       p.bars_held, "
            "       p.peak_close, "
            "       p.peak_high, "
            "       p.bars_since_peak,     "
            "       p.last_check_ymd, "
            "       p.stop_price, "
            "       p.target_price, "
            "       p.trail_line, "
            "       p.action_type,        "
            "       ms.nxt_flag           "
            "  FROM trade_worker_position p"
            "  LEFT JOIN master_stock ms ON ms.stock_code = p.stock_code"
            " WHERE p.user_id = :uid      "
            "   AND p.status = 'HOLDING'  "
            + ("   AND COALESCE(p.exclusive_flag, 'N') != 'Y'" if exclude_exclusive else "")
        )
        with get_session() as s:
            return [dict(r) for r in s.execute(sql, {"uid": user_id}).mappings().all()]

    def get_holding_one(self, user_id: int, stock_code: str) -> dict | None:
        sql = text(
            "SELECT position_id FROM trade_worker_position "
            "WHERE user_id = :uid AND stock_code = :code AND status = 'HOLDING' LIMIT 1"
        )
        with get_session() as s:
            row = s.execute(sql, {"uid": user_id, "code": stock_code}).mappings().first()
        return dict(row) if row else None

    def get_user_notify(self, user_id: int) -> dict:
        """유저 알림 설정: email(user_master) + tele_bot_id/tele_chat_id(user_detail)."""
        sql = text(
            "SELECT m.email, d.tele_bot_id, d.tele_chat_id "
            "FROM user_master m LEFT JOIN user_detail d ON m.user_id = d.user_id "
            "WHERE m.user_id = :uid"
        )
        with get_session() as s:
            row = s.execute(sql, {"uid": user_id}).mappings().first()
        return dict(row) if row else {}

    # ── 운용모드 (user_trade_mode) ──────────────────────────────────
    def get_trade_mode(self, user_id: int) -> dict:
        """유저의 현재 운용모드 상태.

        반환 키:
          active_mode   현재 모드 코드 (없으면 None)
          pending_mode  예약 모드 — 보유분 청산 후 승계될 모드
          run_state     IDLE / ARMED / HOLDING / SWITCH_PENDING
          enabled_flag  자동매매 ON/OFF (Y/N)

        행이 없으면 전부 None/기본값. worker 는 모드를 못 읽어도 죽지 않고
        호출측이 기본 모드로 떨어지도록 한다(부팅 실패보다 낫다).
        """
        sql = text(
            "SELECT active_mode, pending_mode, run_state, enabled_flag "
            "FROM user_trade_mode WHERE user_id = :uid"
        )
        try:
            with get_session() as s:
                row = s.execute(sql, {"uid": user_id}).mappings().first()
        except Exception as e:  # noqa: BLE001  (테이블 미생성 등)
            log.warning("운용모드 조회 실패 user_id=%s: %s", user_id, e)
            return {"active_mode": None, "pending_mode": None,
                    "run_state": None, "enabled_flag": None}
        if not row:
            return {"active_mode": None, "pending_mode": None,
                    "run_state": None, "enabled_flag": None}
        return dict(row)

    def get_wallet_balance(self, user_id: int) -> Decimal:
        sql = text("SELECT user_balance FROM user_wallet WHERE user_id = :uid")
        with get_session() as s:
            row = s.execute(sql, {"uid": user_id}).mappings().first()
        return Decimal(row["user_balance"]) if row and row["user_balance"] is not None else Decimal(0)

    def get_user_holdings(self, user_id: int) -> list[dict]:
        """계좌 실보유(user_holdings) 전체 목록 — 매도 수기등록 화면의 "종목 선택"이
        여기서 고른다(전 종목 검색이 아니라 지금 보유 중인 종목만 노출). qty 내림차순
        정렬은 의미가 없어 stock_code 순으로 반환한다."""
        sql = text(
            "SELECT stock_code, stock_name, qty, avg_price, cur_price, eval_amount, profit "
            "  FROM user_holdings WHERE user_id = :uid ORDER BY stock_code ASC"
        )
        with get_session() as s:
            return [dict(r) for r in s.execute(sql, {"uid": user_id}).mappings().all()]

    def get_user_holding(self, user_id: int, stock_code: str) -> dict | None:
        """계좌 실보유(user_holdings) 단건 조회.

        매도 수기등록 "등록 가능 여부"는 worker 자기매수(trade_worker_position
        HOLDING) 여부로 좁히지 않는다 — user_holdings 는 replace_holdings()가
        실제 계좌 조회 결과로 주기 갱신하는 스냅샷이라, 여기 있으면 채널(worker
        자동매수든 HTS/MTS 수동매수든)과 무관하게 "지금 보유 중"이라는 뜻이다.
        등록 자체는 이 테이블만 보고 허용하고, 실시간 감시(구독) 편입은 여전히
        wallet_sync.reconcile_wallet 의 주기 폴링(WALLET_POLL_SEC)에 맡긴다
        (sell_executor.reload_manual_sells 참고 — 아직 trade_worker_position 에
        없으면 다음 폴링까지 감시만 지연될 뿐, 등록 자체를 막지 않는다)."""
        sql = text(
            "SELECT stock_code, stock_name, qty, avg_price, cur_price "
            "  FROM user_holdings WHERE user_id = :uid AND stock_code = :code"
        )
        with get_session() as s:
            row = s.execute(sql, {"uid": user_id, "code": stock_code}).mappings().first()
        return dict(row) if row else None

    # ── 쓰기 ────────────────────────────────────────────────────────
    def set_wallet_balance(self, user_id: int, balance: Decimal) -> None:
        sql = text("UPDATE user_wallet SET user_balance = :bal, updated_at = :now WHERE user_id = :uid")
        with get_session() as s:
            s.execute(sql, {"bal": str(balance), "now": datetime.now(), "uid": user_id})
            s.commit()

    def set_wallet_snapshot(self, user_id: int, cash=None, stock_amount=None, total_asset=None,
                            deposit=None) -> None:
        """user_wallet 스냅샷 갱신. None 인 항목은 건드리지 않음.

        cash    → user_balance : 매수가능금액(nrcvb_buy_amt). 매수 판단/예산 산정 기준.
        deposit → deposit      : 예수금(ord_psbl_cash). 표시 전용 — 매수 로직에 쓰지 말 것.
        증거금징수율·미체결 주문 때문에 두 값은 서로 다르다(broker.AccountCash 참고).
        """
        sets = ["updated_at = :now"]
        params = {"uid": user_id, "now": datetime.now()}
        if cash is not None:
            sets.append("user_balance = :cash")
            params["cash"] = str(cash)
        if deposit is not None:
            sets.append("deposit = :deposit")
            params["deposit"] = str(deposit)
        if stock_amount is not None:
            sets.append("stock_amount = :st")
            params["st"] = str(stock_amount)
        if total_asset is not None:
            sets.append("total_asset = :tot")
            params["tot"] = str(total_asset)
        sql = text(f"UPDATE user_wallet SET {', '.join(sets)} WHERE user_id = :uid")
        with get_session() as s:
            s.execute(sql, params)
            s.commit()

    def replace_holdings(self, user_id: int, holdings: list) -> None:
        """user_holdings 를 실제 보유종목으로 전량 교체(snapshot). 부팅/체결 시 호출."""
        del_sql = text("DELETE FROM user_holdings WHERE user_id = :uid")
        ins_sql = text(
            "INSERT INTO user_holdings "
            "(user_id, stock_code, stock_name, qty, avg_price, cur_price, eval_amount, profit, updated_at) "
            "VALUES (:uid, :code, :name, :qty, :avg, :cur, :eval, :profit, :now)"
        )
        now = datetime.now()
        with get_session() as s:
            s.execute(del_sql, {"uid": user_id})
            for h in (holdings or []):
                s.execute(ins_sql, {
                    "uid": user_id,
                    "code": h["symbol"],
                    "name": h.get("name") or "",
                    "qty": str(h["qty"]),
                    "avg": str(h["avg_price"]),
                    "cur": str(h["cur_price"]),
                    "eval": str(h["eval_amount"]),
                    "profit": str(h["profit"]),
                    "now": now,
                })
            s.commit()

    def open_position(self, user_id: int, stock_code: str, stock_name: str,
                      entry_price: Decimal, qty: Decimal, entry_atr: Decimal = Decimal(0)) -> None:
        """worker 매수 체결 → trade_worker_position 에 HOLDING 신규 등록.
        entry_ymd/entry_at = 실제 매수 체결일. peak 는 진입가로 초기화, bars_held=0."""
        sql = text(
            """
            INSERT INTO trade_worker_position
                (user_id, stock_code, stock_name, entry_ymd, entry_at, entry_price, entry_atr,
                 qty, bars_held, peak_close, peak_high, bars_since_peak,
                 action_type, status, created_at, updated_at)
            VALUES
                (:uid, :code, :name, :eymd, :now, :eprice, :eatr,
                 :qty, 0, :eprice, :eprice, 0,
                 'HOLD', 'HOLDING', :now, :now)
            """
        )
        now = datetime.now()
        with get_session() as s:
            s.execute(sql, {
                "uid": user_id, "code": stock_code, "name": stock_name,
                "eymd": now.strftime("%Y%m%d"), "now": now,
                "eprice": str(entry_price), "eatr": str(entry_atr), "qty": str(qty),
            })
            s.commit()

    def open_position_if_absent(self, user_id: int, stock_code: str, stock_name: str,
                                entry_price: Decimal, qty: Decimal,
                                entry_atr: Decimal = Decimal(0),
                                exclusive_flag: str = "Y") -> bool:
        """이미 HOLDING 포지션이 있으면 아무것도 안 하고 False. 없으면 신규 등록 후 True.

        wallet_sync.reconcile_wallet 이 **계좌 실보유(user_holdings) 중 worker 가
        추적하지 않는 종목**(HTS/MTS 등 타채널 매수분 포함)을 흡수할 때 쓴다
        (2026-08-21, §11.4 대체 구현). 존재 확인 + 삽입을 한 SQL(INSERT ... SELECT
        ... WHERE NOT EXISTS)로 묶어 레이스를 줄이지만, user_id+stock_code+status
        유니크 제약이 없어 완전한 원자성 보장은 아니다 — 편입은 폴링 주기(수십 초)
        당 한 번뿐이라 실질 위험은 낮다. mode_note='EXTERNAL_ABSORBED' 로 worker 가
        직접 산 게 아님을 남긴다.

        exclusive_flag 기본값 'Y': 이 포지션은 BaseBuyExecutor.allow_buy() 의
        "1포지션 원칙" 카운트에서 제외된다(get_holding_positions(exclude_exclusive=True)
        가 걸러냄). 그렇지 않으면(기본값 없이 NULL) 계좌에 있던 종목이 편입되는
        순간 worker 의 자기 자동매수(09:00 cron)가 그 종목이 팔릴 때까지 전부
        멈춘다 — 흡수는 매도 감시 목적이지 매수 정지를 의도한 게 아니므로 기본
        'Y' 로 매수 카운트에서 뺀다. 매도 감시(get_holding_positions 기본 False)는
        exclusive_flag 와 무관하게 항상 전량을 보므로 이 값과 상관없이 그대로 걸린다.
        """
        sql = text(
            """
            INSERT INTO trade_worker_position
                (user_id, stock_code, stock_name, entry_ymd, entry_at, entry_price, entry_atr,
                 qty, bars_held, peak_close, peak_high, bars_since_peak,
                 action_type, status, mode_note, exclusive_flag, created_at, updated_at)
            SELECT :uid, :code, :name, :eymd, :now, :eprice, :eatr,
                   :qty, 0, :eprice, :eprice, 0,
                   'HOLD', 'HOLDING', 'EXTERNAL_ABSORBED', :exclusive, :now, :now
            FROM DUAL
            WHERE NOT EXISTS (
                SELECT 1 FROM trade_worker_position
                WHERE user_id = :uid AND stock_code = :code AND status = 'HOLDING'
            )
            """
        )
        now = datetime.now()
        with get_session() as s:
            result = s.execute(sql, {
                "uid": user_id, "code": stock_code, "name": stock_name,
                "eymd": now.strftime("%Y%m%d"), "now": now,
                "eprice": str(entry_price), "eatr": str(entry_atr), "qty": str(qty),
                "exclusive": exclusive_flag,
            })
            s.commit()
            return (result.rowcount or 0) > 0

    def update_position_state(self, user_id: int, stock_code: str, state: dict) -> None:
        """일별 갱신: 추적값(peak/bars) + 매도라인(stop/target/trail) + action 갱신. HOLDING 만."""
        cols = {
            "bars_held": "bars_held", "peak_close": "peak_close", "peak_high": "peak_high",
            "bars_since_peak": "bars_since_peak", "last_check_ymd": "last_check_ymd",
            "stop_price": "stop_price", "target_price": "target_price", "trail_line": "trail_line",
            "action_type": "action_type", "profit_pct": "profit_pct", "sell_reason": "sell_reason",
            "entry_atr": "entry_atr",
        }
        sets, params = ["updated_at = :now"], {"now": datetime.now(), "uid": user_id, "code": stock_code}
        for key, col in cols.items():
            if key in state and state[key] is not None:
                sets.append(f"{col} = :{key}")
                params[key] = str(state[key]) if not isinstance(state[key], (int, str)) else state[key]
        sql = text(
            f"UPDATE trade_worker_position SET {', '.join(sets)} "
            f"WHERE user_id = :uid AND stock_code = :code AND status = 'HOLDING'"
        )
        with get_session() as s:
            s.execute(sql, params)
            s.commit()

    def update_position_qty(self, user_id: int, stock_code: str, qty: Decimal) -> None:
        """보유수량 갱신(부팅 대사 등 실제 수량과 맞출 때). HOLDING 만."""
        sql = text(
            "UPDATE trade_worker_position SET qty = :qty, updated_at = :now "
            "WHERE user_id = :uid AND stock_code = :code AND status = 'HOLDING'"
        )
        with get_session() as s:
            s.execute(sql, {"qty": str(qty), "now": datetime.now(), "uid": user_id, "code": stock_code})
            s.commit()

    def add_position_qty(self, user_id: int, stock_code: str, delta_qty: Decimal,
                         fill_price: Decimal) -> None:
        """매수 잔량이 뒤늦게 체결 → 보유수량 증분 + 평단가 재계산. HOLDING 만.

        동기 창(wait_fill) 밖에서 도착한 체결통보를 반영하는 경로다.
        평단가는 (기존평가금액 + 이번체결금액) / 총수량 으로 가중평균한다.
        진입가가 바뀌면 손절/익절 라인의 기준도 바뀌므로, 호출측에서 라인 재계산이 필요하다.
        """
        sql = text(
            """
            UPDATE trade_worker_position
            SET entry_price = (entry_price * qty + :px * :dqty) / (qty + :dqty),
                qty = qty + :dqty,
                updated_at = :now
            WHERE user_id = :uid AND stock_code = :code AND status = 'HOLDING'
              AND qty + :dqty > 0
            """
        )
        with get_session() as s:
            s.execute(sql, {"dqty": str(delta_qty), "px": str(fill_price),
                            "now": datetime.now(), "uid": user_id, "code": stock_code})
            s.commit()

    def reduce_position(self, user_id: int, stock_code: str, exit_price: Decimal,
                        filled_qty: Decimal, reason: str) -> Decimal:
        """부분 매도 → 보유수량 차감. 남은 수량을 반환한다.

        잔량이 0 이 되면 close_position 과 동일하게 SOLD 로 종료한다.
        pnl 은 이번 체결분의 실현손익을 **누적 가산**한다(부분 매도가 여러 번 나뉘어도 합산).
        entry_price 는 건드리지 않는다 — 매도는 평단가를 바꾸지 않는다.

        반환: 차감 후 잔여수량. 포지션이 없으면 Decimal(0).
        """
        with get_session() as s:
            row = s.execute(
                text("SELECT qty FROM trade_worker_position "
                     "WHERE user_id = :uid AND stock_code = :code AND status = 'HOLDING'"),
                {"uid": user_id, "code": stock_code},
            ).mappings().first()
            if not row:
                return Decimal(0)

            now = datetime.now()
            remain = Decimal(str(row["qty"] or 0)) - Decimal(str(filled_qty))
            if remain <= 0:
                # 전량 소진 → 종료. pnl 은 이번 체결분까지 누적해서 확정.
                # qty 는 건드리지 않는다 — close_position 과 동일하게 두어 HALT 동작을 보존한다
                # (SOLD 행의 qty = 마지막 보유수량. 매수 총량은 trade_log 로 추적한다).
                s.execute(
                    text("""
                        UPDATE trade_worker_position
                        SET status = 'SOLD', exit_at = :now, exit_price = :xprice,
                            exit_reason = :reason,
                            pnl = COALESCE(pnl, 0) + (:xprice - entry_price) * :fqty,
                            updated_at = :now
                        WHERE user_id = :uid AND stock_code = :code AND status = 'HOLDING'
                    """),
                    {"now": now, "xprice": str(exit_price), "reason": (reason or "")[:45],
                     "fqty": str(filled_qty), "uid": user_id, "code": stock_code},
                )
                s.commit()
                return Decimal(0)

            # 잔량 있음 → HOLDING 유지, 실현손익만 누적
            s.execute(
                text("""
                    UPDATE trade_worker_position
                    SET qty = :remain,
                        pnl = COALESCE(pnl, 0) + (:xprice - entry_price) * :fqty,
                        exit_price = :xprice, exit_reason = :reason, updated_at = :now
                    WHERE user_id = :uid AND stock_code = :code AND status = 'HOLDING'
                """),
                {"remain": str(remain), "xprice": str(exit_price), "fqty": str(filled_qty),
                 "reason": (reason or "")[:45], "now": now,
                 "uid": user_id, "code": stock_code},
            )
            s.commit()
            return remain

    def close_position(self, user_id: int, stock_code: str, exit_price: Optional[Decimal],
                       filled_qty: Optional[Decimal], reason: str) -> None:
        """매도 체결 → status=SOLD + 청산정보/실현손익 기록(이력으로 남김).

        exit_price=None  청산가를 모르는 경우. exit_price/pnl 을 **NULL 로 남긴다.**
            0 을 넣으면 "0원에 팔아 전액 손실" 로 읽히고, pnl=0 은 "손익 없음" 과
            구분되지 않아 수익률 집계가 조용히 왜곡된다. 모르면 모른다고 남긴다.
        filled_qty=None  포지션에 기록된 보유수량(qty)을 그대로 쓴다.
            외부청산(EXTERNAL_CLOSED)처럼 "얼마나 팔렸는지" 를 호출부가 모르는 경우,
            전량 청산된 것이므로 포지션 수량이 곧 청산 수량이다.
            예전엔 이 자리에 Decimal(0) 을 넘겨서 pnl=(x-entry)*0=0 이 되어
            외부청산 33건의 손익이 통째로 버려지고 있었다(2026-10-03 발견).

        ※ EXTERNAL_CLOSED 의 청산가는 "탐지 시점의 현재가" 라 실제 체결가가 아니다.
          exit_reason 으로 구분되므로, 정확한 실현손익만 필요한 집계에서는
          exit_reason <> 'EXTERNAL_CLOSED' 로 걸러 쓰면 된다.
        """
        sql = text(
            """
            UPDATE trade_worker_position
            SET status = 'SOLD', exit_at = :now, exit_price = :xprice, exit_reason = :reason,
                pnl = CASE WHEN :xprice IS NULL THEN NULL
                           ELSE (:xprice - entry_price) * COALESCE(:fqty, qty) END,
                updated_at = :now
            WHERE user_id = :uid AND stock_code = :code AND status = 'HOLDING'
            """
        )
        with get_session() as s:
            s.execute(sql, {
                "now": datetime.now(),
                "xprice": None if exit_price is None else str(exit_price),
                "reason": (reason or "")[:45],
                "fqty": None if filled_qty is None else str(filled_qty),
                "uid": user_id, "code": stock_code,
            })
            s.commit()

    # ── 매도 수기등록(지정가, 모드 무관) ──────────────────────────────
    #   trade_worker_manual_sell. 등록되면 sell_executor 가 그 종목의 모드
    #   자동 매도 rule(stop/target/trail·일봉 신호)을 보지 않고 sell_price
    #   도달 여부만으로 매도한다(BaseSellExecutor 공통 코드, 모드 무관).
    #
    #   2026-08-21 다건화(09_manual_sell_multi_ddl.sql): PK가 (user_id, stock_code)
    #   에서 surrogate id 로 바뀌어 종목당 여러 건(지정가 사다리)과 여러 종목을
    #   동시에 등록할 수 있다. upsert 방식(같은 유저+종목이면 값만 덮어씀)은
    #   더 이상 맞지 않는다 — 매 등록이 새 행(insert_manual_sell)이고, 취소/완료는
    #   전부 id 로 특정 행 하나만 골라 처리한다.
    def get_active_manual_sells(self, user_id: int) -> list[dict]:
        """감시중(ARMED) + 활성(enabled_flag='Y') 수기등록 전체(종목당 여러 건 포함).
        sell_executor 가 주기적으로 재적재해 종목코드별 리스트(가격 오름차순)로
        메모리에 들고 있는다."""
        # SELECT * — 컬럼을 나열하면 sql/27 (trigger_type) 미적용 DB 에서 조회 자체가 실패해
        # 등록된 지정가가 통째로 무시되고 자동 rule 이 대신 팔아버린다. *, 로 읽고
        # trigger_type 이 없으면 소비측(sell_executor)이 'UP' 으로 간주한다.
        sql = text(
            "SELECT * FROM trade_worker_manual_sell "
            " WHERE user_id = :uid AND state = 'ARMED' AND enabled_flag = 'Y'"
        )
        with get_session() as s:
            return [dict(r) for r in s.execute(sql, {"uid": user_id}).mappings().all()]

    def get_manual_sells(self, user_id: int, stock_code: str | None = None) -> list[dict]:
        """등록 화면(LimitOrder.vue) 전용 — 유저의 수기등록 전체(모든 상태 포함)를
        종목코드 → 지정 매도가 오름차순으로 반환한다. stock_code 를 주면 그 종목만.
        get_active_manual_sells 와 달리 enabled_flag/state 로 거르지 않는다 —
        감시를 꺼둔(enabled_flag='N') 등록이나 이미 체결/취소된 이력도 화면엔
        계속 보여야 하기 때문이다."""
        sql_txt = (
            "SELECT * FROM trade_worker_manual_sell WHERE user_id = :uid"
            + (" AND stock_code = :code" if stock_code else "")
            + " ORDER BY stock_code ASC, sell_price ASC"
        )
        params = {"uid": user_id}
        if stock_code:
            params["code"] = stock_code
        with get_session() as s:
            return [dict(r) for r in s.execute(text(sql_txt), params).mappings().all()]

    def get_manual_sell_by_id(self, user_id: int, manual_sell_id: int) -> dict | None:
        sql = text(
            "SELECT * FROM trade_worker_manual_sell WHERE user_id = :uid AND id = :id"
        )
        with get_session() as s:
            row = s.execute(sql, {"uid": user_id, "id": manual_sell_id}).mappings().first()
        return dict(row) if row else None

    def insert_manual_sell(self, user_id: int, stock_code: str, stock_name: str,
                           sell_price: Decimal, qty_ratio: Decimal = Decimal("1"),
                           memo: str | None = None, enabled_flag: str = "Y",
                           base_qty: Decimal | None = None,
                           trigger_type: str = "UP") -> int:
        """신규 등록 — 항상 새 행을 만든다(종목당 여러 건 허용). 반환값은 새 id.

        base_qty: 등록 시점 보유수량 스냅샷(user_holdings.qty 또는
        trade_worker_position.hold_qty). 이 값을 넘기면 qty_ratio 는 매도 시점의
        실보유가 아니라 **이 스냅샷 기준 절대수량**으로 고정된다 — 그래야 같은
        종목에 여러 티어를 등록해도(예 30%/30%/40%) 먼저 체결된 티어 때문에
        다음 티어의 비율 기준(잔여 보유수량)이 줄어드는 문제가 없다.
        None 이면(호출측이 보유수량을 못 구한 경우) sell_executor 가 매도 시점
        실보유 대비 비율로 폴백한다(구 단일슬롯 동작과 동일).

        trigger_type: 'UP'(체결가 >= sell_price 이면 매도, 익절·기본) /
        'DOWN'(체결가 <= sell_price 이면 매도, 손절). sql/27 미적용 DB 에서는 UP 등록만
        기존 방식으로 허용하고 DOWN 은 ValueError — 손절 의도의 지정가가 조용히 UP
        으로 저장되면 오늘 같은 사고가 그대로 난다."""
        trigger_type = (trigger_type or "UP").upper()
        if trigger_type not in ("UP", "DOWN"):
            raise ValueError("trigger_type 은 UP 또는 DOWN 이어야 합니다.")
        has_col = self.manual_sell_has_trigger_column()
        if trigger_type == "DOWN" and not has_col:
            raise ValueError(
                "손절(DOWN) 지정가를 쓰려면 DB 마이그레이션 sql/27_manual_sell_trigger_ddl.sql 을 "
                "먼저 적용해야 합니다.")
        now = datetime.now()
        cols = ("user_id, stock_code, stock_name, sell_price, "
                + ("trigger_type, " if has_col else "")
                + "qty_ratio, base_qty, state, enabled_flag, memo, created_at, updated_at")
        vals = (":uid, :code, :name, :price, "
                + (":trigger, " if has_col else "")
                + ":ratio, :base_qty, 'ARMED', :flag, :memo, :now, :now")
        sql = text(f"INSERT INTO trade_worker_manual_sell ({cols}) VALUES ({vals})")
        params = {
            "uid": user_id, "code": stock_code, "name": stock_name or "",
            "price": str(sell_price), "ratio": str(qty_ratio),
            "base_qty": str(base_qty) if base_qty is not None else None,
            "memo": memo, "flag": (enabled_flag or "Y"), "now": now,
        }
        if has_col:
            params["trigger"] = trigger_type
        with get_session() as s:
            result = s.execute(sql, params)
            s.commit()
            return result.lastrowid

    def manual_sell_has_trigger_column(self) -> bool:
        """sql/27(trigger_type) 적용 여부. 한 번 True 가 되면 캐시한다(컬럼은 사라지지 않는다).
        False 는 캐시하지 않는다 — 운영 중에 마이그레이션을 적용하면 재기동 없이 바로 반영돼야 한다."""
        if getattr(self, "_trigger_col_ok", False):
            return True
        sql = text(
            "SELECT COUNT(*) FROM information_schema.columns "
            " WHERE table_schema = DATABASE() AND table_name = 'trade_worker_manual_sell' "
            "   AND column_name = 'trigger_type'"
        )
        with get_session() as s:
            ok = (s.execute(sql).scalar() or 0) > 0
        if ok:
            self._trigger_col_ok = True
        return ok

    def cancel_manual_sell(self, user_id: int, manual_sell_id: int) -> None:
        """사용자 취소. 체결 이력을 남기기 위해 삭제 대신 상태만 바꾼다.
        id 로 특정 행 하나만 취소한다 — 같은 종목의 다른 티어는 건드리지 않는다."""
        sql = text(
            "UPDATE trade_worker_manual_sell SET state = 'CANCELLED', updated_at = :now "
            "WHERE user_id = :uid AND id = :id AND state = 'ARMED'"
        )
        with get_session() as s:
            s.execute(sql, {"now": datetime.now(), "uid": user_id, "id": manual_sell_id})
            s.commit()

    def complete_manual_sell(self, user_id: int, manual_sell_id: int,
                             filled_price: Decimal, filled_qty: Decimal) -> None:
        """수기등록 지정가 도달 → worker 가 대신 체결 완료. 해당 티어(id)만 DONE 으로
        종료한다 — 같은 종목에 등록된 다른 티어는 계속 ARMED 로 남아 감시된다."""
        sql = text(
            """
            UPDATE trade_worker_manual_sell
            SET state = 'DONE', filled_price = :price, filled_qty = COALESCE(filled_qty, 0) + :qty,
                filled_at = :now, updated_at = :now
            WHERE user_id = :uid AND id = :id AND state = 'ARMED'
            """
        )
        with get_session() as s:
            s.execute(sql, {"price": str(filled_price), "qty": str(filled_qty),
                            "now": datetime.now(), "uid": user_id, "id": manual_sell_id})
            s.commit()

    def add_manual_sell_filled(self, user_id: int, manual_sell_id: int, filled_qty: Decimal) -> None:
        """티어 부분체결 누적(ARMED 유지). 장외 재호가를 다 쓰고도 일부만 팔린 경우 등.
        sell_executor._resolve_sell_qty 가 (티어수량 - filled_qty) 만 다음에 판다.
        complete_manual_sell 도 filled_qty 를 누적 가산하므로 최종값 = 티어 총 체결수량."""
        sql = text(
            "UPDATE trade_worker_manual_sell SET filled_qty = COALESCE(filled_qty, 0) + :qty, "
            "updated_at = :now WHERE user_id = :uid AND id = :id AND state = 'ARMED'"
        )
        with get_session() as s:
            s.execute(sql, {"qty": str(filled_qty), "now": datetime.now(), "uid": user_id, "id": manual_sell_id})
            s.commit()

    def insert_worker_log(self, user_id: int, source: str, level: str, message: str) -> None:
        """worker 로그 1건 적재(시간순). trade_worker_log 테이블."""
        sql = text(
            "INSERT INTO trade_worker_log (user_id, source, level, message, created_at) "
            "VALUES (:uid, :src, :lvl, :msg, :now)"
        )
        with get_session() as s:
            s.execute(sql, {
                "uid": user_id, "src": (source or "")[:10], "lvl": (level or "")[:10],
                "msg": (message or "")[:500], "now": datetime.now(),
            })
            s.commit()

    # ── 수동 매수 (trade_worker_manual_buy, sql/50_manual_buy.sql) ──────────
    #   요청 행은 API 서버가 넣고, 이후 상태는 worker 만 바꾼다(manual_buy.py).
    #   상태 전이는 전부 WHERE state 조건으로 해서 rowcount 로 성공 여부를 안다.
    def expire_stale_manual_buys(self, user_id: int, ttl_sec: int) -> None:
        sql = text(
            "UPDATE trade_worker_manual_buy "
            "   SET state = 'EXPIRED', reason = '요청이 오래되어 주문하지 않았습니다.' "
            " WHERE user_id = :uid AND state = 'REQUESTED' "
            "   AND created_at < NOW() - INTERVAL :ttl SECOND"
        )
        with get_session() as s:
            s.execute(sql, {"uid": user_id, "ttl": ttl_sec})
            s.commit()

    def get_requested_manual_buys(self, user_id: int) -> list[dict]:
        sql = text(
            "SELECT b.*, ms.nxt_flag FROM trade_worker_manual_buy b "
            "  LEFT JOIN master_stock ms ON ms.stock_code = b.stock_code "
            " WHERE b.user_id = :uid AND b.state = 'REQUESTED' ORDER BY b.id"
        )
        with get_session() as s:
            return [dict(r) for r in s.execute(sql, {"uid": user_id}).mappings().all()]

    def get_open_manual_buys(self, user_id: int) -> list[dict]:
        sql = text(
            "SELECT * FROM trade_worker_manual_buy "
            " WHERE user_id = :uid AND state = 'OPEN' ORDER BY id"
        )
        with get_session() as s:
            return [dict(r) for r in s.execute(sql, {"uid": user_id}).mappings().all()]

    def claim_manual_buy(self, user_id: int, order_id: int) -> bool:
        """REQUESTED → ORDERING. True 를 받은 쪽만 주문한다(한 요청은 한 번만 주문)."""
        sql = text(
            "UPDATE trade_worker_manual_buy SET state = 'ORDERING' "
            " WHERE user_id = :uid AND id = :id AND state = 'REQUESTED'"
        )
        with get_session() as s:
            result = s.execute(sql, {"uid": user_id, "id": order_id})
            s.commit()
            return result.rowcount == 1

    def set_manual_buy_qty(self, user_id: int, order_id: int, qty: int) -> None:
        """% 주문의 확정 수량. 주문 전에 기록해 둔다(결과 불명이어도 얼마를 주문했는지 남도록)."""
        sql = text(
            "UPDATE trade_worker_manual_buy SET qty = :qty "
            " WHERE user_id = :uid AND id = :id AND state = 'ORDERING'"
        )
        with get_session() as s:
            s.execute(sql, {"uid": user_id, "id": order_id, "qty": qty})
            s.commit()

    def mark_manual_buy_open(self, user_id: int, order_id: int, order_no: str, branch: str | None,
                             ord_dvsn: str, exchange: str, session_name: str, order_ymd: str) -> None:
        sql = text(
            "UPDATE trade_worker_manual_buy "
            "   SET state = 'OPEN', order_no = :no, branch = :branch, ord_dvsn = :dvsn, "
            "       exchange = :exch, session_name = :sess, order_ymd = :ymd "
            " WHERE user_id = :uid AND id = :id AND state = 'ORDERING'"
        )
        with get_session() as s:
            s.execute(sql, {"uid": user_id, "id": order_id, "no": order_no, "branch": branch,
                            "dvsn": ord_dvsn, "exch": exchange, "sess": session_name, "ymd": order_ymd})
            s.commit()

    def finish_manual_buy(self, user_id: int, order_id: int, from_state: str, state: str,
                          reason: str | None = None, filled_qty: Decimal | None = None,
                          avg_price: Decimal | None = None) -> bool:
        """from_state → 최종 상태. 체결 후처리가 두 번 돌지 않도록 전이 성공 여부를 돌려준다."""
        sql = text(
            "UPDATE trade_worker_manual_buy "
            "   SET state = :state, reason = COALESCE(:reason, reason), "
            "       filled_qty = COALESCE(:qty, filled_qty), "
            "       avg_fill_price = COALESCE(:avg, avg_fill_price), cancel_requested = 'N' "
            " WHERE user_id = :uid AND id = :id AND state = :from_state"
        )
        with get_session() as s:
            result = s.execute(sql, {
                "uid": user_id, "id": order_id, "from_state": from_state, "state": state, "reason": reason,
                "qty": str(filled_qty) if filled_qty is not None else None,
                "avg": str(avg_price) if avg_price else None,
            })
            s.commit()
            return result.rowcount == 1

    def update_manual_buy_fill(self, user_id: int, order_id: int, filled_qty: Decimal, avg_price: Decimal) -> None:
        """부분체결 진행 상황(화면 표시용)."""
        sql = text(
            "UPDATE trade_worker_manual_buy SET filled_qty = :qty, avg_fill_price = :avg "
            " WHERE user_id = :uid AND id = :id AND state = 'OPEN'"
        )
        with get_session() as s:
            s.execute(sql, {"uid": user_id, "id": order_id, "qty": str(filled_qty),
                            "avg": str(avg_price) if avg_price else None})
            s.commit()

    def clear_manual_buy_cancel(self, user_id: int, order_id: int, reason: str | None) -> None:
        sql = text(
            "UPDATE trade_worker_manual_buy "
            "   SET cancel_requested = 'N', reason = COALESCE(:reason, reason) "
            " WHERE user_id = :uid AND id = :id"
        )
        with get_session() as s:
            s.execute(sql, {"uid": user_id, "id": order_id, "reason": reason})
            s.commit()

    def mark_ordering_manual_buys_unknown(self, user_id: int, reason: str) -> int:
        sql = text(
            "UPDATE trade_worker_manual_buy SET state = 'UNKNOWN', reason = :reason "
            " WHERE user_id = :uid AND state = 'ORDERING'"
        )
        with get_session() as s:
            result = s.execute(sql, {"uid": user_id, "reason": reason})
            s.commit()
            return result.rowcount

    def insert_trade_log(self, user_id: int, stock_code: str, action: str,
                         price: Decimal, qty: Decimal, krw_balance: Decimal,
                         note: str = "") -> None:
        sql = text(
            """
            INSERT INTO trade_log
                (user_id, coin_symbol, action_type, order_time, exec_time,
                 price, quantity, total_amount, remain_qty, fee, pnl, krw_balance, note)
            VALUES
                (:uid, :code, :action, :now, :now,
                 :price, :qty, :total, 0, 0, 0, :krw, :note)
            """
        )
        now = datetime.now()
        total = Decimal(price) * Decimal(qty)
        with get_session() as s:
            s.execute(sql, {
                "uid": user_id, "code": stock_code, "action": action, "now": now,
                "price": str(price), "qty": str(qty), "total": str(total),
                "krw": str(krw_balance), "note": note[:255],
            })
            s.commit()
