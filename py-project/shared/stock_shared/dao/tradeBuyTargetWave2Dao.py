"""
trade_buy_target_wave2 DAO — 눌림목 구간종목(2파 신호 전체 + 실전 게이트 결과).

저장: py-stock-batch StockBuyCheckJob / 조회: py-secret-api 매수추천 '눌림목 구간종목' 탭.
워커는 이 테이블을 읽지 않는다.
"""
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.dialects.mysql import insert

from stock_shared.dao.baseDao import BaseDao
from stock_shared.models.tradeBuyTargetWave2 import TradeBuyTargetWave2


class TradeBuyTargetWave2Dao(BaseDao):
    model = TradeBuyTargetWave2

    def __init__(self):
        self.__name__ = "TradeBuyTargetWave2Dao"

    def select_latest_ymd(self, session) -> str | None:
        return session.execute(select(func.max(TradeBuyTargetWave2.ymd))).scalar()

    def select_daily(self, session, ymd: str) -> list:
        """일자별 신호 — 게이트 통과(순위 순) 먼저, 그다음 거래량 배수 큰 순."""
        if not ymd:
            return []
        t = TradeBuyTargetWave2
        stmt = (select(t).where(t.ymd == ymd)
                .order_by(t.composite_rank_no.is_(None), t.composite_rank_no, t.vol_ratio.desc(), t.stock_code))
        return [r.to_dict() for r in session.execute(stmt).scalars().all()]

    def delete_by_ymd(self, session, ymd: str) -> int:
        return session.query(TradeBuyTargetWave2).filter(TradeBuyTargetWave2.ymd == ymd).delete()

    def upsert_bulk(self, session, rows: list[dict]) -> None:
        """rows: TradeBuyTargetWave2.COLS 키를 가진 평평한 dict."""
        now = datetime.now()
        for r in rows or []:
            row = {k: r.get(k) for k in TradeBuyTargetWave2.COLS}
            row["created_date"] = now
            stmt = insert(TradeBuyTargetWave2).values(row)
            upd = {k: stmt.inserted[k] for k in TradeBuyTargetWave2.COLS if k not in ("ymd", "stock_code")}
            upd["created_date"] = stmt.inserted.created_date
            session.execute(stmt.on_duplicate_key_update(**upd))
