"""
trade_buy_target_wave2 — 눌림목 구간종목. 그날 2파 하락 추세선 돌파 신호(거래량 2배↑) 전체와 실전 게이트 결과.

  · 저장: py-stock-batch StockBuyCheckJob (게이트·순위 산정은 그대로 두고 결과만 따로 저장)
  · 조회: py-secret-api GET /api/v1/stocks/buy-target/table?source=wave2 (매수추천 '눌림목 구간종목' 탭)
  · 워커는 이 테이블을 읽지 않는다 — 실제로 사는 목록은 trade_buy_target_stock(composite_rank_no).
DDL: py-project/sql/stock/011_trade_buy_target_wave2.sql
"""
from sqlalchemy import Column, DateTime, Integer, PrimaryKeyConstraint, String
from sqlalchemy.dialects.mysql import DECIMAL

from stock_shared.base import Base


class TradeBuyTargetWave2(Base):
    __tablename__ = "trade_buy_target_wave2"

    __table_args__ = (PrimaryKeyConstraint("ymd", "stock_code"),)

    ymd = Column(String(8), nullable=False)
    stock_code = Column(String(45), nullable=False)
    stock_name = Column(String(45), nullable=True)
    open = Column(DECIMAL(18, 8), nullable=True)
    high = Column(DECIMAL(18, 8), nullable=True)
    low = Column(DECIMAL(18, 8), nullable=True)
    close = Column(DECIMAL(18, 8), nullable=True)
    volume = Column(DECIMAL(18, 8), nullable=True)
    rate = Column(String(45), nullable=True)
    vol_ratio = Column(DECIMAL(10, 4), nullable=True)
    retr = Column(DECIMAL(6, 4), nullable=True)
    since_h1 = Column(Integer, nullable=True)
    to_h1 = Column(DECIMAL(8, 4), nullable=True)
    vol_pct = Column(DECIMAL(6, 4), nullable=True)
    breadth = Column(DECIMAL(6, 4), nullable=True)
    gate_pass = Column(String(1), nullable=True)
    gate_note = Column(String(45), nullable=True)
    composite_rank_no = Column(Integer, nullable=True)
    shape_proba = Column(DECIMAL(6, 4), nullable=True)
    created_date = Column(DateTime, nullable=True)

    COLS = ("ymd", "stock_code", "stock_name", "open", "high", "low", "close", "volume", "rate",
            "vol_ratio", "retr", "since_h1", "to_h1", "vol_pct", "breadth", "gate_pass", "gate_note",
            "composite_rank_no", "shape_proba")

    def to_dict(self):
        return {k: getattr(self, k) for k in self.COLS}
